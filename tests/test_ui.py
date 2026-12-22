"""The UI's own logic, run in Node against a tiny stand-in for the DOM (the panel itself needs no Node)."""

import json
import os
import re
import shlex
import shutil
import subprocess
import unittest

PHONE_MQ = "(max-width: 767px), (max-height: 500px) and (pointer: coarse)"  # keep in step with static/style.css and PHONE_QUERY in app.js

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cilly", "static")
FILES = ["app.js", "agent.js", "ask.js", "inbox.js", "viewer.js", "projects.js", "mobile.js", "setup.js", "voice.js", "pages.js", "schedules.js"]

FAKE_DOM = r"""
class Node { constructor(tag, text) { this.tag = tag; this.text = text || ""; this.kids = []; this.attrs = {}; this.className = "";
    this.style = {}; this.redraws = 0; this.ls = {}; this.parent = null;
    this.classList = { toggle() {}, add() {}, remove() {}, contains: (c) => this.className.split(" ").includes(c) }; }
  adopt(k) { for (const n of k) if (n instanceof Node) n.parent = this; return k; }
  append(...k) { this.kids.push(...this.adopt(k)); } replaceChildren(...k) { this.kids = this.adopt(k); this.redraws++; }
  prepend(...k) { this.kids.unshift(...this.adopt(k)); } get nodeType() { return this.tag === "#text" ? 3 : 1; }
  replaceWith(n) { const p = this.parent; if (p) { p.kids[p.kids.indexOf(this)] = n; n.parent = p; } this.parent = null; }
  contains(n) { return n === this || this.kids.some((k) => k instanceof Node && k.contains(n)); }
  get isConnected() { return true; }
  get children() { return this.kids.filter((k) => k instanceof Node && k.tag !== "#text"); } get firstElementChild() { return this.children[0] || null; }
  get firstChild() { return this.kids[0] ?? null; }
  get dataset() { return Object.fromEntries(Object.entries(this.attrs).filter(([k]) => k.startsWith("data-")).map(([k, v]) => [k.slice(5), v])); } matches() { return false; }
  addEventListener(t, f) { (this.ls[t] ||= []).push(f); }
  fire(t, ev) { const e = Object.assign({ target: this, preventDefault() { e.prevented = true; }, stopPropagation() { e.stopped = true; } }, ev); for (const f of this.ls[t] || []) f(e); return e; }
  setAttribute(k, v) { this.attrs[k] = v; } toggleAttribute() {} remove() {} focus() {} select() {} blur() { this.fire("blur"); }
  querySelectorAll(sel) { return /^\.[\w-]+$/.test(sel) ? this.kids.flatMap((k) => k instanceof Node ? [...(k.classList.contains(sel.slice(1)) ? [k] : []), ...k.querySelectorAll(sel)] : []) : []; }
  set textContent(t) { this.kids = [new Node("#text", t)]; } get textContent() { return this.tag === "#text" ? this.text : this.kids.map((k) => k.textContent).join(""); } }
const IDS = {};
const store = () => ({ getItem: () => null, setItem() {}, removeItem() {} });
Object.assign(globalThis, { Node, localStorage: store(), sessionStorage: store(), location: { hash: "", pathname: "/" },
  history: { replaceState() {}, pushState() {}, back() {} }, window: { addEventListener() {}, matchMedia: () => ({ matches: false }), innerWidth: 1280 },
  document: { ls: {}, addEventListener(t, f) { (this.ls[t] ||= []).push(f); }, removeEventListener(t, f) { this.ls[t] = (this.ls[t] || []).filter((x) => x !== f); },
    createElement: (t) => new Node(t), createElementNS: (ns, t) => new Node(t), createTextNode: (t) => new Node("#text", t),
    getElementById: (id) => IDS[id] || (IDS[id] = new Node("div")), querySelector: () => null, querySelectorAll: () => [], body: new Node("body") } });
Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });  // Node 21+ has a read-only one
const find = (n, cls) => n.className.split(" ").includes(cls) ? n : n.kids.map((k) => find(k, cls)).find(Boolean);
"""

# The Sandbox tab rendered for an agent: calls to the API and toasts are recorded, and helpers look into what it drew.
SANDBOX = r"""
const calls = [];
globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return {}; };
toast = (t, bad) => calls.push(["toast", t, !!bad]); loadState = async () => {}; pollAgent = () => {}; pollInbox = async () => {};
confirmModal = async () => true; go = (view, o) => calls.push(["go", view, o]);
document.activeElement = document.body;
const all = (n, pred, out = []) => { if (n instanceof Node) { if (pred(n)) out.push(n); n.kids.forEach((k) => all(k, pred, out)); } return out; };
const byCls = (n, cls) => all(n, (x) => x.className.split(" ").includes(cls));
const button = (n, text) => all(n, (x) => x.tag === "button" && x.textContent === text)[0];
const settle = () => new Promise((r) => setTimeout(r));
const sandboxState = (role, a, more) => Object.assign({ role, agents_list: [a], images: [], projects: [{ id: "p1", name: "Lantern", allow: ["proj.example.com"] }],
  vm_defaults: { max_cpus: 8, max_memory_mb: 16384, max_disk_gb: 200, task_timeout_minutes: 120 }, secret_names: { agents: {}, research: [] },
  mcp_servers: { gh: { type: "http", hosts: ["mcp.example.com"], secrets: [] } }, plugins: {}, skills: {}, setup: { allow: ["github.com", "pypi.org"] },
  egress_ports: [443], permission_mode: "bypassPermissions", policy_version: 1 }, more);
const agent = (more) => Object.assign({ id: "a1", name: "coder", state: "ready", running: true, mode: "persistent", has_disk: true, profile: "coding", tasks: [],
  cpus: 2, memory_mb: 4096, disk_gb: 40, egress_extra: [], selftest: {} }, more);
// renders the tab as the page does: a new view when the agent changes, the same one while it stays
function sandbox(a, role = "owner", blocked = [], more) {
  STATE = sandboxState(role, a, more);
  EXTRA[a.id] = { deliveries: [], denials: blocked };
  if (!AV || AV.id !== a.id) AV = { id: a.id, pane: new Node("div") };
  renderSandbox(a);
  return AV.pane;
}
const cards = () => byCls(AV.pane, "sbx-card");
const card = (title) => cards().find((c) => find(c, "sbx-title").textContent === title);
const summary = (title) => find(card(title), "sbx-sum").textContent;
const isOpen = (title) => !!find(card(title), "sbx-body");
const rows = (title) => byCls(card(title), "sbx-kv").map((r) => r.kids[0].kids[0].textContent);
"""

def read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(shutil.which("node"), "node not installed")
class UiTests(unittest.TestCase):
    def run_js(self, body: str, prelude: str = ""):
        src = FAKE_DOM + prelude + "\n" + "".join(read(os.path.join(STATIC, f)) + "\n" for f in FILES)
        src += "\n;(async () => {\n" + body + "\n})();"
        r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout)

    def test_enter_sends_only_without_a_touch_keyboard(self):
        got = self.run_js("""
          const key = (extra) => Object.assign({ key: "Enter", shiftKey: false, isComposing: false }, extra);
          const at = (coarse) => { window.matchMedia = (q) => ({ matches: coarse && q.includes("coarse") }); };
          at(false);
          const desk = [enterSends(key()), enterSends(key({ shiftKey: true })), enterSends(key({ isComposing: true })), enterSends(key({ key: "a" }))];
          at(true);
          console.log(JSON.stringify([desk, enterSends(key())]));
        """)
        self.assertEqual(got, [[True, False, False, False], False])

    def test_a_paired_device_gets_no_dead_ends_in_the_mcp_and_plugin_controls(self):
        got = self.run_js("""
          const calls = [];
          globalThis.api = async (m, u) => { calls.push(u); return { secrets: {} }; };
          const a = { id: "a1", name: "x", mcp: [], plugins: [] };
          const run = (role) => { STATE = { role, mcp_servers: { s: { type: "http", hosts: [], secrets: ["K"] } }, plugins: {} }; AV = { id: "a1" };
            const box = mcpControls(a); const pop = mcpPop(a); return [box.map((n) => n.textContent).join("|"), pop.textContent]; };
          const paired = run("device"), owner = run("owner");
          console.log(JSON.stringify([calls.length, paired[0].includes("Keys are set on your PC"), paired[1].includes("/plugin add"), paired[1].includes("Add plugins on your PC"),
            owner[1].includes("/plugin add")]));
        """)
        self.assertEqual(got, [1, True, False, True, True])  # only the owner's call asks for settings

    def test_a_phone_header_stacks_the_two_lines(self):
        got = self.run_js(r"""
          const a = { id: "a1", name: "x", state: "ready", running: true, repo: "me/app", branch: "agent/1", pr: "https://github.com/me/app/pull/7", pr_ci: "passed",
            context: { used: 95000, window: 100000 }, status: { key: "waiting" }, tasks: [], mode: "persistent" };
          STATE = { role: "owner", agents_list: [a] };
          INBOX.items = [{ kind: "questions", key: "q1", agent: "a1", questions: [{ question: "Which one?", header: "Pick" }] }];
          window.matchMedia = () => ({ matches: true });
          const popped = [];
          openPop = (anchor, node) => popped.push(node.className);
          AV = { id: "a1", head: new Node("div"), sub: new Node("div") };
          renderHead(a);
          const st = find(AV.head, "st-btn");
          st.fire("click");
          console.log(JSON.stringify([AV.head.kids.map((k) => k.className), AV.sub.kids.map((k) => [k.className, k.textContent]),
            find(st, "short-words").textContent, popped]));
        """)
        self.assertEqual(got, [["icon-btn m-back", "name ellipsis", "st-btn", "grow", "sb-chip", "icon-btn"],
                               [["br-chip", "agent/1"], ["meta-btn ctx-meter full", "95%"], ["pr-chip", "PR #7"]],  # the branch only, and no words for the checks
                               "Needs you", ["menu status-pop"]])

    def test_a_phone_ask_strip_has_deny_and_approve_like_the_desktop(self):
        got = self.run_js("""
          const a = { id: "a1", name: "x", state: "ready", asks: [] };
          STATE = { role: "owner", agents_list: [a], egress_ports: [443] };
          INBOX.items = [{ kind: "research", key: "req:a1:r1", agent: "a1", text: "How?", research_agent: "r", title: "How?" }];
          window.matchMedia = (q) => ({ matches: q.includes("767") });
          AV = { id: "a1", c: { asks: new Node("div") } };
          renderAsks(a);
          const search = (n) => n.className?.split(" ").includes("ask-acts") ? n : (n.kids || []).map(search).find(Boolean);
          console.log(JSON.stringify(search(AV.c.asks).kids.map((b) => b.textContent)));
        """)
        self.assertEqual(got, ["Deny", "Approve"])

    def test_the_started_line_opens_its_breakdown_on_a_tap(self):
        got = self.run_js("""
          AV = {};
          const a = { boot_secs: 6, boot_times: [["Disk", 0.4], ["Self-test", 3.1]] };
          const line = startedLine(a), btn = find(line, "link"), more = find(line, "boot-times");
          const before = more.hidden;
          btn.fire("click");
          const opened = more.hidden;
          btn.fire("click");
          console.log(JSON.stringify([before, opened, more.hidden, more.textContent, startedLine({ boot_secs: 2 }).kids.length]));
        """)
        self.assertEqual(got, [True, False, True, "Disk 0.4 s · Self-test 3.1 s", 1])

    def test_a_phone_keeps_the_focused_field_in_view(self):
        got = self.run_js("""
          const moved = [], field = { matches: (q) => q.includes("input"), scrollIntoView: (o) => moved.push(o.block) };
          document.activeElement = field;
          window.matchMedia = () => ({ matches: false }); keepFieldInView();
          window.matchMedia = () => ({ matches: true }); keepFieldInView();
          document.activeElement = { matches: () => false, scrollIntoView: () => moved.push("button") }; keepFieldInView();
          console.log(JSON.stringify(moved));
        """)
        self.assertEqual(got, ["nearest"])  # a phone only, and only for something you type into

    def test_image_viewer_steps_around_fits_and_keeps_the_picture_on_screen(self):
        got = self.run_js("""
          console.log(JSON.stringify([lbStep(0, -1, 3), lbStep(2, 1, 3), lbStep(1, 1, 3),
            lbFit({ w: 800, h: 600 }, 1600, 900), lbFit({ w: 800, h: 600 }, 16, 16), lbFit({ w: 800, h: 600 }, 400, 300),
            lbPan(500, 1000, 800), lbPan(-500, 1000, 800), lbPan(40, 400, 800), lbPan(-90, 1000, 800)]));
        """)
        self.assertEqual(got, [2, 0, 2, 0.5, 8, 2, 100, -100, 0, -90])

    def test_pictures_in_the_chat_know_their_place_in_the_row(self):
        got = self.run_js("""
          const a = { id: "a1", running: false, state: "stopped" };
          const b = chatThumb(a, "outbox", "shots/one.png");
          console.log(JSON.stringify([b.attrs["data-agent"], b.attrs["data-what"], b.attrs["data-path"], b.className]));
        """)
        self.assertEqual(got, ["a1", "outbox", "shots/one.png", "chat-thumb"])

    def test_a_toast_splits_into_a_title_and_its_detail(self):
        got = self.run_js("""
          console.log(JSON.stringify([toastParts("Saved. Agents get it at their next task."), toastParts("Added example.com. Applies live."),
            toastParts("Uploading a.png…"), toastParts("Couldn't reach the server!"), toastParts("Done.")]));
        """)
        self.assertEqual(got, [["Saved", "Agents get it at their next task."], ["Added example.com", "Applies live."], ["Uploading a.png…", ""],
                               ["Couldn't reach the server!", ""], ["Done.", ""]])

    def test_an_undo_toast_has_a_button_that_runs_its_action(self):
        got = self.run_js("""
          const out = [];
          toast("Archived x", false, { label: "Undo", fn: () => out.push("undone") });
          const act = find(document.getElementById("toasts").kids[0], "toast-act");
          out.push(!!act, act.textContent);
          act.fire("click", {});
          toast("Pinned", false);
          out.push(!!find(document.getElementById("toasts").kids[1], "toast-act"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, "Undo", "undone", False])

    def test_edge_swipes_need_the_edge_and_a_mostly_horizontal_pull(self):
        got = self.run_js("""
          console.log(JSON.stringify([swipedIn(5, 300, 100, 320, 200), swipedIn(40, 300, 140, 300, 200), swipedIn(5, 300, 50, 300, 200),
            swipedIn(5, 300, 100, 420, 200), swipedIn(5, 300, 100, 300, 900),
            swipedOut(200, 300, 100, 310, 200), swipedOut(200, 300, 160, 300, 200), swipedOut(200, 300, 100, 450, 200)]));
        """)
        self.assertEqual(got, [True, False, False, False, False, True, False, False])

    def test_a_screen_comes_back_at_the_place_you_left_it(self):
        got = self.run_js("""
          const page = { scrollTop: 0 };
          $("main").querySelector = () => page;
          Object.assign(UI, { view: "agents", agentId: null, projectId: null, sec: null });
          page.scrollTop = 420; saveScroll();
          page.scrollTop = 0; restoreScroll();
          const back = page.scrollTop;
          UI.view = "project"; UI.projectId = "p1"; page.scrollTop = 0; restoreScroll();
          console.log(JSON.stringify([back, page.scrollTop, scrollKey()]));
        """)
        self.assertEqual(got, [420, 0, "project|p1|"])

    def test_the_line_under_an_agent(self):
        got = self.run_js("""
          const a = (extra) => Object.assign({ id: "a1", name: "x", state: "ready", tasks: [], repo: "me/app" }, extra);
          const msg = (instructions) => a({ tasks: [{ instructions }] });
          console.log(JSON.stringify([
            agentLine(a({ summary: "Added per-site ports, tests pass, PR open", tasks: [{ instructions: "# Old" }] })),
            agentLine(msg("# PackSquash with Nexo: sha\\nmore")), agentLine(msg("\\n> **Fix** the `build`")),
            agentLine(msg("- see [the docs](https://example.com) ## now")), agentLine(a({})),
            agentLine(a({ state: "failed", error: "qemu died", summary: "s" })),
            agentLine(msg("*Fix* the _snake_case_ thing")), agentLine(msg("a\u200b\u202eb\u0007c\td")),
            agentLine(msg("x".repeat(100))), agentLine(msg("😀".repeat(90))).length,
            ownLine(a({})), ownLine(a({ profile: "research", repo: null })), ownLine(msg("Fix it"))]));
        """)
        self.assertEqual(got, ["Added per-site ports, tests pass, PR open", "PackSquash with Nexo: sha", "Fix the build",
                               "see the docs ## now", "me/app", "Failed: qemu died", "Fix the snakecase thing", "ab c d",
                               "x" * 79 + "…", 79 * 2 + 1, "", "", "Fix it"])  # the header shows where it works already

    def test_the_started_line_says_where_the_time_went(self):
        got = self.run_js("""
          console.log(JSON.stringify([
            bootTimesText({ boot_times: [["Disk", 0.4], ["Self-test", 3.12], ["bad", "x"], "junk", [5, 1]] }),
            bootTimesText({ boot_times: null }), bootTimesText({})]));
        """)
        self.assertEqual(got, ["Disk 0.4 s · Self-test 3.1 s", "", ""])

    def test_a_move_says_how_far_it_is(self):
        got = self.run_js("""
          const a = (move) => ({ id: "a1", status: { key: "starting" }, move });
          console.log(JSON.stringify([statusText(a({ step: 1 })), statusText(a({ step: 2 })), statusShort(a({ step: 1 })),
                                      statusText({ status: { key: "stopped" } })]));
        """)
        self.assertEqual(got, ["Moving to new image (1 of 2)", "Moving to new image (2 of 2)", "Moving…", "Stopped"])
        got = self.run_js("""
          const a = (move) => ({ id: "a1", state: "booting", tasks: [], move });
          console.log(JSON.stringify([ownLine(a({ step: 1 })), ownLine(a({ step: 2, to: "base-20261017.qcow2" }))]));
        """)
        self.assertEqual(got, ["Packing its home folder", "Unpacking its home folder on base-20261017"])

    def test_status_copy(self):
        got = self.run_js("""
          STATE = { policy_version: 3 };
          const a = (extra) => Object.assign({ id: "a1", name: "x", state: "ready", tasks: [], mode: "ephemeral", cpus: 2, memory_mb: 4096 }, extra);
          const boot = a({ state: "booting", boot_phase: "boot", boot_started: Date.now() / 1000 - 4 });
          const t = (extra) => Object.assign({ id: "t1", state: "failed", created: "2026-10-14T05:00:00Z" }, extra);
          const long = "x".repeat(200);
          const at = (extra, tasks) => startedLineAt(a(Object.assign({ running: true, boot_started: 1000.7, boot_secs: 6 }, extra)), tasks);
          globalThis.renderMarkdown = (text) => text;
          Object.defineProperty(Node.prototype, "dataset", { get() { return this.ds || (this.ds = {}); } });
          const end = (task) => taskBlock(a({ mode: "persistent" }), Object.assign({ instructions: "hi" }, task),
            { evs: [], reqs: [], dels: [], denied: [], asks: [] }).map((n) => n.textContent);
          const old = t({ state: "done", started: "1970-01-01T00:10:00Z" }), later = t({ state: "done", started: "1970-01-01T00:16:40Z" });  // the boot's second
          console.log(JSON.stringify([
            agentLine(boot), bootCard(boot).textContent.includes("Step 3 of 5, 4 s"),
            [fmtSecs(6), fmtSecs(125), fmtSecs(3700)],
            [taskStateText(t({ error: "tests need a Redis server" })), taskStateText(t({ agent_rc: 1 })), taskStateText(t({})),
             taskStateText(t({ error: "first\\nsecond" })), taskStateText(t({ error: long })).length, taskStateText(t({ state: "done", agent_rc: 0 }))],
            [errorBelow(t({ error: "short" })), errorBelow(t({ error: "first\\nsecond" })), errorBelow(t({ error: long })),
             errorBelow(t({ state: "interrupted", error: "x" }))],
            [at({}, [old, later]), at({}, [old]), at({}, [old, t({ state: "queued" })]), at({ running: false }, [old]),
             at({ boot_secs: undefined }, [old]), at({ state: "booting" }, [])],
            [end(t({ error: "tests need a Redis server", finished: "2020-10-14T05:12:00Z" })), end(t({ state: "done", finished: "2020-10-14T05:12:00Z" }))],
            [taskStateText(t({ agent_rc: -9 })), taskStateText(t({ state: "done", agent_rc: -9 })),
             taskStateText(t({ state: "interrupted", agent_rc: -9, by_you: true })), end(t({ state: "done", agent_rc: -9, finished: "2020-10-14T05:12:00Z" }))],
            [taskStateText(t({ state: "interrupted", agent_rc: -9, timed_out: true })),
             end(t({ state: "interrupted", timed_out: true, finished: "2020-10-14T05:12:00Z" }))],
            end(t({ state: "interrupted", time_limit_stop: true, created: "2020-10-14T05:12:00Z" })),
          ]));
        """)
        self.assertEqual(got, [
            "Starting VM (3 of 5)", True, ["6 s", "2 min 5 s", "1 h 1 min"],
            ["Failed: tests need a Redis server", "Failed: exit code 1", "Failed", "Failed: first", len("Failed: ") + 160, "Done"],
            [False, True, True, True],
            [1, 1, 1, -1, -1, -1],
            [["hi", "Failed: tests need a Redis server · Oct 14 05:12"], ["hi", "Task t1 done at Oct 14 05:12"]],
            ["Stopped (killed: time limit or out of memory)"] * 2 + ["Interrupted (exit code -9)",
             ["hi", "Stopped (killed: time limit or out of memory) · Oct 14 05:12"]],
            ["Stopped: the time limit ended it", ["hi", "Stopped: the time limit ended it · Oct 14 05:12"]],
            ["hi", "Not sent: the time limit stopped the VM · Oct 14 05:12"]])

    TASKS_PRELUDE = r"""
      const all = (n) => [n, ...(n.kids || []).flatMap((k) => (k instanceof Node ? all(k) : []))];
      const has = (n, cls) => (n.className || "").split(" ").includes(cls);
      const text = (n, cls) => find(n, cls)?.textContent ?? null;
      const cards = (n) => all(n).filter((x) => has(x, "tc"));
      STATE = { role: "owner", agents_list: [{ id: "a2", name: "web-fixer" }] };
      const t = (over) => Object.assign({ id: "t1", state: "done", created: "2026-12-16T07:48:00Z", instructions: "Do it." }, over);
    """

    def test_task_cards_show_a_title_and_a_tag_for_each_kind(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const a = { id: "a1", tasks: [], queue: [] };
          const bl = "Backlog item c87c176f: Show the word count in the status bar. Keep it small.\n\nWhen it's done, write c87c176f as one line to ~/outbox/backlog-done.md.";
          const kinds = [t({ instructions: "Check the sync API. Then the client types.\nAnd more." }), t({ instructions: "x".repeat(130) }),
            t({ instructions: bl, backlog: "c87c176f" }), t({ instructions: bl }), t({ schedule: "Daily digest" }), t({ from_agent: "a2" }),
            t({ state: "delivered", into: "t0" })];
          console.log(JSON.stringify(kinds.map((k) => { const c = taskRow(a, k); return [text(c, "task-title"), all(c).filter((x) => has(x, "task-tag")).map((x) => x.textContent),
            all(c).some((x) => x.textContent === "Show more")]; })));
        """)
        self.assertEqual(got, [
            ["Check the sync API.", [], True],
            ["x" * 119 + "…", [], True],
            ["Show the word count in the status bar.", ["Backlog"], True],
            ["Backlog item c87c176f: Show the word count in the status bar.", [], True],  # an older record: as it was sent
            ["Do it.", ["Scheduled: Daily digest"], False],
            ["Do it.", ["From web-fixer"], False],
            ["Do it.", ["Sent into a task"], False]])

    def test_a_pull_request_watch_task_is_tagged_with_the_number(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const c = taskRow({ id: "a1", tasks: [], queue: [] }, t({ pr_watch: 7 }));
          console.log(JSON.stringify(all(c).filter((x) => has(x, "task-tag")).map((x) => [x.textContent, x.attrs.title])));
        """)
        self.assertEqual(got, [["PR watch #7", "From the pull request watch"]])

    def test_the_pull_request_watch_switch_in_the_menu(self):
        """The owner's switch, with the sentence that says what it costs. Without a pull request in the agent's
        own repository it's off and says so. A paired device sees it but can't flip it."""
        got = self.run_js(r"""
          const ag = (extra) => Object.assign({ id: "a1", name: "coder", state: "ready", running: true, mode: "persistent", tasks: [], status: { key: "idle" },
            repo: "me/app", pr: "https://github.com/me/app/pull/7" }, extra);
          STATE = { role: "owner", agents_list: [] };
          const calls = [];
          api = async (m, u, body) => { calls.push([m, u, body]); return {}; };
          loadState = async () => {}; toast = () => {};
          const row = (a) => agentMenu(a).kids.find((k) => k.className.includes("pr-watch"));
          const state = (a) => { const r = row(a); const s = r.kids.find((k) => k.attrs.role === "switch"); return [r.textContent, s.attrs["aria-checked"], !!s.disabled]; };
          const on = row(ag()).kids.find((k) => k.attrs.role === "switch");
          on.fire("click"); await new Promise((r) => setTimeout(r));
          const out = { off: state(ag()), on: state(ag({ pr_watch: true })), none: state(ag({ pr: null })), other: state(ag({ pr: "https://github.com/else/where/pull/7" })),
            research: !row(ag({ profile: "research" })), calls };
          STATE.role = "device";
          out.device = state(ag({ pr_watch: true }));
          console.log(JSON.stringify(out));
        """)
        words = "Watch the pull requestTell coder when its PR's checks fail or a review comment arrives. Each one costs a turn."
        self.assertEqual(got["off"], [words, "false", False])
        self.assertEqual(got["on"], [words, "true", False])
        self.assertEqual(got["none"], ["Watch the pull requestNeeds a pull request", "false", True])
        self.assertEqual(got["other"], ["Watch the pull requestNeeds a pull request", "false", True])
        self.assertTrue(got["research"])
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/pr-watch", {"on": True}]])
        self.assertEqual(got["device"], [words, "true", True])

    def test_a_backlog_card_opens_to_the_items_text_only(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const k = t({ instructions: "Backlog item b1: Count words.\nIn the editor.\n\nWhen it's done, write b1 as one line to ~/outbox/backlog-done.md.", backlog: "b1" });
          const a = { id: "a1", tasks: [k], queue: [] };
          AV = { pane: new Node("div") }; SIGS = {};
          renderTasks(a);
          find(AV.pane, "task-title").fire("click");
          await new Promise((r) => setTimeout(r));
          console.log(JSON.stringify(text(AV.pane, "task-text")));
        """)
        self.assertEqual(got, "Count words.\nIn the editor.")

    def test_task_cards_status_chips(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const a = { id: "a1", tasks: [], queue: [] };
          const chip = (over) => { const c = find(taskRow(a, t(over)), "task-chip"); return [c.textContent, c.className, all(c).some((x) => /\bst-running\b/.test(x.attrs.class || ""))]; };
          console.log(JSON.stringify([chip({}), chip({ state: "failed", error: "pnpm test failed" }), chip({ agent_rc: 2 }),
            chip({ state: "interrupted", agent_rc: -9 }), chip({ state: "interrupted", timed_out: true }), chip({ state: "interrupted", by_you: true }),
            chip({ state: "running" }), chip({ state: "queued" }), chip({ state: "delivered", into: "t0" }), chip({ state: "delivered", into: "t0", lost: "refused" }),
            chip({ state: "cancelled" })]));
        """)
        self.assertEqual(got, [["Done", "tag task-chip ok", False], ["Failed", "tag task-chip err", False], ["Failed", "tag task-chip err", False],
                               ["Stopped", "tag task-chip warn", False], ["Stopped", "tag task-chip warn", False], ["Stopped", "tag task-chip ", False],
                               ["Running", "tag task-chip accent", True], ["Queued", "tag task-chip ", False], ["Delivered", "tag task-chip ok", False],
                               ["Delivered", "tag task-chip warn", False], ["Cancelled", "tag task-chip ", False]])

    def test_task_cards_meta_line(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          CHAT.a1 = { events: [{ k: "diff", task: "t1", add: 31, del: 4 }, { k: "diff", task: "t1", add: 1, del: 0 }, { k: "diff", task: "t9", add: 5, del: 5 },
            { k: "done", task: "t2", ms: 125000 }] };
          const a = { id: "a1", tasks: [], queue: [], pr: "https://github.com/me/app/pull/7", pr_ci: "passed" };
          const nums = chatNumbers(a);
          const meta = (over) => { const m = find(taskRow(a, t(over), false, nums), "tc-meta");
            return m.kids.filter((k) => k instanceof Node && k.textContent).map((k) => k.textContent); };
          const pr = (url) => { const p = find(taskRow(a, t({ pr: url }), false, nums), "pr-chip"); return [p.textContent, !!find(p, "st-dot"), p.attrs.href]; };
          console.log(JSON.stringify([
            meta({ started: "2026-12-16T07:48:00Z", finished: "2026-12-16T07:59:30Z", tokens: { in: 100000, out: 3000 }, attachments: ["a.png", "b.txt"] }),
            meta({ id: "t2" }), meta({ started: "2026-12-16T06:00:00Z", finished: "2026-12-16T07:05:00Z" }), meta({ id: "t3" }),
            pr("https://github.com/me/app/pull/7"), pr("https://github.com/me/app/pull/3"), find(taskRow(a, t({}), false, nums), "dstat").attrs.title]));
        """)
        self.assertEqual(got, [["07:48", "11 min", "103k tokens", "+32-4", "2 attached files", "Run again", "···"],
                               ["07:48", "2 min", "Run again", "···"],  # an older record: the time from its done event
                               ["07:48", "1 h 5 min", "+32-4", "Run again", "···"],
                               ["07:48", "Run again", "···"],
                               ["PR #7checks passed", True, "https://github.com/me/app/pull/7"],
                               ["PR #3", False, "https://github.com/me/app/pull/3"],  # not the agent's PR: its checks aren't known
                               "32 lines added, 4 removed"])

    def test_task_filters_count_and_narrow_the_list(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const a = { id: "a1", repo: "me/app", branch: "feat/x", queue: [], tasks: [t({ id: "d1" }), t({ id: "f1", state: "failed", error: "boom" }),
            t({ id: "k1", state: "interrupted", agent_rc: -9 }), t({ id: "s1", schedule: "Digest" }), t({ id: "y1", state: "interrupted", by_you: true })] };
          STATE.agents_list.push(a);
          AV = { pane: new Node("div") }; SIGS = {}; TASK_FILTER = "all";
          renderTasks(a);
          const chips = () => find(AV.pane, "task-filters").kids.filter((k) => has(k, "chip")).map((k) => [k.textContent, has(k, "on")]);
          const out = [chips(), cards(AV.pane).length, text(AV.pane, "tip-box"), all(AV.pane).some((x) => has(x, "task-day"))];
          find(AV.pane, "task-filters").kids[1].fire("click");
          out.push(chips()[1], cards(AV.pane).map((c) => text(c, "task-title")));
          find(AV.pane, "task-filters").kids[3].fire("click");
          out.push(text(AV.pane, "dashed-empty"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[["All5", True], ["Failed2", False], ["Scheduled1", False], ["Delivered0", False]], 5,
                               "Times are in UTC. Tasks run on feat/x unless the task says otherwise.", True,
                               ["Failed2", True], ["Do it.", "Do it."], "No delivered tasks."])

    def test_task_menu_actions(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          globalThis.CSS = { escape: (s) => s };
          const tabs = [], seen = [], calls = [];
          switchTab = (tab) => tabs.push(tab);
          api = async (m, u, b) => { calls.push([m, u]); return {}; };
          loadState = async () => {}; pollAgent = () => {}; toast = () => {}; confirmModal = async () => true;
          const a = { id: "a1", state: "ready", queue: ["q1", "q2"], tasks: [t({ id: "d1" }), t({ id: "f1", state: "failed", error: "boom" }), t({ id: "r1", state: "running" }),
            t({ id: "q1", state: "queued" }), t({ id: "q2", state: "queued" }), t({ id: "v1", state: "delivered", into: "d1" })] };
          AV = { chat: { querySelector: (sel) => ({ scrollIntoView: () => seen.push(sel) }) } };
          const items = (id, first) => { const m = taskMenu(a, a.tasks.find((x) => x.id === id), first);
            return m.kids.map((k) => k.textContent + (k.disabled ? " (off)" : "")); };
          const out = ["d1", "f1", "r1"].map((id) => items(id)).concat([items("q1", true), items("q2", false), items("v1")]);
          const click = (id, label) => taskMenu(a, a.tasks.find((x) => x.id === id), false).kids.find((k) => k.textContent === label).fire("click");
          click("f1", "Show log"); click("v1", "Open in chat"); click("d1", "Open in chat"); click("q2", "Remove from queue"); click("q2", "Move up");
          await new Promise((r) => setTimeout(r));
          out.push(tabs, seen, calls);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [["Run again", "Open in chat"], ["Run again", "Open in chat", "Show log"], ["Open in chat"],
                               ["Send now", "Move up (off)", "Remove from queue"], ["Send now", "Move up", "Remove from queue"], ["Run again", "Open in chat"],
                               ["logs", "chat", "chat"], ['[data-ck="td1"]', '[data-ck="td1"]'],  # a delivered message sits in the task it went into
                               [["POST", "/api/agents/a1/tasks/q2/cancel"], ["POST", "/api/agents/a1/tasks/q2/move-up"]]])

    def test_a_failed_task_shows_its_reason_and_show_log(self):
        got = self.run_js(self.TASKS_PRELUDE + r"""
          const tabs = [];
          switchTab = (tab) => tabs.push(tab);
          const a = { id: "a1", tasks: [], queue: [] };
          const f = t({ state: "failed", error: "pnpm test failed: 3 tests in export.test.ts" });
          const desk = taskRow(a, f), done = taskRow(a, t({}));
          const btn = (c, label) => all(c).find((x) => x.tag === "button" && x.textContent === label);
          btn(desk, "Show log").fire("click");
          window.matchMedia = () => ({ matches: true });
          const phone = taskRow(a, f);
          console.log(JSON.stringify([find(desk, "tc-why").className, text(desk, "tc-why"), !!btn(desk, "Run again"), !!btn(done, "Show log"), tabs,
            !!btn(phone, "Show log"), !!btn(phone, "Run again"), !!find(find(phone, "tc-top"), "task-more")]));
        """)
        self.assertEqual(got, ["small pretty tc-why err clamp2", "pnpm test failed: 3 tests in export.test.ts", True, False, ["logs"],
                               False, False, True])  # a phone has them in the ··· sheet, next to the title


    def test_task_status_words_and_groups(self):
        got = self.run_js("""
          const s = (t) => taskStatus(Object.assign({ state: "done" }, t));
          const words = [s({ agent_rc: 0 }), s({}), s({ agent_rc: -9 }), s({ state: "failed", agent_rc: -9 }), s({ state: "failed", error: "push refused" }),
            s({ agent_rc: 2 }), s({ state: "failed" }), s({ state: "interrupted", by_you: true }), s({ state: "queued" }), s({ state: "cancelled" }),
            s({ state: "interrupted", timed_out: true }), s({ state: "interrupted", agent_rc: -9, timed_out: true }),
            s({ state: "interrupted", time_limit_stop: true }), s({ state: "interrupted" })];
          const t = (id, state, created) => ({ id, state, created, instructions: id });
          const a = { queue: ["q2", "q1"], tasks: [t("old", "done", "2026-10-12T08:00:00Z"), t("y1", "done", "2026-10-13T08:00:00Z"),
            t("y2", "failed", "2026-10-13T09:00:00Z"), t("run", "running", "2026-10-14T05:00:00Z"), t("q1", "queued", "2026-10-14T05:01:00Z"),
            t("q2", "queued", "2026-10-14T05:02:00Z")] };
          const g = taskGroups(a), now = new Date("2026-10-14T12:00:00Z");
          console.log(JSON.stringify({ words, running: g.running.map((x) => x.id), queued: g.queued.map((x) => x.id),
            days: g.days.map((d) => [dayLabel(d.day, now), d.tasks.map((x) => x.id)]), older: dayLabel("2025-12-31", now) }));
        """)
        self.assertEqual(got["words"], [["Done", "ok"], ["Done", "ok"], ["Stopped (killed: time limit or out of memory)", "warn"],
                                        ["Stopped (killed: time limit or out of memory)", "warn"], ["Failed: push refused", "err"],
                                        ["Failed (exit code 2)", "err"], ["Failed", "err"], ["Stopped by you", "muted"],
                                        ["Queued", "muted"], ["Cancelled", "muted"],
                                        ["Stopped: the time limit ended it", "warn"], ["Stopped: the time limit ended it", "warn"],
                                        ["Not sent: the time limit stopped the VM", "warn"], ["Cut off when the VM stopped", "muted"]])
        self.assertEqual((got["running"], got["queued"]), (["run"], ["q2", "q1"]))
        self.assertEqual(got["days"], [["Yesterday", ["y2", "y1"]], ["Mon, Oct 12", ["old"]]])
        self.assertEqual(got["older"], "Wed, Dec 31, 2025")

    def test_file_list_order_ages_and_counts(self):
        got = self.run_js("""
          const e = (name, kind, size, mtime) => ({ name, kind, size, mtime });
          const list = [e("b.txt", "file", 10, 300), e("A.md", "file", 500, 100), e("src", "dir", 0, 50), e("a10.png", "file", 5, 200),
            e("a9.png", "file", 5, 400), e("docs", "dir", 0, 900)];
          const names = (key, dir) => sortEntries(list, { key, dir }).map((x) => x.name);
          const now = Date.parse("2026-10-14T12:00:00Z"), at = (s) => Date.parse(s) / 1000;
          console.log(JSON.stringify({ name: names("name", 1), nameDown: names("name", -1), size: names("size", -1), added: names("added", -1),
            ages: [fileAge(at("2026-10-14T05:03:00Z"), now), fileAge(at("2026-10-11T05:03:00Z"), now), fileAge(at("2026-09-20T00:00:00Z"), now),
              fileAge(at("2026-05-01T00:00:00Z"), now), fileAge(at("2023-01-01T00:00:00Z"), now), fileAge(0, now)],
            counts: [folderCount(list), folderCount([list[0]]), folderCount([])] }));
        """)
        self.assertEqual(got["name"], ["docs", "src", "A.md", "a9.png", "a10.png", "b.txt"])  # folders first, A to Z, numbers in order
        self.assertEqual(got["nameDown"], ["src", "docs", "b.txt", "a10.png", "a9.png", "A.md"])
        self.assertEqual(got["size"], ["docs", "src", "A.md", "b.txt", "a10.png", "a9.png"])
        self.assertEqual(got["added"], ["docs", "src", "a9.png", "b.txt", "a10.png", "A.md"])
        self.assertEqual(got["ages"], ["05:03", "3 d", "3 w", "5 mo", "3 y", ""])
        self.assertEqual(got["counts"], ["2 folders, 4 files", "1 file", "Empty"])

    def test_the_sandbox_card_summaries(self):
        got = self.run_js(SANDBOX + """
          const checks = (bad) => Object.fromEntries(Array.from({ length: 15 }, (_, i) => [`check ${i + 1}`, !bad.includes(i + 1)]));
          const hosts = Array.from({ length: 12 }, (_, i) => `h${i}.example.com`);
          const out = {};
          sandbox(agent({ egress_extra: hosts, selftest: checks([]) }));
          out.quiet = [summary("Network"), summary("Self-test"), summary("MCP servers, plugins and skills"), !!find(card("Self-test"), "ok")];
          const blocked = ["a.example.com", "b.example.com", "c.example.com"].map((host) => ({ host, port: 443, count: 2, last: "2026-12-17T10:00:00Z" }));
          sandbox(agent({ id: "a2", egress_extra: hosts, selftest: checks([4, 9]), mcp: ["gh"], plugins: ["p"], skills: ["s"] }), "owner", blocked);
          out.alert = [summary("Network"), summary("Self-test"), find(card("Self-test"), "sbx-fail").textContent, summary("MCP servers, plugins and skills"),
            find(card("Network"), "sbx-alert").textContent];
          // where the hosts come from: an MCP server's and its project's count too
          sandbox(agent({ id: "a3", egress_extra: ["one.example.com"], project: "p1", mcp: ["gh"] }));
          out.counted = summary("Network");
          sandbox(agent({ id: "a4", egress_extra: ["one.example.com"] }));
          out.one = [summary("Network"), summary("Self-test")];
          sandbox(agent({ id: "a5" }));
          out.none = summary("Network");
          sandbox(agent({ id: "a6", profile: "research", mcp: ["gh"] }));
          out.research = [cards().map((c) => find(c, "sbx-title").textContent), summary("Network"), summary("MCP servers"), !!find(card("Network"), "sbx-chev")];
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got["quiet"], ["Global allowlist plus 12 extra hosts", "All 15 passed, last boot", "None turned on", True])
        self.assertEqual(got["alert"], ["Global allowlist plus 13 extra hosts3 blocked requests", "13 of 15 passed, last bootcheck 4", "check 4", "3 on",
                                        "3 blocked requests"])
        self.assertEqual(got["counted"], "Global allowlist plus 3 extra hosts")
        self.assertEqual(got["one"], ["Global allowlist plus 1 extra host", "Not run yet"])
        self.assertEqual(got["none"], "Global allowlist only")
        self.assertEqual(got["research"], [["Network", "Self-test", "Instructions", "MCP servers", "Machine", "Limits"], "Open web", "1 on", False])

    def test_a_sandbox_card_opens_when_it_needs_you_and_remembers_your_choice(self):
        got = self.run_js(SANDBOX + """
          const blocked = [{ host: "a.example.com", port: 443, count: 2, last: "2026-12-17T10:00:00Z" }];
          const open = () => ["Network", "Self-test", "MCP servers, plugins and skills"].map(isOpen);
          const a = agent({ selftest: { "check 1": true, "check 2": true } }), b = agent({ id: "b1", selftest: { "check 1": false, "check 2": true } });
          const out = [];
          sandbox(a); out.push(open());  // nothing needs you: all closed
          sandbox(a, "owner", blocked); out.push(open());  // a blocked request opens Network
          find(card("Network"), "sbx-head").fire("click"); out.push(open());  // you closed it
          sandbox(a, "owner", blocked.concat([{ ...blocked[0], host: "b.example.com" }])); out.push(open());  // and it stays closed
          find(card("MCP servers, plugins and skills"), "sbx-head").fire("click"); out.push(open());
          sandbox(b); out.push(open());  // a failed check opens Self-test, and the other agent's choices aren't this one's
          AV = null; sandbox(a, "owner", blocked); out.push(open());  // back on the first agent: as you left it
          out.push(find(card("Network"), "sbx-title").attrs["aria-expanded"], find(card("MCP servers, plugins and skills"), "sbx-title").attrs["aria-expanded"]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[False, False, False], [True, False, False], [False, False, False], [False, False, False], [False, False, True],
                               [False, True, False], [False, False, True], "false", "true"])

    def test_the_network_card_lists_blocked_requests_first_then_the_host_chips(self):
        got = self.run_js(SANDBOX + """
          const blocked = [{ host: "repo.example.com", port: 443, count: 7, last: "2026-12-17T10:00:00Z" }];
          const a = agent({ egress_extra: ["own.example.com"], project: "p1", mcp: ["gh"] });
          sandbox(a, "owner", blocked);
          const net = card("Network"), body = find(net, "sbx-body");
          const out = { parts: byCls(body, "sbx-sub").map((s) => s.kids[0].textContent),
            chips: byCls(net, "sbx-host").map((c) => [c.kids[0].textContent, !!find(c, "sbx-x"), (find(c, "sbx-from") || { textContent: "" }).textContent]),
            row: byCls(find(net, "blocked-row"), "btn").map((b) => b.textContent), tip: find(find(net, "sbx-head"), "tip-box").textContent };
          find(net, "sbx-x").fire("click");
          button(net, "project").fire("click");
          button(net, "Allow").fire("click");
          button(net, "Deny").fire("click");
          await settle();
          const add = find(net, "sbx-add").kids[0];
          add.value = "  docs.example.com "; add.fire("keydown", { key: "Enter" });
          await settle();
          out.calls = calls.filter((c) => c[0] !== "toast");
          out.cleared = add.value;
          // a paired device: Allow and Deny, no Everywhere…, and the add field keeps to the standard ports
          calls.length = 0; AV = null;
          sandbox(a, "device", blocked);
          out.device = byCls(find(card("Network"), "blocked-row"), "btn").map((b) => b.textContent);
          const dadd = find(card("Network"), "sbx-add").kids[0];
          dadd.value = "ssh.example.com:22"; dadd.fire("keydown", { key: "Enter" });
          dadd.value = "ok.example.com"; dadd.fire("keydown", { key: "Enter" });
          await settle();
          out.deviceCalls = calls.filter((c) => c[0] !== "toast" || c[2]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got["parts"], ["Blocked requests", "Extra hosts", "Global allowlist"])
        self.assertEqual(got["chips"], [["mcp.example.com", False, "MCP"], ["proj.example.com", False, "project"], ["own.example.com", True, ""]])
        self.assertEqual(got["row"], ["Allow", "Deny", "Everywhere…"])
        self.assertIn("Only allowlisted sites are reachable", got["tip"])
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/disallow", {"host": "own.example.com"}], ["go", "project", {"projectId": "p1"}],
                                        ["POST", "/api/agents/a1/allow", {"host": "repo.example.com", "scope": "agent"}],
                                        ["POST", "/api/agents/a1/denials/dismiss", {"host": "repo.example.com", "port": 443}],
                                        ["POST", "/api/agents/a1/allow", {"host": "docs.example.com", "scope": "agent"}]])
        self.assertEqual(got["cleared"], "")
        self.assertEqual(got["device"], ["Allow", "Deny"])
        self.assertEqual(got["deviceCalls"], [["toast", "Other ports can only be allowed from the panel on your PC.", True],
                                              ["POST", "/api/agents/a1/allow", {"host": "ok.example.com", "scope": "agent"}]])

    def test_the_self_test_card_lists_failures_first_in_one_column(self):
        got = self.run_js(SANDBOX + """
          const a = agent({ selftest: { "check 1": true, "check 2": false, "check 3": true } });
          sandbox(a);
          const list = find(card("Self-test"), "sbx-checks");
          console.log(JSON.stringify([list.kids.map((k) => [k.className, k.textContent])]));
        """)
        self.assertEqual(got, [[["check err", "✗check 2"], ["check", "✓check 1"], ["check", "✓check 3"]]])

    def test_the_instructions_card_shows_two_lines_until_you_edit(self):
        got = self.run_js(SANDBOX + """
          const text = "## Role\\n\\n- You coordinate.\\n- Keep the plan.";
          const a = agent({ claude_md: text });
          const ta = () => find(card("Instructions"), "editor");
          const preview = () => { const p = find(card("Instructions"), "sbx-preview"); return p ? p.kids.map((k) => k.textContent) : null; };
          const out = [];
          sandbox(a); out.push([preview(), !!ta(), !!button(card("Instructions"), "Edit")]);
          button(card("Instructions"), "Edit").fire("click");
          out.push([preview(), ta().value, AV.instr.save.disabled, find(card("Instructions"), "row").textContent]);
          ta().value = "Be brief."; ta().fire("input");
          out.push([AV.instr.save.disabled, AV.instr.note.textContent]);
          sandbox(a); out.push(ta().value);  // a redraw keeps the draft
          button(card("Instructions"), "Cancel").fire("click");
          out.push([preview(), AV.instr.ta.value]);
          button(card("Instructions"), "Edit").fire("click");
          ta().value = "Be brief."; ta().fire("input");
          button(card("Instructions"), "Save").fire("click");
          await settle(); await settle();
          out.push([calls.filter((c) => c[0] === "POST"), !!preview()]);
          sandbox(agent({ id: "a2" })); out.push(preview());
          AV = null; sandbox(a, "device");
          out.push([preview(), !!button(card("Instructions"), "Edit"), !!ta()]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], [["## Role", "- You coordinate."], False, True])
        self.assertEqual(got[1], [None, "## Role\n\n- You coordinate.\n- Keep the plan.", True, "Used from its next task.CancelSave"])
        self.assertEqual(got[2], [False, "Unsaved changes"])
        self.assertEqual(got[3], "Be brief.")
        self.assertEqual(got[4], [["## Role", "- You coordinate."], "## Role\n\n- You coordinate.\n- Keep the plan."])
        self.assertEqual(got[5], [[["POST", "/api/agents/a1/claude-md", {"text": "Be brief."}]], True])
        self.assertEqual(got[6], ["None yet"])
        self.assertEqual(got[7], [["## Role", "- You coordinate.", "Changed on your PC."], False, False])

    def test_the_machine_and_limits_cards_keep_their_rows_and_calls(self):
        got = self.run_js(SANDBOX + """
          const a = agent({ state: "stopped", running: false, mem_used_mb: 775 });
          sandbox(a);
          const out = { machine: rows("Machine"), limits: rows("Limits"), id: find(card("Machine"), "mono").textContent };
          const sel = (title, label) => all(card(title), (x) => x.tag === "select" && x.attrs["aria-label"] === label)[0];
          const pick = (s, v) => { s.value = v; s.fire("change"); };
          pick(sel("Machine", "VM image"), "");
          pick(sel("Machine", "Route"), "tor");
          pick(sel("Limits", "vCPUs"), "4"); button(card("Limits"), "Save").fire("click");
          await settle();
          pick(sel("Limits", "Task limit"), "240"); button(sel("Limits", "Task limit").parent, "Save").fire("click");
          await settle();
          out.calls = calls.filter((c) => c[0] === "POST").map((c) => c.slice(1));
          out.owner = [!!button(card("Machine"), "Add"), !!button(card("Machine"), "Edit"), !sel("Limits", "vCPUs").disabled];
          // a paired device: no host folder or policy changes, and sizes only from the PC
          AV = null; sandbox(a, "device");
          out.device = [!!button(card("Machine"), "Add"), !!button(card("Machine"), "Edit"), card("Machine").textContent.includes("Changed on your PC"),
            sel("Limits", "vCPUs").disabled, find(byCls(card("Limits"), "sbx-kv")[0], "tip-box").textContent];
          // running: what it uses now is in the Limits header, and sizes wait for a stop
          AV = null; sandbox(Object.assign({}, a, { state: "ready", running: true }));
          out.running = [find(find(card("Limits"), "sbx-head"), "muted").textContent, sel("Limits", "vCPUs").disabled];
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got["machine"], ["Lifecycle", "Disk", "VM image", "Host folder", "Route", "Secrets", "Policy"])
        self.assertEqual(got["limits"], ["Size", "Bash command", "Background", "Task", "Check in after"])
        self.assertEqual(got["id"], "a1")
        self.assertEqual(got["calls"], [["/api/agents/a1/image", {"image": None}], ["/api/agents/a1/route", {"route": "tor"}],
                                        ["/api/agents/a1/resources", {"cpus": 4, "memory_mb": 4096, "disk_gb": 40}],
                                        ["/api/agents/a1/limits", {"task_limit_minutes": 240}]])
        self.assertEqual(got["owner"], [True, True, True])
        self.assertEqual(got["device"], [False, False, True, True, "Changed on your PC. Idle VMs give unused memory back to your PC."])
        self.assertEqual(got["running"], ["Using 775 MiB now", True])

    def test_the_memory_in_use_changes_without_redrawing_the_sandbox(self):
        got = self.run_js("""
          const a = { id: "a1", name: "x", state: "ready", running: true, mode: "ephemeral", profile: "coding", repo: "me/app", tasks: [],
            cpus: 2, memory_mb: 4096, mem_used_mb: 900 };
          STATE = { role: "owner", agents_list: [a], vm_defaults: { max_cpus: 8, max_memory_mb: 16384 }, images: [], mcp_servers: {}, projects: [],
            secret_names: { agents: {}, research: [] } };
          AV = { id: "a1", pane: new Node("div") };
          document.activeElement = document.body;
          const out = [];
          for (const mb of [900, 2048, 3000]) { a.mem_used_mb = mb; renderSandbox(a); out.push([AV.pane.redraws, AV.memUsed.textContent]); }
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[1, "Using 900 MiB now"], [1, "Using 2 GiB now"], [1, "Using 2.9 GiB now"]])

    def test_the_round_limit_line(self):
        got = self.run_js("""
          const row = (limit, a) => { STATE = { yolo_rounds: limit, role: "owner" }; AV = { id: "a1" }; return roundLimitRow(Object.assign({ id: "a1" }, a)).textContent; };
          console.log(JSON.stringify([row(3, { yolo_rounds: 1 }), row(null, {}), row(3, { yolo_rounds: 3, yolo_paused: true })]));
        """)
        self.assertEqual(got, [
            "Round limitPauses for you after 3 auto-approved rounds in a row (1 of 3 used).Applies to every agent.",
            "Round limitNo limit. Set one to pause for you after that many auto-approved rounds in a row.Applies to every agent.",
            "Round limitPaused after 3 automatic rounds. New questions wait in the inbox until you message this agent.Applies to every agent."])

    def test_the_bash_and_task_limit_rows(self):
        got = self.run_js("""
          const row = (role, a, pick) => { STATE = { role, vm_defaults: { task_timeout_minutes: 120 } }; AV = { id: "a1", lim: { aid: "a1", ...pick } };
            resetPicks(Object.assign({ id: "a1" }, a));
            const r = limitRow(Object.assign({ id: "a1" }, a), "task_limit_minutes", "Task time limit", 120, [30, 60, 120, 240, 1440], "A task that runs longer is stopped.");
            const sel = find(r, "select");
            // the explanation is behind the (i) next to the name; only an out-of-range value shows a note
            return [r.kids[0].kids[0].textContent, sel.kids.map((o) => o.textContent), sel.value, !!find(r, "primary"),
              find(r, "tip-box").textContent, (r.kids[2] && r.kids[2].textContent) || ""]; };
          console.log(JSON.stringify([row("owner", {}), row("owner", { task_limit_minutes: 90 }), row("owner", {}, { task_limit_minutes: 240 }),
            row("owner", { task_limit_minutes: 240 }, { task_limit_minutes: 240 }), row("device", { task_limit_minutes: 1440 }, { task_limit_minutes: 30 }),
            row("owner", { task_limit_minutes: null, limits_ignored: ["task_limit_minutes"] })]));
        """)
        self.assertEqual(got[0], ["Task time limit", ["Default (2 h)", "30 min", "1 h", "4 h", "24 h"], "", False,
                                  "A task that runs longer is stopped. Applies from the next message you send.", ""])
        self.assertEqual(got[1][1:3], [["Default (2 h)", "30 min", "1 h", "90 min", "4 h", "24 h"], 90])  # a value set through the API
        self.assertEqual(got[2][1:4], [["Default (2 h)", "30 min", "1 h", "4 h", "24 h"], 240, True])  # picked: Save appears
        self.assertFalse(got[3][3])  # saved
        self.assertEqual(got[4][2:4], [30, True])  # a phone may change it too
        self.assertEqual(got[5][2:4] + got[5][5:], ["", False, "The saved value is out of range, so the default applies."])

    def test_the_check_in_row(self):
        got = self.run_js("""
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return {}; };
          toast = () => {}; loadState = async () => {};
          let a = { id: "a1" };
          agentById = () => a;
          STATE = { role: "device", agents_list: [a] }; AV = { id: "a1" };
          const look = (r) => { const c = AV.checkin; return [r.kids[0].kids[0].textContent, c.mins.value, c.ktok.value, c.mins.attrs.placeholder, c.save.hidden]; };
          const out = [look(checkinRow(a))];
          a = { id: "a1", checkin_minutes: 30, checkin_ktokens: 200 };
          out.push(look(checkinRow(a)));  // saved elsewhere: the fields follow
          AV.checkin.mins.value = "45"; AV.checkin.mins.fire("input");
          out.push(look(checkinRow(a)));  // changed: kept through a redraw, and Save shows
          AV.checkin.ktok.value = "0"; AV.checkin.ktok.fire("input");
          AV.checkin.save.fire("click");
          await new Promise((r) => setTimeout(r));
          a = { id: "a1", checkin_minutes: 45, checkin_ktokens: null, limits_ignored: [] };
          out.push(look(checkinRow(a)));
          const ignored = checkinRow({ id: "a1", limits_ignored: ["checkin_minutes"] }).textContent.includes("out of range, so it's off");
          console.log(JSON.stringify([out, calls, ignored]));
        """)
        rows, calls, ignored = got
        self.assertEqual(rows[0], ["Check in after", "", "", "Off", True])
        self.assertEqual(rows[1], ["Check in after", "30", "200", "Off", True])
        self.assertEqual(rows[2][1:3] + rows[2][4:], ["45", "200", False])
        self.assertEqual(calls, [["POST", "/api/agents/a1/limits", {"checkin_minutes": 45, "checkin_ktokens": 0}]])  # a phone may too
        self.assertEqual(rows[3][1:3] + rows[3][4:], ["45", "", True])
        self.assertTrue(ignored)

    def test_tokens_so_far_and_check_ins_in_the_working_line_and_tasks(self):
        got = self.run_js("""
          STATE = { role: "owner", agents_list: [] };
          const started = new Date(Date.now() - (32 * 60 + 5) * 1000).toISOString();
          const t = { id: "t1", state: "running", created: started, started, instructions: "Build it.", tokens: { in: 150000, out: 30000 }, checkins: 2 };
          const a = { id: "a1", tasks: [t], queue: [] };
          const older = { ...t, tokens: undefined, checkins: undefined };  // an older runner: no tokens
          console.log(JSON.stringify([workingText(t, []), workingText(older, []), taskRow(a, t).textContent, taskRow(a, { ...t, checkins: 1 }).textContent,
            taskRow(a, older).textContent]));
        """)
        self.assertEqual(got[0], "Working for 32 min 5 s · 180k tokens")
        self.assertEqual(got[1], "Working for 32 min 5 s")
        self.assertIn("180k tokens2 check-ins", got[2])
        self.assertIn("1 check-in", got[3])
        self.assertNotIn("tokens", got[4])
        self.assertNotIn("check-in", got[4])

    def test_the_background_work_limit_row(self):
        got = self.run_js("""
          const row = (a) => { STATE = { role: "owner", vm_defaults: { task_timeout_minutes: 120 } }; AV = { id: "a1", lim: { aid: "a1" } };
            resetPicks(Object.assign({ id: "a1" }, a));
            const r = limitRow(Object.assign({ id: "a1" }, a), "bg_limit_minutes", "Background work limit", 10, [0, 30, 60], "x");
            const sel = find(r, "select");
            return [sel.kids.map((o) => o.textContent), sel.value]; };
          console.log(JSON.stringify([row({}), row({ bg_limit_minutes: 0 })]));
        """)
        self.assertEqual(got[0], [["Default (10 min)", "Until the task ends", "30 min", "1 h"], ""])
        self.assertEqual(got[1][1], 0)  # waiting until the task ends is a choice of its own, not the default

    def test_state_words(self):
        got = self.run_js("""
          const t = (status) => statusText({ status });
          console.log(JSON.stringify([t({ key: "running", queued: 0 }), t({ key: "running", queued: 2 }), t({ key: "waiting", items: 3 }),
            t({ key: "idle" }), t({ key: "starting" }), t({ key: "stopping" }), t({ key: "stopped" }), t({ key: "failed" }),
            t({ key: "<b>" }), t(undefined), statusKey({ status: { key: "constructor" } }),
            t({ key: "idle", stops_at: Date.now() / 1000 + 28.5 * 60 }), t({ key: "idle", stops_at: Date.now() / 1000 - 5 })]));
        """)
        self.assertEqual(got, ["Running", "Running and 2 queued", "Waiting for you", "Idle", "Starting", "Stopping",
                               "Stopped", "Failed", "Stopped", "Stopped", "stopped", "Idle, stops in 29 min", "Idle, stops in 1 min"])

    def test_short_state_words_and_boot_steps(self):
        got = self.run_js("""
          STATE = { policy_version: 3 };
          const s = (status, extra) => statusShort(Object.assign({ status }, extra));
          const boot = (phase, mode) => statusText({ status: { key: "starting" }, state: "booting", boot_phase: phase, mode });
          console.log(JSON.stringify([s({ key: "running", queued: 3 }), s({ key: "running", queued: 0 }), s({ key: "waiting", items: 2 }),
            s({ key: "starting" }), s({ key: "idle", stops_at: Date.now() / 1000 + 600 }), s({ key: "stopped" }), s({ key: "failed" }),
            s({ key: "stopping" }), boot("allocate"), boot("boot"), boot("memory", "memory"), boot("selftest", "memory"),
            boot(null), boot("from-a-newer-runner")]));
        """)
        self.assertEqual(got, ["Running +3", "Running", "Needs you", "Starting…", "Idle", "Stopped", "Failed", "Stopping",
                               "Starting (1 of 5)", "Starting (3 of 5)", "Starting (5 of 6)", "Starting (6 of 6)", "Starting", "Starting"])

    def test_state_icons(self):
        got = self.run_js("""
          const shape = (k) => { const s = stateIcon(k); return [s.attrs.class, s.attrs.width, s.kids.map((c) => c.tag + (c.attrs["stroke-dasharray"] ? " dashed" : "")).join(" ")]; };
          console.log(JSON.stringify(["running", "waiting", "idle", "starting", "stopping", "stopped", "failed"].map(shape)));
        """)
        self.assertEqual(got, [["st-icon st-running", "12", "circle path"], ["st-icon st-waiting", "12", "circle rect circle"],
                               ["st-icon st-idle", "12", "circle"], ["st-icon st-starting", "12", "circle dashed"],
                               ["st-icon st-stopping", "12", "circle dashed"], ["st-icon st-stopped", "12", "rect"],
                               ["st-icon st-failed", "12", "circle path"]])

    def test_the_header_status_says_what_it_waits_on_and_lists_it(self):
        got = self.run_js("""
          const ag = (key, extra) => Object.assign({ id: "a1", name: "coder", status: { key } }, extra);
          const did = [];
          review = (k) => did.push("review " + k); answerAsk = (it) => did.push("answer " + it.key);
          switchTab = (t) => did.push("tab " + t); openInbox = () => did.push("inbox");
          let pop = null;
          openPop = (anchor, node) => { pop = node; };
          const item = (kind, key, agent) => ({ kind, key, agent: agent || "a1", text: "How do tables render?", questions: [{ question: "Which port?", header: "Port" }] });
          const status = (a) => { const b = statusButton(a, () => a); return [find(b, "st-dot").className, b.attrs.title, b.textContent]; };
          const list = (a) => { statusButton(a, () => a).fire("click");
            const rows = pop.kids.filter((k) => k.className === "menu-item");
            const out = [pop.kids[0].textContent, rows.map((r) => r.textContent)];
            rows.forEach((r) => r.fire("click"));
            return out; };
          const out = [];
          INBOX.items = [item("research", "r1"), item("network", "n1", "other")]; out.push(status(ag("waiting")), list(ag("waiting")));
          INBOX.items = [item("research", "r1"), item("research", "r2")]; out.push(waitingOn(ag("waiting"))[1]);
          INBOX.items = [item("network", "n1"), item("research", "r2"), item("findings", "f1")]; out.push(waitingOn(ag("waiting"))[1]);
          INBOX.items = [item("findings", "f1"), item("findings", "f2")]; out.push(waitingOn(ag("waiting"))[1]);
          INBOX.items = [item("questions", "q1"), item("backlog", "b1")]; out.push(status(ag("waiting")), list(ag("waiting")));
          INBOX.items = []; out.push(status(ag("waiting")), list(ag("waiting")));  // the inbox hasn't caught up yet
          out.push(list(ag("failed")), status(ag("running", { status: { key: "running", queued: 3 } })));
          out.push(...["idle", "starting", "stopped", "failed"].map((k) => find(statusButton(ag(k), () => null), "st-dot").className));
          console.log(JSON.stringify([out, did]));
        """)
        self.assertEqual(got, [[
            ["st-dot warn", "Waiting for you: a research request", "Waiting for youNeeds you1"],
            ["Waiting for you", ["A research requestHow do tables render?", "Open Tasks"]],
            "2 requests", "a blocked site and 2 more", "findings to review",
            ["st-dot warn", "Waiting for you: a question and 1 more", "Waiting for youNeeds you2"],
            ["Waiting for you", ["A questionWhich port?", "A backlog itemAdd to its backlog?", "Open Tasks"]],
            ["st-dot warn", "Waiting for you", "Waiting for youNeeds you"], ["Waiting for you", ["Open the inbox"]],
            ["Failed", ["Open the logs"]],
            ["st-dot ok", "Running and 3 queued", "Running and 3 queuedRunning +3"],
            "st-dot off", "st-dot run", "st-dot off", "st-dot err"],
            ["review r1", "tab tasks", "answer q1", "review b1", "tab tasks", "inbox", "tab logs"]])

    def test_the_header_has_two_lines_for_each_state(self):
        got = self.run_js(r"""
          const base = { id: "a1", name: "coder", state: "ready", running: true, repo: "me/app", branch: "agent/x", mode: "persistent", tasks: [] };
          const ag = (extra) => Object.assign({}, base, extra);
          STATE = { role: "owner", agents_list: [], egress_ports: [443] };
          CHAT.a1 = { events: [{ k: "diff", task: "t1", add: 10, del: 1 }, { k: "diff", task: "t1", add: 2, del: 0 }, { k: "text", task: "t1" }] };
          EXTRA.a1 = { deliveries: [], denials: [{ host: "x.com" }, { host: "y.com" }, { host: "z.com" }] };
          const popped = [];
          openPop = (anchor, node) => popped.push(node.textContent);
          const head = (a) => { AV = { id: "a1", head: new Node("div"), sub: new Node("div") }; SIGS = {}; renderHead(a);
            const shown = (n) => n.kids.filter((k) => k instanceof Node).map((k) => [k.className, k.textContent]);
            return [shown(AV.head), shown(AV.sub)]; };
          INBOX.items = [{ kind: "research", key: "r1", agent: "a1", text: "How?" }, { kind: "research", key: "r2", agent: "a1", text: "Why?" }];
          const waiting = head(ag({ status: { key: "waiting" }, pr: "https://github.com/me/app/pull/7", pr_ci: "passed",
            context: { used: 124000, window: 200000 }, tasks: [{ id: "t1", state: "done" }] }));
          const chip = AV.head.kids[5].attrs.title;
          INBOX.items = [];
          const working = head(ag({ status: { key: "running" }, tasks: [{ id: "t1", state: "done" }, { id: "t2", state: "running" }] }));
          EXTRA.a1 = { deliveries: [], denials: [] };
          const idle = head(ag({ status: { key: "idle" }, tasks: [{ id: "t1", state: "done" }] }));
          const stopped = head(ag({ state: "stopped", running: false, status: { key: "stopped" } }));
          AV.head.kids[4].fire("click");
          const stoppedPr = head(ag({ state: "stopped", running: false, status: { key: "stopped" }, pr: "https://github.com/me/app/pull/7" }));
          console.log(JSON.stringify({ waiting, chip, working, idle, stopped, stoppedPr, popped, prLink: AV.head.kids[4].attrs.href }));
        """)
        self.assertEqual(got["waiting"], [
            [["name", "coder"], ["br-chip", "me/app · agent/x"], ["st-btn", "Waiting for youNeeds you2"], ["grow", ""],
             ["btn small primary pr-btn", "Open PR"], ["sb-chip", "3"], ["icon-btn", "···"]],
            [["meta-btn ctx-meter ", "62%"], ["meta-sep", ""], ["dstat", "+12-1"], ["meta-sep", ""], ["pr-chip", "PR #7· checks passed"]]])
        self.assertEqual(got["chip"], "Isolated, 3 blocked hosts")
        # working: no pull request, so no main button; its task has no diff yet, so the second line is empty
        self.assertEqual(got["working"], [[["name", "coder"], ["br-chip", "me/app · agent/x"], ["st-btn", "RunningRunning"], ["grow", ""],
                                           ["sb-chip", "3"], ["icon-btn", "···"]], []])
        self.assertEqual(got["idle"], [[["name", "coder"], ["br-chip", "me/app · agent/x"], ["st-btn", "IdleIdle"], ["grow", ""],
                                        ["sb-chip", ""], ["icon-btn", "···"]], [["dstat", "+12-1"]]])
        self.assertEqual(got["stopped"][0][4], ["btn small primary", "Start"])
        self.assertTrue(got["popped"][0].startswith("Start coder"))  # today's Start popover
        self.assertEqual(got["stoppedPr"][0][4], ["btn small primary pr-btn", "Open PR"])  # the PR wins; Start VM is in ···
        self.assertEqual(got["prLink"], "https://github.com/me/app/pull/7")

    def test_diff_stats_are_summed_for_the_running_or_last_task(self):
        got = self.run_js(r"""
          CHAT.a1 = { events: [{ k: "diff", task: "t1", add: 5, del: 5 }, { k: "diff", task: "t2", add: 3, del: 1 }, { k: "tool", task: "t2" },
            { k: "diff", task: "t2", add: 4, del: 0 }] };
          const ag = (tasks) => ({ id: "a1", tasks });
          const d = diffStats(ag([{ id: "t1", state: "done" }, { id: "t2", state: "running" }]));
          console.log(JSON.stringify([d, diffLine(d).attrs.title,
            diffStats(ag([{ id: "t1", state: "done" }, { id: "t2", state: "done" }, { id: "t3", state: "queued" }])),  // the queued one is the last
            diffStats(ag([{ id: "t1", state: "done" }])), diffLine(diffStats(ag([{ id: "t1", state: "done" }]))).attrs.title,
            diffStats(ag([])), diffStats({ id: "nochat", tasks: [{ id: "t1", state: "done" }] })]));
        """)
        self.assertEqual(got, [{"add": 7, "del": 1, "now": True}, "7 lines added, 1 removed, in this task", None,
                               {"add": 5, "del": 5, "now": False}, "5 lines added, 5 removed, in the last task", None, None])

    def test_the_pull_request_chip_shows_its_checks(self):
        got = self.run_js(r"""
          const chip = (ci, phone) => { const c = prChip({ pr: "https://github.com/me/app/pull/7", pr_ci: ci }, "7", phone);
            return [find(c, "st-dot").className, c.textContent, c.attrs.href]; };
          console.log(JSON.stringify([chip("passed"), chip("failed"), chip("pending"), chip("none"), chip(undefined), chip("bogus"), chip("failed", true),
            prChip({ pr: "https://evil.example/me/app/pull/7", pr_ci: "passed" }, "7", false)]));
        """)
        url = "https://github.com/me/app/pull/7"
        self.assertEqual(got, [["st-dot ok", "PR #7· checks passed", url], ["st-dot err", "PR #7· checks failed", url],
                               ["st-dot warn", "PR #7· checks running", url], ["st-dot off", "PR #7· no checks", url],
                               ["st-dot off", "PR #7", url], ["st-dot off", "PR #7", url], ["st-dot err", "PR #7", url], ""])

    def test_stop_vm_is_a_red_item_in_the_menu_and_asks_first(self):
        got = self.run_js(r"""
          const ag = (extra) => Object.assign({ id: "a1", name: "coder", state: "ready", running: true, mode: "persistent", tasks: [], status: { key: "idle" } }, extra);
          STATE = { role: "owner", agents_list: [] };
          const asked = [], calls = [];
          let ok = false;
          confirmModal = async (title, body, action) => { asked.push([title, body, action]); return ok; };
          api = async (m, u) => { calls.push([m, u]); return {}; };
          loadState = async () => {};
          const items = (a) => agentMenu(a).kids.map((k) => [k.className, k.textContent]);
          const running = items(ag());
          const stop = agentMenu(ag()).kids.find((k) => k.textContent.startsWith("Stop VM"));
          stop.fire("click"); await new Promise((r) => setTimeout(r));
          ok = true; stop.fire("click"); await new Promise((r) => setTimeout(r));
          const stopped = items(ag({ state: "stopped", running: false, status: { key: "stopped" } }));
          const stopping = agentMenu(ag({ state: "stopping" })).kids.find((k) => k.textContent.startsWith("Stop VM")).disabled;
          STATE.role = "device";
          const device = items(ag()).slice(-2);
          console.log(JSON.stringify({ running: running.slice(-3), asked, calls, stopped: [stopped[0], stopped.some(([, t]) => t.startsWith("Stop VM"))], stopping, device }));
        """)
        self.assertEqual(got["running"], [["sep", ""], ["menu-item danger", "Stop VMIts disk is kept."], ["menu-item danger", "Delete"]])
        self.assertEqual(got["asked"], [["Stop coder?", "Its disk is kept.", "Stop"], ["Stop coder?", "Its disk is kept.", "Stop"]])
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/stop"]])  # only after you say yes
        self.assertEqual(got["stopped"], [["menu-item ", "Start VM…"], False])
        self.assertTrue(got["stopping"])
        self.assertEqual(got["device"], [["sep", ""], ["menu-item danger", "Stop VMIts disk is kept."]])  # a paired device stops it too, but can't delete it

    def test_the_tab_row_has_icons_dots_and_more(self):
        got = self.run_js(r"""
          const tabBar = () => Object.assign(new Node("div"), { querySelector: () => null });
          const a = { id: "a1", name: "coder", tasks: [1, 2, 3, 4, 5].map((n) => ({ id: "t" + n, state: "done" })), requests: [{ state: "pending" }], backlog: [{ id: "b1", text: "x", state: "open" }] };
          STATE = { role: "owner", agents_list: [a] };
          EXTRA.a1 = { deliveries: [], denials: [{ host: "x.com" }] };
          INBOX.items = [{ kind: "backlog", key: "backlog:a1:s1", agent: "a1" }];
          const went = [];
          switchTab = (t) => went.push(t);
          let pop = null;
          openPop = (anchor, node) => { pop = node; };
          const row = () => { AV = { id: "a1", tabs: tabBar() }; SIGS = {}; renderTabs(a);
            return AV.tabs.kids.map((t) => [t.className, t.attrs.title, t.kids.map((k) => k.attrs?.["data-ico"] || k.className || k.tag)]); };
          UI.tab = "chat";
          const chat = row();
          AV.tabs.kids.at(-1).fire("click");
          const menu = pop.kids.map((k) => [k.className, k.textContent]);
          pop.kids[1].fire("click");
          UI.tab = "logs";
          const logs = row().at(-1);
          const label = find(AV.tabs.kids.at(-1), "label").textContent;
          const research = (AV = { id: "r1", tabs: tabBar() }, SIGS = {}, renderTabs({ id: "r1", profile: "research", tasks: [] }), AV.tabs.kids.at(-1).fire("click"), pop.kids.map((k) => k.textContent));
          console.log(JSON.stringify({ chat, menu, went, logs, label, research }));
        """)
        self.assertEqual(got["chat"], [
            ["tab on", "Chat", ["chat", "label"]], ["tab", "Tasks", ["tasks", "label", "plain-n"]], ["tab", "Files", ["files", "label"]],
            ["tab", "Sandbox", ["sandbox", "label", "att-dot err"]], ["tab", "Research", ["research", "label", "att-dot"]],
            ["tab more-tab", "More tabs", ["more", "label", "att-dot", "svg"]]])
        self.assertEqual(got["menu"], [["menu-item", "LogsThe VM's console and the runner"], ["menu-item", "Backlog1 item open"],
                                       ["menu-item", "SubagentsNone in this task"]])
        self.assertEqual(got["went"], ["backlog"])
        self.assertEqual(got["logs"], ["tab more-tab on", "Logs", ["logs", "label", "att-dot", "svg"]])  # More takes the name of the tab that's open
        self.assertEqual(got["label"], "Logs")
        self.assertEqual(got["research"], ["LogsThe VM's console and the runner", "SubagentsNone in this task"])

    def test_tabs_show_only_their_icons_on_a_narrow_screen(self):
        css = read(os.path.join(STATIC, "style.css"))
        narrow = re.search(r"@media \(max-width: 719px\) \{(.*?)\n\}", css, re.S).group(1)
        self.assertIn(".tab .label, .tab .plain-n, .more-tab svg { display: none; }", narrow)
        self.assertIn('.tabs .more-tab .ico[data-ico="more"] { display: inline-block; }', narrow)
        for theme in ("classic.css", "terminal.css"):  # every tab has an icon in both styles
            t = read(os.path.join(STATIC, "theme", theme))
            for k in ("chat", "tasks", "files", "logs", "sandbox", "research", "backlog", "more"):
                self.assertIn(f'.ico[data-ico="{k}"] {{ --i:', t, (theme, k))

    def test_the_question_picker(self):
        got = self.run_js(r"""
          const rec = { id: "q1", task: "t1", name: "plan.json", state: "open", questions: [
            { header: "Database", question: "Which one?", multi: false, options: [{ label: "SQLite", description: "One file." }, { label: "MySQL", description: "" }] },
            { header: "Features", question: "Which first?", multi: true, options: [{ label: "Shop", description: "" }, { label: "Mail", description: "" }, { label: "Bank", description: "" }] }] };
          const a = { id: "a1", name: "coder", state: "ready", running: true, tasks: [], asks: [rec] };
          STATE = { agents_list: [a] };
          const out = [];
          const node = askPicker(a, rec), st = PICKS.a1;
          out.push(node.textContent);
          pick("a1", 1);                                   // one answer: picked, and on to the next question
          out.push([st.tab, st.picked[0]]);
          pick("a1", 0); pick("a1", 2); pick("a1", 0);     // several: tick, tick, untick
          out.push([st.tab, st.picked[1]]);
          pick("a1", 3); st.other[1] = "  and a bank  "; ownDone("a1");  // Type something keeps the ticks
          out.push([st.tab, st.picked[1], answerText(rec.questions[1], st, 1)]);
          st.tab = 2; redrawPicker("a1");
          out.push(node.textContent);
          out.push(askCard(Object.assign({}, rec, { state: "answered", answers: [{ picked: ["MySQL"], other: "" }, { picked: ["Bank"], other: "and a bank" }] })).textContent);
          out.push(askCard({ id: "q2", name: "?", state: "refused", error: "the file isn't valid JSON" }).textContent);
          out.push(askCard({ id: "q3", name: "a.json", state: "refused", error: "it needs 1 to 4 questions", tell: true }).textContent);
          out.push(askCard({ id: "q4", name: "a.json", state: "refused", error: "it needs 1 to 4 questions", told: "t9" }).textContent);
          out.push([itemTitle({ kind: "questions", questions: rec.questions }), itemSummary({ kind: "questions", questions: rec.questions })]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            "coder is askingAnswer in chat insteadDatabaseFeaturesSubmitWhich one?1.SQLiteOne file.2.MySQL3.Type something↑ ↓ and Enter, or a number",
            [1, [1]], [1, [2]], [1, [2], "Bank, “and a bank”"],
            "coder is askingAnswer in chat instead✓ Database✓ FeaturesSubmitYour answersDatabaseMySQLFeaturesBank, “and a bank”Submit answers",
            "Questions~/ask/plan.jsonansweredDatabaseMySQLFeaturesBank, “and a bank”",
            "Questions~/ask/?refusedNot shown: the file isn't valid JSON.",
            "Questions~/ask/a.jsonrefusedNot shown: it needs 1 to 4 questions.Your next message tells the agent why, so it can ask again.",
            "Questions~/ask/a.jsonrefusedNot shown: it needs 1 to 4 questions.Your next message told the agent why.",
            ["2 questions for you", "Database, Features"]])

    def test_the_review_card(self):
        self.maxDiff = None
        got = self.run_js(r"""
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([u, b]); return {}; };
          toast = () => {}; loadState = async () => {}; pollAgent = async () => {};
          const rec = { id: "r1", task: "t1", name: "sprites.json", state: "open", review: { title: "Sprites, second draft", note: "Idle and **walk**.",
            images: ["idle.png", "renders/walk.png", "run.png"], files: ["sheet.json", "notes/plan.md"] } };
          const a = { id: "a1", name: "coder", state: "ready", running: false, tasks: [], asks: [rec] };
          STATE = { agents_list: [a] };
          const all = (n) => [n, ...(n.kids || []).flatMap(all)];
          const byText = (n, t) => all(n).find((k) => k.tag === "button" && k.textContent === t);
          const out = [], card = reviewCard(a, rec);
          out.push(card.textContent, card.attrs["data-review"]);
          const thumbs = all(card).filter((k) => k.tag === "button" && k.className.startsWith("chat-thumb"));
          out.push(thumbs.map((b) => [b.className, b.attrs["data-path"]]));
          out.push(all(card).filter((k) => k.className === "file-chip").map((b) => b.attrs.title));
          out.push(openAsk(a));                                      // not a question set: no picker above the message box
          out.push(reviewCard(a, rec) === card);                     // the same node across redraws
          byText(card, "Redo").fire("click");
          out.push(card.textContent);
          const ta = all(card).find((k) => k.tag === "textarea"), send = () => byText(card, "Send");
          out.push(send().disabled);                                 // a redo says what should change
          byText(card, "2").fire("click");
          const ta2 = all(card).find((k) => k.tag === "textarea");
          ta2.value = "Longer steps."; ta2.fire("input");
          out.push(send().disabled);
          await submitReview(a, rec);
          const answer = () => calls.filter((c) => c[0].endsWith("/answer")).at(-1);
          out.push(answer(), REVIEWS.a1 === undefined, calls.some((c) => c[0] === "/api/agents/a1/start"));  // a stopped agent starts first
          const again = reviewCard(a, Object.assign({}, rec, { id: "r2" }));
          byText(again, "Approve").fire("click");
          out.push(again.textContent.includes("About"));             // no image to pick for an approval
          await submitReview(a, Object.assign({}, rec, { id: "r2" }));
          out.push(answer());
          out.push(reviewCard(a, Object.assign({}, rec, { state: "answered", verdict: "redo" })).textContent);
          out.push(reviewCard(a, Object.assign({}, rec, { state: "answered", verdict: "approve" })).textContent.includes("Approve"));
          const files = reviewCard(a, { id: "r3", name: "plan.json", state: "open", review: { title: "The plan", note: "", images: [], files: ["plan.md"] } });
          out.push(files.textContent, all(files).some((k) => k.className?.startsWith("chat-thumb")));
          const it = { kind: "review", agent: "a1", review: rec.review };
          out.push([itemTitle(it), itemSummary(it), itemSummary({ kind: "review", agent: "a1", review: { note: "", images: ["a.png"], files: ["b.md", "c.md"] } })]);
          console.log(JSON.stringify(out));
        """, prelude=read(os.path.join(STATIC, "md.js")).replace('"use strict";', ""))
        self.assertEqual(got, [
            "Review~/ask/sprites.jsonwaiting for youSprites, second draftIdle and walk.idle.pngwalk.pngrun.pngjsonsheet.jsonmdnotes/plan.mdRedoApprove", "r1",
            [["chat-thumb big", "idle.png"], ["chat-thumb", "renders/walk.png"], ["chat-thumb", "run.png"]],
            ["Open sheet.json", "Open notes/plan.md"], None, True,
            "Review~/ask/sprites.jsonwaiting for youSprites, second draftIdle and walk.idle.pngwalk.pngrun.pngjsonsheet.jsonmdnotes/plan.mdAboutAll123CancelSend",
            True, False,
            ["/api/agents/a1/asks/r1/answer", {"verdict": "redo", "image": 2, "note": "Longer steps."}], True, True,
            False, ["/api/agents/a1/asks/r2/answer", {"verdict": "approve", "image": None, "note": ""}],
            "Review~/ask/sprites.jsonredo askedSprites, second draftIdle and walk.idle.pngwalk.pngrun.pngjsonsheet.jsonmdnotes/plan.md", False,
            "Review~/ask/plan.jsonwaiting for youThe planmdplan.mdRedoApprove", False,
            ["coder asks you to review: Sprites, second draft", "Idle and **walk**.", "1 image and 2 files"]])

    def test_the_picker_takes_the_keyboard_unless_you_are_writing(self):
        got = self.run_js(r"""
          const rec = { id: "q1", state: "open", name: "a.json", questions: [
            { header: "H", question: "Q?", multi: false, options: [{ label: "A", description: "" }, { label: "B", description: "" }] }] };
          const a = { id: "a1", name: "coder", state: "ready", running: true, tasks: [], asks: [rec] };
          STATE = { agents_list: [a] };
          const focused = [], open = () => { AV = { id: "a1" }; const n = askPicker(a, rec); n.focus = () => focused.push(a.id); focusAsk(a, rec); };
          open(); focusAsk(a, rec);                       // opened: the picker gets it, once
          composerState("a1").draft = "Actually, ";
          open();                                         // opened again while you're writing: it stays with you
          composerState("a1").draft = "";
          window.matchMedia = () => ({ matches: true }); open(); window.matchMedia = () => ({ matches: false });  // a phone: the sheet does it
          console.log(JSON.stringify(focused));
        """)
        self.assertEqual(got, ["a1"])

    def test_sidebar_redraws_only_when_something_shown_changed(self):
        got = self.run_js("""
          const ag = { id: "a1", name: "coder", state: "busy", running: true, tasks: [], repo: "me/app", queue: [],
            summary: "Fixing the build", status: { key: "running", queued: 0 } };
          STATE = { agents_list: [ag], projects: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          const box = $("sb-agents"), out = [];
          UI.compact = false;
          const draw = () => { renderSidebar(); out.push(box.redraws); };
          draw(); draw();                                  // the 4 s poll with nothing new
          ag.status = { key: "running", queued: 1 }; draw();
          ag.summary = "Tests pass, PR open"; draw(); draw();
          ag.tasks = [{ id: "t", instructions: "x", state: "done" }]; draw();  // not shown while it has a summary
          const row = box.kids.find((k) => find(k, "sb-agent"));
          const st = find(row, "st"), l2 = find(row, "l2");
          out.push(st.textContent, st.className, l2.textContent, l2.className);
          VIEWS.agents.mount(new Node("main")); VIEWS.agents.update(); VIEWS.agents.update();
          out.push(VIEWS.agents.p.list.redraws, find(VIEWS.agents.p.list.kids.find((k) => find(k, "sb-agent")), "st").textContent);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [1, 1, 2, 3, 3, 3, "1 queued", "st st-running", "Tests pass, PR open", "l2 ellipsis", 1,
                               "1 queued"])  # the icon says it runs

    def test_a_list_row_says_only_what_its_icon_cant(self):
        got = self.run_js("""
          document.createElementNS = (ns, t) => new Node(t);
          const d = (status, extra) => statusDetail(Object.assign({ status }, extra));
          const [icon] = rowState({ status: { key: "stopped" } });
          console.log(JSON.stringify([d({ key: "stopped" }), d({ key: "running" }), d({ key: "waiting" }), d({ key: "running", queued: 2 }),
            d({ key: "idle", stops_at: Date.now() / 1000 + 600 }), d({ key: "stopped" }, { move: { step: 2 } }),
            icon.attrs["aria-label"], icon.attrs.role]));
        """)
        self.assertEqual(got, ["", "", "", "2 queued", "Stops in 10 min", "Moving (2 of 2)", "Stopped", "img"])

    def test_a_second_click_closes_the_popover_it_opened(self):
        got = self.run_js("""
          window.matchMedia = () => ({ matches: true });  // a phone: the sheet path needs no layout
          const a = new Node("button"), b = new Node("button"), pop = () => new Node("div");
          const out = [openPop(a, pop()), openPop(a, pop()), POP === null, openPop(a, pop()), openPop(b, pop()), POP.anchor === b,
            openPop(b, pop(), { toggle: false }), POP.anchor === b];
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, False, True, True, True, True, True, True])

    def test_pulling_a_sheet_down_closes_it(self):
        got = self.run_js("""
          window.matchMedia = (q) => ({ matches: !q.includes("reduce") });  // a phone, with motion
          let now = 0;
          Date.now = () => now;
          const touch = (n, type, y, at, target) => { now = at; return n.fire(type, { touches: [{ clientX: 100, clientY: y }], cancelable: true, target: target || n }); };
          const pull = (moves, target) => {  // [y, ms] pairs, from y 100 at 0 ms
            const node = new Node("div");
            node.offsetHeight = 500;
            openPop(new Node("button"), node);
            touch(node, "touchstart", 100, 0, target && target(node));
            const prevented = moves.map(([y, at]) => touch(node, "touchmove", y, at).prevented || false);
            const moved = node.style.transform;
            node.fire("touchend", {});
            return { node, prevented, moved };
          };
          const wait = () => new Promise((r) => setTimeout(r, 250));
          const out = { decide: [sheetGesture(0, 20, true), sheetGesture(0, 20, false), sheetGesture(0, -20, true), sheetGesture(30, 20, true)],
            closes: [sheetCloses(200, 500, 0.1), sheetCloses(100, 500, 0.1), sheetCloses(100, 500, 0.9), sheetCloses(10, 500, 2)] };
          let r = pull([[104, 10], [160, 100], [300, 400]]);  // far: it closes
          out.far = [r.prevented, r.moved, r.node.style.transform];
          await wait(); out.farClosed = POP === null;
          r = pull([[110, 100], [140, 400]]);  // a short, slow pull: it goes back
          out.short = [r.moved, r.node.style.transform, POP?.node === r.node];
          closePop();
          r = pull([[110, 10], [180, 60]]);  // short but fast: a flick closes it
          await wait(); out.flick = POP === null;
          r = pull([[140, 50], [300, 100]], (node) => { const inner = new Node("div"); inner.scrollTop = 80; inner.parentNode = node; return inner; });
          out.scrolled = [r.prevented, r.moved, POP?.node === r.node];  // the list inside is scrolled down: it scrolls, the sheet stays
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got["decide"], ["drag", "scroll", "scroll", "scroll"])
        self.assertEqual(got["closes"], [True, False, True, False])
        self.assertEqual(got["far"], [[True, True, True], "translateY(200px)", "translateY(100%)"])
        self.assertTrue(got["farClosed"])
        self.assertEqual(got["short"], ["translateY(40px)", "", True])
        self.assertTrue(got["flick"])
        self.assertEqual(got["scrolled"], [[False, False], None, True])

    def test_an_empty_project_is_one_line_with_a_plus(self):
        got = self.run_js("""
          const ag = { id: "a1", name: "coder", state: "ready", running: true, tasks: [], repo: "me/app", project: "p2", status: { key: "idle" } };
          STATE = { agents_list: [ag], projects: [{ id: "p1", name: "Empty", pending: [] }, { id: "p2", name: "Busy", pending: [] }],
            tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          const rows = (list) => list.filter((k) => k.className).map((k) => k.className.split(" ")[0] + ":" + k.textContent);
          renderSidebar();
          const side = rows($("sb-agents").kids);
          const plus = find($("sb-agents").kids[1], "sb-here");
          const went = []; go = (v) => went.push(v, NEW.project);
          plus.fire("click");
          VIEWS.agents.mount(new Node("main")); VIEWS.agents.update();
          console.log(JSON.stringify([side, rows(VIEWS.agents.p.list.kids), plus.attrs["aria-label"], went]));
        """)
        self.assertEqual(got, [["sb-div:Projects2+", "sb-project:Empty+", "sb-project:Busy1 ▸"],
                               ["sb-div:Projects2+", "m-project-line:Empty+", "m-project-line:Busy1 agent▸"],
                               "New agent in Empty", ["new", "p1"]])

    def test_the_phone_list_has_the_sidebar_groups(self):
        got = self.run_js("""
          const ag = (id, name, extra) => Object.assign({ id, name, state: "stopped", tasks: [], repo: "me/app", status: { key: "stopped" } }, extra);
          STATE = { role: "owner", agents_list: [ag("a1", "pinned", { pinned: true, project: "p1" }), ag("a2", "member", { project: "p1", status: { key: "running", queued: 3 } }),
              ag("a3", "loose"), ag("a4", "old", { archived: true, project: "p1" }), ag("a5", "asker", { project: "p1", status: { key: "waiting", items: 1 } })],
            projects: [{ id: "p1", name: "Lantern", pending: [{}] }], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          const rows = (list) => list.map((k) => k.className + ":" + k.textContent);
          VIEWS.agents.mount(new Node("main")); VIEWS.agents.update();
          const out = [rows(VIEWS.agents.p.list.kids)];
          const working = VIEWS.agents.p.list.kids[5];
          out.push(find(working, "st").attrs.title, find(VIEWS.agents.p.list.kids[7], "attn").attrs["aria-label"]);
          UI.showArchived = true; VIEWS.agents.update();
          out.push(rows(VIEWS.agents.p.list.kids).slice(-2));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], ["sb-div:Pinned1", "sb-row:pinnedLanternme/app⋮", "sb-div:Needs you1", "sb-row:askerLanternme/app⋮",
                                  "sb-div:Working1", "sb-row:member3 queuedLanternme/app⋮", "sb-div:Projects1+",
                                  "m-project-line:Lantern1 suggested note13 agents▸", "sb-div:Other agents1",
                                  "sb-row:looseme/app⋮", "sb-caption sb-group:Archived (1)▸"])
        self.assertEqual(got[1], "Running and 3 queued")  # the full phrase is in the title
        self.assertEqual(got[2], "1 waiting for you")
        self.assertEqual(got[3], ["sb-caption sb-group:Archived (1)▾", "sb-row archived:oldLanternme/app⋮"])

    def test_a_phone_can_fold_a_projects_agents_and_remembers_it(self):
        got = self.run_js("""
          const ag = (id, name, extra) => Object.assign({ id, name, state: "stopped", tasks: [], repo: "me/app", status: { key: "stopped" } }, extra);
          STATE = { role: "owner", agents_list: [ag("a1", "member", { project: "p1" })], projects: [{ id: "p1", name: "Lantern", pending: [] }],
            tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          VIEWS.agents.mount(new Node("main")); VIEWS.agents.update();
          const rows = () => VIEWS.agents.p.list.kids.map((k) => k.className);
          const before = rows();
          const fold = VIEWS.agents.p.list.kids[1].kids[1];
          fold.fire("click");
          const opened = VIEWS.agents.p.list.kids[1].kids[1];
          console.log(JSON.stringify([before, rows(), [...UI.openGroups], opened.attrs["aria-expanded"]]));
        """)
        self.assertEqual(got[0], ["sb-div", "m-project-line"])  # folded until you open it
        self.assertEqual(got[1], ["sb-div", "m-project-line", "sb-row member"])
        self.assertEqual(got[2], ["p:p1"])
        self.assertEqual(got[3], "true")

    SIDEBAR_STATE = """
          const ag = (id, name, key, extra) => Object.assign({ id, name, state: "ready", running: true, tasks: [], repo: "me/app", status: { key } }, extra);
          STATE = { role: "owner", agents_list: [ag("a1", "asker", "waiting", { project: "p1" }), ag("a2", "builder", "running", { project: "p2" }),
              ag("a3", "booter", "starting", { state: "booting" }), ag("a4", "pin", "idle", { pinned: true, project: "p1" }),
              ag("a5", "pinwait", "waiting", { pinned: true, project: "p2" }), ag("a6", "idler", "idle", { project: "p1" }),
              ag("a7", "loose", "stopped"), ag("a8", "loosewait", "waiting"), ag("a9", "old", "stopped", { archived: true, project: "p1" })],
            projects: [{ id: "p1", name: "Lantern", pending: [] }, { id: "p2", name: "Web", pending: [] }],
            tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          const saved = [];
          localStorage.setItem = (k, v) => saved.push(JSON.parse(v));
          const box = $("sb-agents");
          const show = (k) => {
            const cls = k.className.split(" ");
            if (cls.includes("sb-row")) {
              const tag = find(k, "sb-ptag");
              return "row:" + find(k, "name").textContent + (tag ? "@" + tag.textContent : "") + (cls.includes("member") ? " member" : "");
            }
            return cls[0] + ":" + k.textContent;
          };
          const rows = () => box.kids.map(show);
    """

    def test_the_sidebar_shows_what_needs_you_first(self):
        got = self.run_js(self.SIDEBAR_STATE + """
          const went = [];
          go = (view, opts) => went.push([view, opts?.agentId]);
          renderSidebar();
          const out = { first: rows() };
          box.kids[4].kids[0].fire("click");                              // a row in Needs you opens its agent
          out.went = went;
          const lantern = box.kids.find((k) => k.textContent.startsWith("Lantern"));
          out.badge = find(lantern, "attn").attrs["aria-label"];
          find(lantern, "sb-fold").fire("click");
          out.opened = rows().slice(10, 14);
          out.saved = saved.at(-1).open;
          Object.assign(UI, { view: "agent", agentId: "a2" }); renderSidebar();   // viewing builder opens Web
          out.viewing = [...UI.openGroups];
          find(box.kids.find((k) => k.textContent.startsWith("Web")), "sb-fold").fire("click");
          renderSidebar();                                                  // folded again by hand: it stays folded
          out.folded = [...UI.openGroups];
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got["first"], ["sb-div:Pinned2", "row:pin@Lantern", "row:pinwait@Web",  # a pin shows on top whatever the state
                                        "sb-div:Needs you2", "row:asker@Lantern", "row:loosewait",
                                        "sb-div:Working2", "row:builder@Web", "row:booter",
                                        "sb-div:Projects2+", "sb-project:Lantern13 ▸", "sb-project:Web12 ▸",
                                        "sb-div:Other agents1", "row:loose", "sb-caption:Archived (1)▸"])
        self.assertEqual(got["went"], [["agent", "a1"]])
        self.assertEqual(got["badge"], "1 waiting for you")
        # an open project lists all its agents, also the ones shown above
        self.assertEqual(got["opened"], ["sb-project:Lantern13 ▾", "row:asker member", "row:pin member", "row:idler member"])
        self.assertEqual(got["saved"], ["p:p1"])
        self.assertEqual(got["viewing"], ["p:p1", "p:p2"])
        self.assertEqual(got["folded"], ["p:p1"])

    def test_compact_rows_are_one_line_and_the_choice_is_saved(self):
        got = self.run_js(self.SIDEBAR_STATE + """
          const classes = {};
          box.classList.toggle = (c, on) => { classes[c] = on; };
          Node.prototype.appendChild = function (k) { this.append(k); return k; };
          mountShell();
          renderSidebar();
          const one = (r) => [r.className, r.kids[0].kids.length, !!find(r, "sum"), !!find(r, "l2")];
          const out = [classes.compact, one(box.kids[1]), find(box.kids[1], "sum").textContent];
          const toggle = find($("app").kids[0], "sb-density");
          find(toggle, "switch").fire("click");
          out.push(classes.compact, one(box.kids[1]), saved.at(-1).compact, toggle.textContent);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, ["sb-row compact", 1, True, False], "me/app",
                               False, ["sb-row", 2, False, True], False, "Compact rows"])

    def test_a_search_lists_the_matches_without_groups(self):
        got = self.run_js(self.SIDEBAR_STATE + """
          UI.search = "lantern"; renderSidebar();
          const desk = rows();
          UI.mSearch = "lantern"; VIEWS.agents.mount(new Node("main")); VIEWS.agents.update();
          console.log(JSON.stringify([desk, VIEWS.agents.p.list.kids.map(show)]));
        """)
        flat = ["row:asker@Lantern", "row:pin@Lantern", "row:idler@Lantern", "sb-caption:Archived (1)▸"]
        self.assertEqual(got, [flat, flat])

    def test_the_phone_agents_page_opens_the_switcher(self):
        got = self.run_js("""
          STATE = { role: "device", agents_list: [], projects: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          VIEWS.agents.mount(new Node("main"));
          const top = VIEWS.agents.p.list.parent.kids[0], btn = top.kids.find((k) => k.attrs["aria-label"] === "Go to an agent, project or page");
          btn.fire("click");
          console.log(JSON.stringify([!!btn, !!SWITCHER, switcherItems().some((it) => it.label === "Settings")]));
        """)
        self.assertEqual(got, [True, True, False])

    def test_a_failed_poll_shows_one_calm_bar_that_clears_when_it_works(self):
        got = self.run_js("""
          Node.prototype.remove = function () { const p = this.parent; if (p) p.kids = p.kids.filter((k) => k !== this); };
          document.querySelector = (sel) => document.body.kids.find((k) => k.className.split(" ").includes(sel.slice(1))) || null;
          let up = false, toasts = 0, went = [];
          globalThis.api = async () => { if (!up) throw new TypeError("Failed to fetch"); return { role: "owner", setup: { done: true }, agents_list: [], pairing: [] }; };
          toast = () => { toasts++; }; go = (v) => { went.push(v); }; renderSidebar = () => {};
          const bars = () => document.body.kids.filter((k) => k.className === "conn-bar").length;
          await loadState(); await loadState(); await loadState();
          const down = [bars(), toasts, went.length, document.body.kids[0].textContent];
          up = true;
          await loadState();
          console.log(JSON.stringify([down, bars(), went, ROUTED]));
        """)
        self.assertEqual(got, [[1, 0, 0, "Can't reach cilly" + "Retry"], 0, ["new"], True])

    def test_the_look_bar_is_not_rebuilt_while_the_draft_is_unchanged(self):
        got = self.run_js("""
          document.querySelector = (sel) => document.body.kids.find((k) => k.className.split(" ").includes(sel.slice(1))) || null;
          LOOK.draft = {}; UI.view = "agents";
          lookBar(); const first = document.body.kids[0]; lookBar();
          console.log(JSON.stringify([document.body.kids.length, document.body.kids[0] === first]));
        """)
        self.assertEqual(got, [1, True])

    def test_a_delete_confirm_focuses_cancel_and_the_menu_has_no_letters_on_a_phone(self):
        got = self.run_js("""
          let focused = null;
          Node.prototype.focus = function () { focused = this; };
          confirmModal("Delete x?", "", "Delete", true);
          const danger = focused.textContent;
          confirmModal("Stop x?", "", "Stop");
          const plain = focused.textContent;
          STATE = { role: "owner", projects: [] };
          const a = { id: "a1", name: "x", running: false, state: "stopped", pinned: false };
          const text = () => agentListMenu(a, () => {}).kids[0].textContent;
          const other = text();
          UI.view = "agent"; UI.agentId = "a1";
          const desktop = text();
          window.matchMedia = (q) => ({ matches: q.includes("max-width") });
          console.log(JSON.stringify([danger, plain, other, desktop, text(), keyLabel("r", true)]));
        """)
        # the keys show only for the open agent, whose they are, and never on a phone
        self.assertEqual(got, ["Cancel", "Stop", "Rename", "RenameAlt+Shift+R", "Rename", "⌥⇧R"])

    def test_alt_shift_letters_act_on_the_open_agent_from_anywhere(self):
        got = self.run_js("""
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([u, b]); return {}; };
          toast = () => {}; loadState = async () => {};
          let renamed = 0; renameInHeader = () => { renamed++; };
          STATE = { role: "owner", projects: [], agents_list: [{ id: "a1", name: "x", running: false, state: "stopped", pinned: false }] };
          UI.view = "agent"; UI.agentId = "a1";
          const press = (code, extra) => { for (const f of document.ls.keydown) f(Object.assign({ key: "x", code, altKey: true, shiftKey: true, ctrlKey: false, metaKey: false, preventDefault() {} }, extra)); };
          press("KeyP"); press("KeyR"); press("KeyA");
          press("KeyP", { altKey: false }); press("KeyP", { ctrlKey: true }); press("KeyQ");
          UI.view = "settings"; press("KeyP");
          await Promise.resolve();
          console.log(JSON.stringify([calls, renamed]));
        """)
        self.assertEqual(got, [[["/api/agents/a1/organize", {"pinned": True}], ["/api/agents/a1/organize", {"archived": True}]], 1])

    def test_changing_the_research_agent_while_approving_keeps_yolo_on_a_phone_too(self):
        got = self.run_js("""
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([u, b]); return {}; };
          toast = () => {}; loadState = async () => {}; pollInbox = async () => {};
          VIEWS.review.p = {}; VIEWS.review.update = () => {};
          const researchers = [{ id: "r1", name: "r1", profile: "research" }, { id: "r2", name: "r2", profile: "research" }];
          const run = async (role) => {
            STATE = { role, agents_list: [{ id: "a1", name: "coder", research_agent: "r1", research_auto: true }, ...researchers] };
            calls.length = 0;
            const it = { kind: "research", agent: "a1", id: "q1", name: "q", text: "why", research_agent: "r2" };
            const acts = reviewResearch(it, []);
            await acts[1].fire("click");
            await new Promise((r) => setTimeout(r));
            return calls.map(([u, b]) => u.split("/").pop() + ":" + JSON.stringify(b?.auto));
          };
          console.log(JSON.stringify([await run("device"), await run("owner")]));
        """)
        self.assertEqual(got, [["link:true", "approve:undefined"]] * 2)  # a phone may keep YOLO on, like the PC

    def test_a_held_request_counts_down_on_every_blocked_card(self):
        got = self.run_js("""
          let now = 1_000_000; Date.now = () => now;
          const a = { id: "a1", name: "coder", state: "ready", asks: [] };
          STATE = { role: "owner", agents_list: [a], egress_ports: [443] };
          const it = { kind: "network", key: "net:a1:x.example:443", agent: "a1", host: "x.example", port: 443, count: 1, fixable: true,
            created: "2026-12-15T10:00:00Z", held: 85, lines: [] };
          globalThis.api = async () => ({ items: [it], count: 1 });
          UI.view = "none";
          await pollInbox();
          AV = { id: "a1", c: { asks: new Node("div") } };
          renderAsks(a);
          const texts = (n) => n.textContent;
          const find = (n, cls) => n.className?.split(" ").includes(cls) ? n : (n.kids || []).map((k) => find(k, cls)).find(Boolean);
          const tag = find(AV.c.asks, "hold-left");
          const out = [tag.textContent, texts(inboxCard(it)).includes("Waiting 85 s"), texts(blockedRow(a, it)).includes("Waiting 85 s")];
          now += 10_400;
          out.push(holdText(holdLeft(tag.dataset.hold)));
          now += 80_000;
          out.push(holdText(holdLeft(tag.dataset.hold)), find(inboxCard(it), "hold-left").textContent);
          noteHolds([{ ...it, held: 30 }]); out.push(find(blockedRow(a, it), "hold-left").textContent);
          noteHolds([{ ...it, held: undefined }]); out.push(find(blockedRow(a, it), "hold-left").textContent);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, ["Waiting 85 s", True, True, "Waiting 75 s", "", "", "Waiting 30 s", ""])

    def test_a_paired_inbox_never_lists_device_requests(self):
        got = self.run_js("""
          globalThis.api = async () => ({ items: [{ key: "d", kind: "device" }, { key: "n", kind: "network", agent: "a1" }], count: 2 });
          UI.view = "none"; STATE = { role: "device", agents_list: [] };
          await pollInbox();
          const paired = [INBOX.items.map((i) => i.kind), INBOX.count];
          STATE.role = "owner"; await pollInbox();
          console.log(JSON.stringify([paired, INBOX.items.length, INBOX.count]));
        """)
        self.assertEqual(got, [[["network"], 1], 2, 2])

    def test_the_shell_has_one_title_scale_and_an_ordered_z_index_ladder(self):
        css = read(os.path.join(STATIC, "style.css"))
        for sel in [".page-title", ".hero", ".review-title", ".setup-title", ".m-h1"]:
            self.assertNotRegex(css, r"(?m)^" + re.escape(sel) + r"\s*\{[^}]*font-size", sel)  # only the shared rule sizes a title
        z = lambda sel: int(re.search(re.escape(sel) + r" \{[^}]*?z-index: (\d+)", css).group(1))
        self.assertLess(z(".pop"), z(".look-bar"))
        self.assertLess(z(".look-bar"), z(".conn-bar"))
        self.assertLess(z(".conn-bar"), z(".modal-back"))
        self.assertLess(z(".modal-back"), z(".qs-back"))
        self.assertLess(z(".qs-back"), z(".toast"))
        self.assertNotIn("sb-none", css)

    def test_a_long_press_or_right_click_opens_the_menu_once(self):
        got = self.run_js("""
          const on = {}, timers = [];
          const node = { addEventListener: (t, fn) => { on[t] = fn; } };
          globalThis.setTimeout = (fn) => { timers.push(fn); return timers.length; };
          globalThis.clearTimeout = (i) => { if (i) timers[i - 1] = null; };
          const fire = () => timers.forEach((f, i) => { if (f) { timers[i] = null; f(); } });
          let opened = 0, clicks = 0;
          onHold(node, () => opened++);
          const ev = (extra) => Object.assign({ clientX: 0, clientY: 0, preventDefault() {}, stopPropagation() { clicks--; } }, extra);
          const click = () => { clicks++; on.click(ev()); };
          on.pointerdown(ev({ pointerType: "touch" })); fire(); click();          // long press: menu, and its tap isn't a click
          const a = [opened, clicks];
          on.pointerdown(ev({ pointerType: "touch" })); on.pointerup(ev()); fire(); click();   // a tap
          const b = [opened, clicks];
          on.pointerdown(ev({ pointerType: "touch" })); on.pointermove(ev({ clientX: 30 })); fire();  // a scroll
          const c = opened;
          on.pointerdown(ev({ pointerType: "touch" })); fire(); on.contextmenu(ev());  // Android also sends contextmenu
          const d = opened;
          on.pointerdown(ev({ pointerType: "mouse" })); on.contextmenu(ev()); fire(); // right click
          console.log(JSON.stringify([a, b, c, d, opened]));
        """)
        self.assertEqual(got, [[1, 0], [1, 1], 1, 2, 3])

    def test_the_boot_preview_drops_marks_and_codes(self):
        got = self.run_js(r"""
          const E = String.fromCharCode(0x241b), B = String.fromCharCode(0x2407), CR = String.fromCharCode(0x240d);
          console.log(JSON.stringify(bootLines(`old\n\x1b[1;32m[  OK  ]\x1b[0m Started ${E}[Kjournald\n` +
            `${E}]0;title${B}Booting${CR}\n  \nLogin ready ${E}[2J\n`)));
        """)
        self.assertEqual(got, ["[  OK  ] Started journald", "Booting", "Login ready"])

    def test_logs_show_colors_and_mark_every_other_control(self):
        got = self.run_js(r"""
          const show = (line) => { const box = logLine(line, "agent").kids[1];
            return box.kids.map((k) => typeof k === "string" ? k : [k.className, k.textContent]); };
          const text = (n) => n.kids.map((k) => typeof k === "string" ? k : k.textContent).join("");
          const row = (line, which) => { const r = logLine(line, which); return [r.className, r.kids[0].textContent, text(r.kids[1])]; };
          console.log(JSON.stringify([show("\x1b[1;31mred\x1b[0m plain"), show("\x1b]52;c;ZXZpbA==\x07 x"),
            show("\x1b]8;;https://evil.example/\x1b\\docs"), show("a\x1bb\x1bPq\x1b\\"), show("\x9b2J cr\rover"),
            show("crlf\r"), show("tab\there"),
            row("05:12:40Z selftest PASS dns", "agent"), row("===== cilly: start =====", "agent"), row("05:12:40Z", "agent"),
            row('{"ts": "2026-10-14T09:01:02Z", "action": "deny"}', "egress"), row("12:00:00Z [ OK ] Started", "console")]));
        """)
        E, B = chr(0x241B), chr(0x2407)
        self.assertEqual(got, [[["a31 ab", "red"], " plain"], [f"{E}]52;c;ZXZpbA=={B} x"],
                               [f"{E}]8;;https://evil.example/{E}\\docs"], [f"a{E}b{E}Pq{E}\\"],
                               [f"{E}[2J cr{chr(0x240D)}over"], ["crlf"], ["tab\there"],
                               ["log-line l-ok", "05:12:40", "selftest PASS dns"], ["log-line l-dim", "", "===== cilly: start ====="],
                               ["log-line ", "", "05:12:40Z"], ["log-line l-err", "09:01:02", '{"ts": "2026-10-14T09:01:02Z", "action": "deny"}'],
                               ["log-line ", "", "12:00:00Z [ OK ] Started"]])

    def test_a_blank_log_line_keeps_its_height(self):
        got = self.run_js(r"""
          const r = logLine("", "console");
          console.log(JSON.stringify([r.className, r.kids[1].className, r.kids[1].kids.length]));
        """)
        self.assertEqual(got, ["log-line ", "log-text", 0])  # empty, so the rule below gives it a line
        self.assertIn('.log-text:empty::before { content: "\\200b"; }', read(os.path.join(STATIC, "style.css")))

    def test_the_context_meter(self):
        got = self.run_js(r"""
          const a = (context, extra) => Object.assign({ id: "a1", name: "x", state: "ready", running: true, tasks: [], context }, extra);
          const pill = (x) => { const p = contextMeter(x, () => x); return p ? [p.className, p.textContent, p.attrs.title] : null; };
          const pop = (x) => contextPop(x).textContent;
          const phoneSub = (x) => { window.matchMedia = () => ({ matches: true }); AV = { id: "a1", head: new Node("div"), sub: new Node("div") }; SIGS = {};
            renderHead(x); window.matchMedia = () => ({ matches: false }); return AV.sub.kids.map((k) => k.textContent); };
          const c1 = a({ used: 124000, window: 200000 });
          console.log(JSON.stringify([
            pill(c1), pill(a({ used: 150000, window: 200000 })), pill(a({ used: 190000, window: 200000 })),
            pill(a({ used: 900000, window: 1000000 })), pill(a({ used: 250000, window: 200000 })),
            pill(a(undefined)), pill(a({ used: 5, window: 0 })),  // an older runner: no meter
            pop(c1), pop(a({ used: 190000, window: 200000 })), pop(a({ used: 124000, window: 200000 }, { state: "stopped", running: false })),
            phoneSub(c1), phoneSub(a(undefined)),  // a phone's second line has the meter too
          ]));
        """)
        self.assertEqual(got, [
            ["meta-btn ctx-meter ", "62%", "Context: 124k of 200k tokens"], ["meta-btn ctx-meter high", "75%", "Context: 150k of 200k tokens"],
            ["meta-btn ctx-meter full", "95%", "Context: 190k of 200k tokens"], ["meta-btn ctx-meter full", "90%", "Context: 900k of 1M tokens"],
            ["meta-btn ctx-meter full", "100%", "Context: 250k of 200k tokens"], None, None,
            "Context62%124k of 200k tokens used. 76k free.Plenty of room.Start a new chat",
            "Context95%190k of 200k tokens used. 10k free.Nearly full. Claude compacts on its own at the limit, which can drop details. "
            "A new chat starts fresh.Start a new chat",
            "Context62%124k of 200k tokens used. 76k free.From the last task. The next message continues this conversation "
            "unless you start a new chat.Start a new chat",
            ["no repository (scratch folder)", "62%"], ["no repository (scratch folder)"]])

    def test_setup_wizard_words(self):
        got = self.run_js("""
          const day = (n) => new Date(Date.now() - n * 86400000).toISOString();
          console.log(JSON.stringify([SETUP_STEPS.map((s) => s[1]), [0, 1, 2].map(reposNext),
            [0, 1, 3, 20, 100].map((n) => updatedAgo(day(n))), updatedAgo("soon")]));
        """)
        self.assertEqual(got, [["Host check", "Secrets", "Repositories", "Network", "Policy", "First agent"],
                               ["Continue", "Continue with 1 repo", "Continue with 2 repos"],
                               ["updated today", "updated yesterday", "updated 3 days ago", "updated 2 weeks ago", "updated 3 months ago"], ""])

    def test_a_first_agent_booting(self):
        got = self.run_js("""
          STATE = { policy_version: 1 };
          const a = { name: "architect", state: "booting", cpus: 2, memory_mb: 4096, mode: "ephemeral" };
          console.log(JSON.stringify([composerHint(a), composerHint({ ...a, state: "ready" }), bootSteps(a)[0][2]]));
        """)
        self.assertEqual(got, ["Type now. It sends once architect is ready.", "Message architect…", "2 vCPU · 4096 MiB"])

    def test_the_finish_setting_up_checklist(self):
        got = self.run_js("""
          const rows = (n) => n.kids.slice(1, -1).map((r) => r.textContent);  // not the bubblewrap command after them
          const state = (setup, bwrap) => ({ tools: { qemu: 1, "qemu-img": 1, kvm: true, bwrap }, base_image: "base.qcow2",
            setup: Object.assign({ steps: [], claude: "missing", github: "missing", repos: 0 }, setup) });
          STATE = state({ steps: ["host", "policy"], claude: "saved" }, null);
          const some = setupChecklist();
          STATE = state({ steps: ["host", "secrets"] }, null);
          const again = rows(setupChecklist())[0];
          STATE = state({ steps: ["network", "policy"], claude: "saved", github: "saved", repos: 2 }, "/usr/bin/bwrap");
          const all = setupChecklist();
          STATE = state({ checklist_hidden: true }, null);
          console.log(JSON.stringify([some.kids[0].textContent, rows(some), again, all, setupChecklist()]));
        """)
        self.assertEqual(got, ["Finish setting up3 of 6 doneHide",
                               ["○GitHub token and repositoriesAdd token", "○Network allowlist reviewedReview",
                                "○Install bubblewrap (optional)Show command"], "○Claude loginPaste it again", "", ""])  # only what is left

    def test_vm_images_commands_and_source(self):
        got = self.run_js("""
          const words = ["/home/me/debian.qcow2", "/home/me/My Images/d.qcow2", "/x/it's.qcow2", "/x/$(touch y).qcow2"].map(shellWord);
          const field = (extra) => {
            STATE = Object.assign({ presets: { full: { label: "All-in-one", toolchains: [], about: "everything" } }, recipes: {}, images: [],
              build: {}, host: { cli: "python3 -m cilly" }, tools: {} }, extra);
            const box = imagesSection(), out = [];
            const walk = (n) => { if (n instanceof Node) { if (n.tag === "input" && n.attrs["aria-label"] === "Debian cloud image") out.push(n.value);
              if (n.className.includes("copy") || n.tag === "code") out.push(n.textContent); n.kids.forEach(walk); } };
            walk(box);
            return out;
          };
          console.log(JSON.stringify([words, field({ build_source: "/home/me/gone.qcow2", build_source_ok: false }),
            field({ build_source: "/home/me/My Images/d.qcow2", build_source_ok: true })]));
        """)
        words, gone, kept = got
        self.assertEqual(words, ["/home/me/debian.qcow2", "'/home/me/My Images/d.qcow2'", "'/x/it'\\''s.qcow2'", "'/x/$(touch y).qcow2'"])
        self.assertEqual(gone[0], "")  # deleted since: the field doesn't offer it
        self.assertTrue(any("build-base --download --preset full" in t for t in gone[1:]), gone)
        self.assertEqual(kept[0], "/home/me/My Images/d.qcow2")
        self.assertTrue(any("build-base --image '/home/me/My Images/d.qcow2' --preset full" in t for t in kept[1:]), kept)

    def test_the_host_check_on_this_pc(self):
        got = self.run_js("""
          const text = (nodes) => nodes.map((n) => (n && n.textContent) || "").join("|");
          const base = (tools, host, extra) => Object.assign({ tools: Object.assign({ qemu: 1, "qemu-img": 1, kvm: true, xorriso: 1, use_bwrap: "auto" }, tools),
            host: Object.assign({ distro: "Ubuntu 24.04.3 LTS", cmds: {}, install_sh: "", unsupported: "" }, host), base_image: "", build: {} }, extra);
          const out = [];
          // blocked by AppArmor while the image downloads: install.sh helps, and VMs wait for it
          STATE = base({ bwrap_problem: { why: "bwrap: setting up uid map: Permission denied", kind: "apparmor",
            fix: "Ubuntu's AppArmor blocks it. cilly's install.sh adds one.", cmd: "" } }, { install_sh: "sudo sh /x/install.sh" },
            { build: { state: "running", step: 1, steps: ["Preparing", "Installing", "Saving"], download: [180e6, 400e6] } });
          out.push(text(hostChecks()), hostProblems());
          // blocked by a kernel setting: install.sh can't help, the server doesn't offer it, the page gives the sysctl
          STATE = base({ bwrap_problem: { why: "x", kind: "clone", fix: "Turn it on.", cmd: "sudo sysctl kernel.unprivileged_userns_clone=1" } }, {});
          out.push(text(hostChecks()));
          // vm.use_bwrap off: nothing to fix
          STATE = base({ use_bwrap: "off" }, {}, { base_image: "b.qcow2" });
          out.push(text(hostChecks()), hostProblems(), hostSummary());
          STATE = base({}, { distro: "Rocky Linux 9", unsupported: "RHEL, CentOS Stream, Rocky Linux and AlmaLinux aren't supported yet." });
          out.push(text(hostChecks()));
          // a file you gave once and deleted since: the setup button downloads instead
          const sent = [];
          api = async (m, path, body) => { sent.push(body); return {}; };
          loadState = async () => {};
          STATE = base({}, {}, { build_source: "/home/me/gone.qcow2", build_source_ok: false });
          let kicked = 0;
          imagesKick = () => { kicked++; };  // VM images, on the same Settings page, follows the build
          await startImageBuild();
          STATE.build_source_ok = true;
          await startImageBuild();
          out.push(sent.map((b) => b.source), kicked);
          out.push(buildStepText({ state: "running", step: 2, steps: ["Preparing", "Installing", "Saving"] }),
            buildStepText({ step: 1, steps: ["Preparing", "Installing", "Saving"], download: [5e6, 0] }));
          console.log(JSON.stringify(out));
        """)
        blocked, problems, clone, off, off_problems, off_summary, rocky, sources, kicked, step2, nolength = got
        self.assertIn("Running on Ubuntu 24.04.3 LTS", blocked)
        self.assertNotIn("This PC:", blocked)
        self.assertIn("Building it. Step 1 of 3: Downloading Debian, 45% (180 of 400 MB). You can leave this page.", blocked)
        self.assertIn("bubblewrap (bwrap) is blockedrequired", blocked)
        self.assertIn('set vm.use_bwrap to "off" in config.json yourself', blocked)
        self.assertIn("sudo sh /x/install.sh", blocked)
        self.assertIn("a working bubblewrap", problems)
        self.assertNotIn("install.sh", clone.replace("cilly's install.sh adds one", ""))
        self.assertIn("sudo sysctl kernel.unprivileged_userns_clone=1", clone)
        self.assertIn("bubblewrap (bwrap)off in config.json", off)
        self.assertEqual((off_problems, off_summary), ([], ["s-busy", "Host ready, bwrap off"]))
        self.assertIn("aren't supported yet", rocky)
        self.assertNotIn("sudo sh", rocky)
        self.assertEqual((sources, kicked), (["", "/home/me/gone.qcow2"], 2))
        self.assertEqual((step2, nolength), ("Step 2 of 3: Installing", "Step 1 of 3: Downloading Debian (5 MB)"))

    def test_this_pc_follows_a_running_build(self):
        got = self.run_js("""
          let n = 0;
          STATE = { tools: {}, host: {}, service: {}, build: { state: "running", step: 1 }, base_image: "" };
          VIEWS.settings.p = { thisPc: { isConnected: true, render: () => { n++; } }, phone: isPhone(), main: new Node("div") };
          VIEWS.settings.update(); VIEWS.settings.update();
          const once = n;
          STATE.build = { state: "running", step: 1, download: [1e6, 4e8] };
          VIEWS.settings.update();
          STATE.build = { state: "running", step: 2 };
          VIEWS.settings.update();
          console.log(JSON.stringify([once, n]));
        """)
        self.assertEqual(got, [1, 3])

    def test_narrow_screens_see_which_step(self):
        # the stepper is hidden under 900px, so the step's own page says where you are and how to leave
        got = self.run_js("""
          STATE = { tools: { qemu: 1, "qemu-img": 1, kvm: true }, base_image: "b.qcow2", setup: { steps: [] } };
          VIEWS.setup.p = { stepper: new Node("nav"), body: new Node("div") };
          UI.setupStep = 0; renderSetup();
          console.log(JSON.stringify(VIEWS.setup.p.body.kids[0].textContent));
        """)
        self.assertEqual(got, "Step 1 of 6 · Host checkFinish later")

    def test_the_recommended_claude_md_and_its_switches(self):
        # the rules with the picked style lines, and back: a text that's your own is never taken for them
        got = self.run_js("""
          const r = { claude_md_recommended: "# Working style\\n\\n- Ask.\\n", claude_md_options: [
            { key: "no_dashes", line: "- No dashes." }, { key: "ascii", line: "- ASCII." }, { key: "no_emojis", line: "- No emojis." }] };
          const both = claudeMdOf(r, ["no_emojis", "no_dashes"]);
          console.log(JSON.stringify([claudeMdOf(r, []), both, claudeMdPicked(both, r), claudeMdPicked(r.claude_md_recommended, r),
            claudeMdPicked(both + "- Mine.\\n", r), claudeMdPicked("Use tabs.", r)]));
        """)
        self.assertEqual(got, ["# Working style\n\n- Ask.\n", "# Working style\n\n- Ask.\n\n# Style\n\n- No dashes.\n- No emojis.\n",
                               ["no_dashes", "no_emojis"], [], None, None])

    def test_recommended_rules_go_after_your_own(self):
        # never in place of your text: only the lines it doesn't have, under their headings, and twice is the same as once
        got = self.run_js("""
          const rules = "# Working style\\n\\n- Ask.\\n- Be brief.\\n\\n# Git\\n\\n- Don't push.\\n";
          const mine = "# Mine\\n- Use tabs.\\n- Be brief.";
          const once = appendRules(mine, rules);
          console.log(JSON.stringify([appendRules("", rules), appendRules("  \\n", rules), once, appendRules(once, rules),
            appendRules(mine + "\\n- Ask.\\n- Don't push.", rules)]));
        """)
        self.assertEqual(got[0], "# Working style\n\n- Ask.\n- Be brief.\n\n# Git\n\n- Don't push.\n")
        self.assertEqual(got[1], got[0])
        self.assertEqual(got[2], "# Mine\n- Use tabs.\n- Be brief.\n\n# Working style\n\n- Ask.\n\n# Git\n\n- Don't push.\n")
        self.assertEqual(got[3], got[2])
        self.assertEqual(got[4], "# Mine\n- Use tabs.\n- Be brief.\n- Ask.\n- Don't push.")  # nothing new: left exactly as it was

    def test_image_names_and_build_progress(self):
        got = self.run_js("""
          STATE = { presets: { full: { label: "All-in-one" } }, recipes: { rust: { label: "Rust" } }, images: [
            { name: "base-20261017-053552.qcow2", label: "AIO", preset: "custom", toolchains: ["rust"], built: "2026-10-17T05:35:52Z" },
            { name: "base-20261018-122803.qcow2", label: "", preset: "full", toolchains: [], built: "2026-10-18T12:28:03Z" }] };
          console.log(JSON.stringify([imageNamed("base-20261017-053552.qcow2"), imageNamed("base-20261018-122803.qcow2"), imageNamed("base-gone.qcow2"),
            buildNow({ step: 2, progress: { label: "Rust", part: 3, of: 9 } }), buildNow({ step: 2, progress: {} , steps: ["Preparing", "Installing"] }),
            buildNow({ step: 3 }), buildStepText({ step: 2, steps: ["Preparing", "Installing", "Saving"], progress: { label: "Rust", part: 3, of: 9 } })]));
        """)
        self.assertEqual(got, ["AIO · Oct 17", "All-in-one · Oct 18", "base-gone", "Installing Rust (3 of 9)", "Installing",
                               "Saving the image", "Step 2 of 3: Installing Rust (3 of 9)"])

    def test_a_file_too_big_to_attach_is_refused_before_it_is_read(self):
        got = self.run_js("""
          const toasts = [];
          toast = (m, err) => toasts.push([m, !!err]);
          STATE = { agents_list: [{ id: "a1", name: "x", tasks: [] }], attachments: { max_file_bytes: 25 * 1024 * 1024, max_files: 2 } };
          UI.agentId = "a1";
          updateComposer = () => {};
          addAttach([{ name: "big.xapk", size: 263.3 * 1024 * 1024 }, { name: "a.png", size: 10 }, { name: "b.png", size: 10 }, { name: "c.png", size: 10 }]);
          console.log(JSON.stringify([composerState("a1").attach.map((f) => f.name), toasts]));
        """)
        self.assertEqual(got[0], ["a.png", "b.png"])
        self.assertEqual(got[1][0], ["big.xapk is 276 MB. Attached files can be at most 26 MB. For bigger ones, put them in a folder "
                                     "and give it to the agent as its Host folder on the Sandbox tab.", True])
        self.assertEqual(got[1][1], ["At most 2 files per message", True])

    def test_the_quick_switcher_lists_agents_projects_and_pages(self):
        got = self.run_js("""
          const ag = (id, name, key, extra) => Object.assign({ id, name, tasks: [], status: { key } }, extra);
          STATE = { agents_list: [ag("a1", "web-fixer", "waiting", { archived: true }), ag("a2", "coder", "running", { status: { key: "running", queued: 2 } })],
            projects: [{ id: "p1", name: "Settlers", pending: [] }] };
          const rows = (items) => items.map((it) => [it.label, it.kind, it.icon || ""]);
          const owner = switcherItems();
          const out = [rows(owner.slice(0, 4)), rows(owner.slice(4)).map((r) => r[0] + "/" + r[1]).join(", ")];
          out.push(rows(switcherMatches(owner, "SET")), rows(switcherMatches(owner, "settings net")), switcherMatches(owner, "zzz").length,
            switcherMatches(owner, "").length);
          STATE.role = "device";
          out.push(switcherItems().slice(2).map((it) => it.label).join(", "));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            [["coder", "Running and 2 queued", "running"], ["web-fixer", "Waiting for you", "waiting"], ["Settlers", "Project", ""],
             ["Inbox", "Page", ""]],
            "New agent/Page, Who's who/Page, Pull requests/Page, Claude policy/Page, Settings/Page, Secrets/Settings, GitHub access/Settings, "
            "Local models/Settings, Network/Settings, VM images/Settings, VM limits/Settings, This PC/Settings, Schedules/Settings, Speech to text/Settings, "
            "Devices/Settings, Appearance/Settings, Advanced/Settings",
            [["Settlers", "Project", ""], ["Settings", "Page", ""], ["Secrets", "Settings", ""], ["GitHub access", "Settings", ""],
             ["Local models", "Settings", ""], ["Network", "Settings", ""], ["VM images", "Settings", ""], ["VM limits", "Settings", ""],
             ["This PC", "Settings", ""], ["Schedules", "Settings", ""],
             ["Speech to text", "Settings", ""], ["Devices", "Settings", ""]],  # 12 at most
            [["Network", "Settings", ""]], 0, 12,
            "Settlers, Inbox, New agent, Who's who, Pull requests, This device"])

    def test_leaving_a_local_model_asks_before_sending_the_conversation(self):
        got = self.run_js("""
          const t = (id, session, model) => ({ id, session, model, instructions: "hi", created: "2026-10-18T05:00:00Z" });
          const a = { id: "a1", tasks: [t("t1", "s-old", "sonnet"), t("t2", "s-now", "localmodel/qwen3.5:9b"), t("t3", "s-now", null)] };
          const asked = [], out = [];
          let answer = null;
          choiceModal = async (title, body) => { asked.push(body); return answer; };
          (async () => {
            out.push(await leavingLocal(a));                       // cancelled: the model stays
            answer = "continue"; out.push(await leavingLocal(a), composerState("a1").cont);
            answer = "new"; out.push(await leavingLocal(a), composerState("a1").cont);
            out.push(await leavingLocal(a));                       // a new conversation: nothing to ask
            composerState("a1").cont = true; composerState("a1").resume = "t1";
            out.push(await leavingLocal(a));                       // going back to one that ran on Claude
            console.log(JSON.stringify([out, asked.length, asked[0]]));
          })();
        """)
        self.assertEqual(got[0], [False, True, True, True, False, True, True])
        self.assertEqual(got[1], 3)
        self.assertIn("It ran on qwen3.5:9b, a model on your own server.", got[2])
        self.assertIn("including what the agent read in your files", got[2])

    def test_a_model_server_can_be_edited(self):
        """Edit shows a server's settings, filled in, and Save sends just those. The name stays, and so
        do its key and confirmed host key on the server's side. Going from SSH to direct asks first."""
        got = self.run_js("""
          const posts = [], toasts = [], asked = [];
          let saved = null;
          globalThis.api = async (m, u, b) => {
            if (m === "POST") posts.push([u, JSON.parse(JSON.stringify(b))]);
            if (u === "/api/models/servers") { saved = { rented: Object.assign({ api_key: false, secret: {} }, { url: b.url }, b.ssh ? { ssh: b.ssh } : {}) }; return { servers: saved, ssh: {} }; }
            return { servers: {} };
          };
          toast = (t) => toasts.push(t); confirmModal = async (title) => { asked.push(title); return true; };
          loadState = () => {}; renderSecretsSoon = () => {};
          STATE = { routes: { names: ["vpn"], kinds: { vpn: "wireguard" }, tor: {} } };
          const ssh = { host: "203.0.113.20", port: 22, user: "root", route: "direct", public_key: "ssh-ed25519 AAAA cilly-rented" };
          const T = modelsTab({ model_servers: { rented: { url: "http://127.0.0.1:11434", api_key: false, ssh } } });
          const tick = () => new Promise((r) => setTimeout(r, 0));
          const all = (n, f, out = []) => { if (n instanceof Node) { if (f(n)) out.push(n); n.kids.forEach((k) => all(k, f, out)); } return out; };
          const edit = () => find(T.node, "models-edit");
          const inEdit = (label) => all(edit(), (n) => n.attrs["aria-label"] === label)[0];
          const button = (root, text) => all(root, (n) => n.tag === "button" && n.textContent === text)[0];
          await tick();
          const before = !!edit();
          button(T.node, "Edit").fire("click");
          const filled = [inEdit("How to reach it").value, inEdit("SSH server").value, inEdit("SSH port").value, inEdit("SSH user").value, inEdit("Address").value];
          inEdit("SSH port").value = "2222"; inEdit("Address").value = "http://127.0.0.1:18000";
          button(edit(), "Save").fire("click");
          await tick(); await tick();
          const first = posts.filter(([u]) => u === "/api/models/servers").pop();
          const closed = !edit();
          button(T.node, "Edit").fire("click");
          inEdit("How to reach it").value = "direct";
          button(edit(), "Save").fire("click");
          await tick(); await tick();
          const second = posts.filter(([u]) => u === "/api/models/servers").pop();
          console.log(JSON.stringify([before, filled, first, closed, toasts, asked, second]));
        """)
        before, filled, first, closed, toasts, asked, second = got
        self.assertFalse(before)
        self.assertEqual(filled, ["ssh", "203.0.113.20", "22", "root", "http://127.0.0.1:11434"])
        self.assertEqual(first[1], {"name": "rented", "api_key": False, "url": "http://127.0.0.1:18000",
                                    "ssh": {"host": "203.0.113.20", "port": 2222, "user": "root", "route": "direct"}})
        self.assertTrue(closed)
        self.assertIn("another SSH server now", toasts[0])
        self.assertEqual(asked, ["Reach rented directly?"])
        self.assertEqual(second[1], {"name": "rented", "api_key": False, "url": "http://127.0.0.1:18000"})

    def test_the_quick_switcher_keys(self):
        got = self.run_js("""
          const ag = (id, name) => ({ id, name, tasks: [], status: { key: "idle" } });
          STATE = { agents_list: [ag("a1", "one"), ag("a2", "two"), ag("a3", "three")], projects: [] };
          const went = [], out = [];
          go = (view, opts) => went.push(view + " " + (opts?.agentId || opts?.settingsTab || ""));
          const field = () => SWITCHER.kids[0].kids[0], list = () => SWITCHER.kids[0].kids[1];
          openSwitcher();
          out.push(field().attrs.placeholder, list().kids.length, list().kids[0].attrs["aria-selected"], SWITCHER.kids[0].kids[2].textContent);
          field().fire("keydown", { key: "ArrowDown" }); field().fire("keydown", { key: "ArrowDown" });
          field().fire("keydown", { key: "Enter" });
          out.push(SWITCHER);
          openSwitcher(); field().fire("keydown", { key: "ArrowUp" }); field().fire("keydown", { key: "Enter" });  // wraps to the last
          openSwitcher(); field().value = "zzz"; field().fire("input"); out.push(list().textContent);
          field().fire("keydown", { key: "Enter" }); out.push(!!SWITCHER);   // nothing to open
          const esc = SWITCHER.kids[0].fire("keydown", { key: "Escape", target: field() }); out.push(SWITCHER, !!esc.stopped);
          openSwitcher(); field().value = "secr"; field().fire("input"); field().fire("keydown", { key: "Enter" });
          console.log(JSON.stringify([out, went]));
        """)
        self.assertEqual(got, [["Go to an agent, project or page…", 12, "true", "↑↓ to moveEnter to openEsc to close",
                                None, "Nothing matches.", True, None, True],
                               ["agent a3", "settings models", "settings secrets"]])  # the 12th item: the list shows 12

    def test_the_quick_switcher_keeps_focus_and_closes_on_esc(self):
        got = self.run_js("""
          STATE = { agents_list: [{ id: "a1", name: "one", tasks: [], status: { key: "idle" } }], projects: [] };
          const out = [], focused = [];
          go = () => {};
          const from = new Node("textarea"); from.focus = () => focused.push("from");
          document.activeElement = from;
          openSwitcher();
          const dialog = SWITCHER.kids[0], field = dialog.kids[0], row = dialog.kids[1].kids[0];
          field.focus = () => focused.push("field");
          const tab = dialog.fire("keydown", { key: "Tab", target: row, shiftKey: true });
          out.push(!!tab.prevented, focused.splice(0).join());
          for (const f of document.ls.focusin) f({ target: new Node("button") });     // focus wandered into the page
          for (const f of document.ls.focusin) f({ target: row });                    // inside is fine
          out.push(focused.splice(0).join());
          const down = dialog.fire("mousedown", { target: dialog.kids[2] });           // a click keeps focus on the field
          out.push(!!down.prevented, !!dialog.fire("mousedown", { target: field }).prevented);
          const esc = dialog.fire("keydown", { key: "Escape", target: row });
          out.push(SWITCHER, !!esc.stopped, focused.splice(0).join(), document.ls.focusin.length);
          openSwitcher();                                                              // Esc with focus outside, on the page
          for (const f of document.ls.keydown) f({ key: "Escape", preventDefault() {} });
          out.push(SWITCHER, document.ls.focusin.length, focused.splice(0).join());
          openSwitcher(); SWITCHER.kids[0].kids[1].kids[0].fire("click");             // picking one leaves focus to the page it opens
          out.push(SWITCHER, focused.splice(0).join());
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, "field", "field", True, False, None, True, "from", 0, None, 0, "from", None, ""])

    def test_the_switcher_key_is_cmd_k_on_a_mac_and_ctrl_k_elsewhere(self):
        got = self.run_js("""
          const keys = [{ metaKey: true }, { ctrlKey: true }, { metaKey: true, ctrlKey: true }, { metaKey: true, shiftKey: true },
            { ctrlKey: true, altKey: true }, {}];
          const on = (mac, key) => keys.map((k) => !!switcherKey(Object.assign({ key }, k), mac));
          console.log(JSON.stringify([on(true, "k"), on(false, "k"), on(true, "K"), on(false, "j")]));
        """)
        self.assertEqual(got, [[True, False, False, False, False, False], [False, True, False, False, False, False],
                               [True, False, False, False, False, False], [False] * 6])

    def test_rename_in_place(self):
        got = self.run_js("""
          const saved = [], out = [];
          const start = (name, value, ...events) => {
            const box = new Node("div"), shown = new Node("span"); box.append(shown);
            const f = editName(shown, name, (n) => saved.push(n));
            out.push(box.kids[0] === f);
            f.value = value;
            const evs = events.map(([t, key]) => f.fire(t, { key }));
            out.push(box.kids[0] === shown);
            return evs;
          };
          start("coder", "  builder ", ["keydown", "Enter"], ["blur"]);   // Enter saves, once
          const [esc] = start("coder", "other", ["keydown", "Escape"], ["blur"]);  // Esc keeps the old name
          out.push(!!esc.stopped);
          start("coder", "away", ["blur"]);                                 // clicking away saves
          start("coder", "   ", ["blur"]);                                  // empty: nothing to save
          start("coder", "coder ", ["keydown", "Enter"]);                   // unchanged
          console.log(JSON.stringify([out, saved]));
        """)
        self.assertEqual(got, [[True, True, True, True, True, True, True, True, True, True, True], ["builder", "away"]])

    def test_redraws_wait_while_you_rename(self):
        got = self.run_js("""
          const ag = { id: "a1", name: "coder", state: "ready", running: true, tasks: [], repo: "me/app", branch: "agent/x1", queue: [],
            status: { key: "idle" }, mode: "persistent" };
          STATE = { agents_list: [ag], projects: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {}, policy_version: 1 };
          const out = [], renamed = [];
          renameAgent = (a, name) => renamed.push(name);
          const box = $("sb-agents");
          renderSidebar();
          const row = box.kids.find((k) => k.className.startsWith("sb-row"));
          const f = row.rename();
          document.activeElement = f;
          ag.name = "from-elsewhere"; renderSidebar(); out.push(box.redraws, box.contains(f));
          f.value = "builder"; f.fire("keydown", { key: "Enter" }); document.activeElement = null;
          renderSidebar(); out.push(box.redraws);

          AV = { id: "a1", head: new Node("div"), sub: new Node("div") };
          renderHead(ag); out.push(AV.head.redraws, AV.name.attrs.title);
          const hf = (renameInHeader(ag), AV.head.kids[0]);
          document.activeElement = hf;
          ag.name = "again"; renderHead(ag); out.push(AV.head.redraws, hf.className);
          hf.value = "header-name"; hf.fire("blur"); document.activeElement = null;
          renderHead(ag); out.push(AV.head.redraws);
          console.log(JSON.stringify([out, renamed]));
        """)
        self.assertEqual(got, [[1, True, 2, 1, "Click to rename. ID a1", 1, "input rename head-rename", 2], ["builder", "header-name"]])

    def test_menu_rename_finds_the_row_after_a_redraw(self):
        got = self.run_js("""
          const ag = (id, name) => ({ id, name, state: "ready", running: true, tasks: [], repo: "me/app", queue: [], status: { key: "idle" }, mode: "persistent" });
          STATE = { agents_list: [ag("a1", "coder"), ag("a2", "other")], projects: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {}, policy_version: 1 };
          openPop = (anchor, node) => { POP = { node, anchor }; };
          const box = $("sb-agents"), out = [];
          const rows = () => box.kids.filter((k) => k.className.startsWith("sb-row"));
          const menuFor = (id) => { const r = rows().find((r) => r.agentId === id); r.kids[1].fire("click"); return POP.node; };
          renderSidebar();
          let menu = menuFor("a1");
          STATE.agents_list[0].status = { key: "running" }; renderSidebar();   // a poll redraws under the open menu
          menu.kids[0].fire("click");  // Rename
          const live = rows().find((r) => r.agentId === "a1");
          out.push(box.redraws, live.kids[0].className, !!find(live, "rename"));

          menu = menuFor("a2");
          STATE.agents_list.pop(); SIGS.sbAgents = null; renderSidebar();    // gone by the time you click Rename
          menu.kids[0].fire("click");  // Rename
          out.push(rows().length);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [2, "sb-agent editing", True, 1])

    def test_tapping_the_open_agent_closes_the_drawer(self):
        got = self.run_js("""
          const ag = (id, name) => ({ id, name, state: "ready", running: true, tasks: [], repo: "me/app", queue: [], status: { key: "idle" }, mode: "persistent" });
          STATE = { agents_list: [ag("a1", "coder"), ag("a2", "other")], projects: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {}, policy_version: 1 };
          Object.assign(UI, { view: "agent", agentId: "a1", tab: "chat", drawer: true });
          const went = [], out = [];
          go = (view, opts) => went.push(opts.agentId);
          renderSidebar();
          const btn = (id) => $("sb-agents").kids.find((r) => r.agentId === id).kids[0];
          btn("a1").fire("click"); out.push(UI.drawer, $("backdrop").hidden, went.length);
          UI.drawer = true; btn("a2").fire("click");
          console.log(JSON.stringify([out, went]));
        """)
        self.assertEqual(got, [[False, True, 0], ["a2"]])

    def test_the_branch_line_copies_the_branch(self):
        got = self.run_js("""
          const ag = { id: "a1", name: "coder", state: "ready", running: true, tasks: [], repo: "me/app", branch: "agent/bd856a9f",
            status: { key: "idle" }, mode: "persistent" };
          STATE = { agents_list: [ag], projects: [], policy_version: 1 };
          const out = [], copied = [];
          toast = (msg, err) => out.push([msg, !!err]);
          AV = { id: "a1", head: new Node("div"), sub: new Node("div") };
          renderHead(ag);
          const where = AV.head.kids[1];
          out.push(where.tag, where.className, where.attrs.title, where.textContent);
          navigator.clipboard = { writeText: async (t) => { copied.push("api " + t); } };
          where.fire("click");
          await new Promise((r) => setTimeout(r));
          delete navigator.clipboard;                                     // plain HTTP: no Clipboard API
          document.execCommand = (c) => { copied.push(c + " " + document.body.kids.at(-1).value); return true; };
          where.fire("click");
          await new Promise((r) => setTimeout(r));
          document.execCommand = () => false;
          where.fire("click");
          await new Promise((r) => setTimeout(r));
          renderHead(Object.assign({}, ag, { repo: null, branch: null, id: "a1", name: "scratch" }));
          out.push(AV.head.kids[1].tag);
          console.log(JSON.stringify([out, copied]));
        """.replace("(() => {", ""))
        self.assertEqual(got, [["button", "br-chip", "me/app · agent/bd856a9f. Click to copy the branch.", "me/app · agent/bd856a9f",
                                ["Copied agent/bd856a9f", False], ["Copied agent/bd856a9f", False],
                                ["Couldn't copy. The branch is agent/bd856a9f", True], "span"],
                               ["api agent/bd856a9f", "copy agent/bd856a9f"]])

    def test_the_when_idle_choice_starts_folded_and_opens_on_a_tap(self):
        got = self.run_js("""
          STATE = { agents_list: [], projects: [], policy_version: 1 };
          const block = whenIdle({ id: "a1", name: "coder", mode: "persistent", auto_stop: false, idle_stop: 30, tasks: [] });
          const head = block.kids[0], body = block.kids[1], out = [[body.hidden, head.attrs["aria-expanded"], head.textContent]];
          head.fire("click"); out.push([body.hidden, head.attrs["aria-expanded"]]);
          head.fire("click"); out.push([body.hidden, head.attrs["aria-expanded"]]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[True, "false", "When it has nothing to do" + "Stop after 30 min" + "▸"], [False, "true"], [True, "false"]])

    def test_the_menu_says_what_it_does_when_idle(self):
        got = self.run_js("""
          const ag = (extra) => Object.assign({ id: "a1", name: "coder", state: "stopped", running: false, tasks: [], status: { key: "stopped" },
            mode: "persistent", has_disk: true, auto_stop: false, idle_stop: 0 }, extra);
          STATE = { agents_list: [], projects: [], policy_version: 1 };
          const out = [], calls = [];
          api = async (m, path, body) => { calls.push([path, body.value]); if (body.value === 120) throw new Error("no"); return {}; };
          loadState = async () => {}; toast = (msg, err) => out.push([msg, !!err]);
          let ok = false; confirmModal = async (title) => { out.push(title); return ok; };
          const click = async (b) => { b.fire("click"); await new Promise((r) => setTimeout(r)); };
          // what it shows is what applies: Stop After Each Task wins over an old timer, and research agents have no such thing
          out.push([ag({}), ag({ idle_stop: 30 }), ag({ auto_stop: true, idle_stop: 30 }), ag({ profile: "research", auto_stop: true, idle_stop: 15 })]
            .map(whenIdleOf));
          const block = whenIdle(ag({ mode: "ephemeral" })), body = block.kids[1], btn = body.kids[0].kids, help = body.kids[1];
          out.push(btn.map((b) => b.textContent).join(", "), help.textContent);
          await click(btn[1]); out.push(help.textContent);                // Stop right away
          await click(btn[1]);                                             // already on: nothing to send
          await click(btn[3]); out.push(help.textContent);                 // 30 min
          await click(btn[0]);                                             // Keep running
          await click(btn[2]);                                             // 15 min from Keep running loses files: asks, you say no
          ok = true; await click(btn[2]); out.push(help.textContent);
          await click(btn[5]); out.push(help.textContent);                 // refused: back to what it was
          const research = whenIdle(ag({ profile: "research" }));
          out.push(research.kids[1].kids[0].kids.map((b) => b.textContent).join(", "), research.kids[1].kids[0].className);
          const menu = (x) => agentMenu(ag(x)).textContent;
          out.push(menu({}).includes("When it has nothing to do"), menu({ profile: "research" }).includes("When it has nothing to do"),
            menu({}).includes("Reset to cleanDeletes the disk. The next start is fresh."), menu({ mode: "memory" }).includes("Clear memoryForget stored conversations and memory"),
            menu({ mode: "memory", running: true, state: "ready" }).includes("Clear memoryStop the agent first"),
            menu({}).includes("Clear memoryOnly for ephemeral agents with memory"), menu({}).includes("Stop after idle time"));
          console.log(JSON.stringify([out, calls]));
        """)
        self.assertEqual(got, [[
            ["keep", 30, "task", 15],
            "Keep running, Stop right away, 15 min, 30 min, 1 hour, 2 hours",
            "Stays on between tasks so the next message starts right away. Uses memory while idle.",
            ["coder stops when it has nothing left to do", False],
            "Stops after the last task and queued message. Ephemeral agents lose their disk.",
            ["coder stops after 30 min with nothing to do", False],
            "Stops after 30 min with no task, no queued message and nothing in the inbox. Everything in it is deleted.",
            ["coder keeps running until you stop it", False],
            "Stop coder when idle?", "Stop coder when idle?",
            ["coder stops after 15 min with nothing to do", False],
            "Stops after 15 min with no task, no queued message and nothing in the inbox. Everything in it is deleted.",
            ["no", True],
            "Stops after 15 min with no task, no queued message and nothing in the inbox. Everything in it is deleted.",
            "Keep running, 15 min, 30 min, 1 hour, 2 hours", "seg when-idle no-task",
            True, True, True, True, True, True, False],
            [["/api/agents/a1/when-idle", "task"], ["/api/agents/a1/when-idle", 30], ["/api/agents/a1/when-idle", "keep"],
             ["/api/agents/a1/when-idle", 15], ["/api/agents/a1/when-idle", 120]]])

    def test_a_project_name_is_a_field(self):
        got = self.run_js("""
          const p = { id: "p1", name: "Settlers" }, calls = [];
          updateProject = async (pid, body, ok) => { calls.push([pid, body, ok]); return body.name === "Bad!" ? null : {}; };
          const f = projectTitle(p);
          f.value = "Other"; const esc = f.fire("keydown", { key: "Escape" });
          const after = [f.value, !!esc.stopped];
          f.value = "  Settlers 2 "; f.fire("keydown", { key: "Enter" });
          f.value = "Settlers"; f.fire("blur");                            // unchanged
          f.value = "Bad!"; f.fire("blur");
          await new Promise((r) => setTimeout(r));
          console.log(JSON.stringify([after, calls, f.value, f.className]));
        """.replace("(() => {", ""))
        self.assertEqual(got, [["Settlers", True], [["p1", {"name": "Settlers 2"}, "Renamed to Settlers 2"],
                                                     ["p1", {"name": "Bad!"}, "Renamed to Bad!"]], "Settlers", "page-title title-field"])

    COMPOSER = r"""
      document.createElementNS = (ns, t) => new Node(t);  // the mic's icon
      const at = (secs) => new Date(Date.now() - secs * 1000).toISOString();
      const a = { id: "a1", name: "coder", state: "busy", running: true, mode: "persistent", repo: "me/app", queue: [], mcp: [], tasks: [] };
      STATE = { agents_list: [a], speech: { enabled: true, host: "gpu-box:8080" }, mcp_servers: {} };
      UI.agentId = "a1";
      AV = { id: "a1" };
      const nodes = composer(a);
      const redraw = () => { SIGS = {}; updateComposer(a); };
    """

    def test_the_composer_chips_and_hint(self):
        got = self.run_js(self.COMPOSER + r"""
          const out = [nodes.map((n) => n.className)];
          a.tasks = [{ id: "t0", state: "done", instructions: "x" }];  // past the first-run row
          const chips = () => AV.c.chips.kids.filter((k) => k.tag).map((k) => [k.textContent, k.className]);
          const hint = () => [AV.c.caption.textContent, AV.c.caption.hidden, AV.c.ta.placeholder];
          redraw(); out.push(chips(), hint());
          const c = composerState("a1");
          c.cont = false; redraw(); out.push(chips()[0]);
          c.cont = true; a.tasks = [{ id: "t1", state: "done", instructions: "x", session: "s1" }]; c.resume = "t1"; redraw(); out.push(chips()[0]);
          c.resume = null; a.model = "opus"; a.effort = "xhigh"; redraw(); out.push(chips()[1]);
          a.model = "claude-opus-5-5"; a.effort = null; redraw(); out.push(chips()[1]);
          // a local model: the last part of its name, all of it on hover
          a.model = "hf.co/huihui-ai/Qwen-27B-GGUF:Q8_0"; a.model_server = "vast"; a.effort = "medium"; redraw();
          out.push([...chips()[1], AV.c.chips.kids.filter((k) => k.tag)[1].attrs.title]);
          a.model = null; a.model_server = null; a.effort = null;
          c.attach = [{ name: "a.txt", size: 3 }]; redraw(); out.push(hint());
          VOICE.on = true; VOICE.area = AV.c.ta; AV.c.mic.onVoice(); out.push(hint());  // recording starts: no poll needed
          VOICE.on = false; AV.c.mic.onVoice(); c.attach = []; redraw(); out.push(hint());
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            ["jump", "asks", "running-strip", "probe", "queued-cards", "fr-row", "composer", "caption"],  # ask, subagents, how it goes, queued, a fresh agent's row, then the box
            [["Continue conversation ▾", "chip"], ["Default model · Default effort ▾", "chip model-chip"], ["New branch", "chip"]],  # nothing teal by default
            ["", True, "Message coder…"],
            ["New conversation ▾", "chip on"], ["Earlier conversation ▾", "chip on"],
            ["Opus · Extra ▾", "chip model-chip on"], ["claude-opus-5-5 · Default effort ▾", "chip model-chip on"],
            ["Qwen-27B-GGUF:Q8_0 · Medium ▾", "chip model-chip on",
             "Model and effort for the next message: hf.co/huihui-ai/Qwen-27B-GGUF:Q8_0 · vast · Medium"],
            ["Files are copied in read-only at /attachments.", False, "Message coder…"],
            ["Audio goes to whisper on gpu-box:8080, nowhere else.", False, "Listening…"],
            ["", True, "Message coder…"]])

    def test_a_fresh_chat_suggests_a_start_for_each_kind_of_agent(self):
        got = self.run_js("""
          const kinds = [{ id: "a1", name: "web-fixer", repo: "me/plugin-lib", tasks: [] }, { id: "a2", name: "lab", repo: null, tasks: [] },
            { id: "a3", name: "scout", profile: "research", tasks: [] }];
          const walk = (n, f, out = []) => { if (n instanceof Node) { if (f(n)) out.push(n); n.kids.forEach((k) => walk(k, f, out)); } return out; };
          const sugs = (node) => walk(node, (n) => n.className === "chip sug");
          const out = kinds.map((a) => { const n = firstRun(a); return [find(n, "fr-title").textContent, sugs(n).map((b) => b.textContent)]; });
          const prefill = suggestionsFor(kinds[0]).map(([, text]) => text);
          console.log(JSON.stringify([out, prefill]));
        """)
        self.assertEqual(got[0], [
            ["What should web-fixer work on?", ["Fix a TODO", "Add tests", "Explain this repo"]],
            ["What should lab work on?", ["Set up a scratch project", "Try a tool", "Explain what you can do here"]],
            ["What should scout work on?", ["Compare two libraries", "Summarise the docs of…", "Find recent news on…"]]])
        self.assertEqual(got[1], ["Find one TODO in the code and fix it, with a test.",
                                  "Add tests for the parts that have none, starting with the riskiest.",
                                  "Explain how this repo is put together: the main parts, how they talk, and where to start reading."])

    def test_a_suggestion_fills_the_box_and_sends_nothing(self):
        got = self.run_js(self.COMPOSER + r"""
          Node.prototype.dispatchEvent = function (e) { this.fire(e.type); };
          const sent = [];
          api = async (m, path, body) => { sent.push(path); return {}; };
          a.state = "ready";
          const walk = (n, f, out = []) => { if (n instanceof Node) { if (f(n)) out.push(n); n.kids.forEach((k) => walk(k, f, out)); } return out; };
          const [fix] = walk(firstRun(a), (n) => n.className === "chip sug");
          fix.fire("click");
          await new Promise((r) => setTimeout(r));
          console.log(JSON.stringify([AV.c.ta.value, composerState("a1").draft, AV.c.send.kids[0].disabled, sent]));
        """)
        self.assertEqual(got, ["Find one TODO in the code and fix it, with a test.", "Find one TODO in the code and fix it, with a test.", False, []])

    def test_a_fresh_agent_gets_one_control_row_until_its_first_task(self):
        got = self.run_js(self.COMPOSER + r"""
          a.state = "ready"; a.project = "p1";
          STATE.projects = [{ id: "p1", name: "Lantern" }];
          const chips = (n) => n.kids.filter((k) => k.tag).map((k) => k.textContent);
          redraw(); const desk = [chips(AV.c.chips), AV.c.firstRow.hidden];
          window.matchMedia = (q) => ({ matches: q.includes("max-width") });  // a phone: the row sits above the box
          redraw(); const phone = [chips(AV.c.firstRow), AV.c.firstRow.hidden, chips(AV.c.chips)];
          a.tasks = [{ id: "t1", state: "queued", instructions: "x" }];
          redraw(); const after = [AV.c.firstRow.hidden, chips(AV.c.firstRow), chips(AV.c.chips)];
          window.matchMedia = () => ({ matches: false }); a.tasks = []; a.project = null; a.profile = "research"; a.repo = null;
          redraw(); const research = chips(AV.c.chips);
          console.log(JSON.stringify([desk, phone, after, research]));
        """)
        desk, phone, after, research = got
        self.assertEqual(desk, [["Lantern ▾", "New branch", "Default model · Default effort ▾", "Isolated"], True])
        self.assertEqual(phone, [["Lantern ▾", "New branch", "Default model · Default effort ▾", "Isolated"], False, []])
        self.assertEqual(after, [True, [], ["Continue ▾"]])
        self.assertEqual(research, ["No project ▾", "Default model · Default effort ▾", "Open web"])

    def test_talking_never_turns_the_send_button_into_stop(self):
        """While a task runs, an empty message box offers Stop this task where Send is. While you record,
        and while your words are turned into text, the box is empty but your message is coming: the
        button there must queue it, not stop the task (and its subagents) at a tap."""
        got = self.run_js(self.COMPOSER + r"""
          const btn = () => [AV.c.send.kids[0].attrs["aria-label"] || AV.c.send.kids[0].textContent, AV.c.send.kids[0].disabled];
          const c = composerState("a1"), out = [];
          redraw(); out.push(btn());                                  // nothing typed: stop offered
          VOICE.on = true; VOICE.area = AV.c.ta; AV.c.mic.onVoice(); out.push(btn());   // recording
          VOICE.on = false; AV.c.mic.onVoice(); out.push(btn());      // stopped, still transcribing
          c.draft = "fix the login timeout"; redraw(); out.push(btn());   // its text is in
          VOICE.area = null; c.draft = ""; AV.c.mic.onVoice(); out.push(btn());   // done, and you cleared it: stop again
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [["Stop this task", False], ["Queue ↑", True], ["Queue ↑", True], ["Queue ↑", False], ["Stop this task", False]])

    def test_recording_shows_no_running_text(self):
        """The red mic says it's recording. No "Recording for 2 s" line crowds the chips on a phone."""
        got = self.run_js(self.COMPOSER + r"""
          VOICE.on = true; VOICE.area = AV.c.ta; AV.c.mic.onVoice();
          const walk = (n, f) => n instanceof Node && (f(n) || n.kids.some((k) => walk(k, f)));
          const box = AV.c.box;
          console.log(JSON.stringify([walk(box, (n) => n.className.split(" ").includes("rec")), /Recording|Transcribing/.test(box.textContent), "rec" in AV.c]));
        """)
        self.assertEqual(got, [False, False, False])

    def test_a_file_alone_can_be_sent(self):
        got = self.run_js(self.COMPOSER + r"""
          const btn = () => AV.c.send.kids[0];
          const c = composerState("a1");
          a.state = "busy"; c.attach = [{ name: "shot.png", size: 3 }]; redraw(); const busy = [btn().textContent, btn().disabled];
          a.state = "idle"; c.draft = ""; c.attach = []; redraw(); const empty = btn().disabled;
          c.attach = [{ name: "shot.png", size: 3 }]; redraw(); const file = btn().disabled;
          const sent = [];
          api = async (m, path, body) => { sent.push([path, body]); return path.endsWith("/uploads") ? { id: "u1" } : { task: "t1" }; };
          fileToBase64 = async () => "eA==";
          loadState = async () => {}; pollAgent = () => {}; toast = () => {};
          await sendMessage();
          console.log(JSON.stringify([busy, empty, file, sent.map(([p, b]) => [p.split("/").pop(), b.instructions ?? null, b.attachments ?? null])]));
        """)
        busy, empty, file, sent = got
        self.assertEqual(busy, ["Queue ↑", False])  # while a task runs, a file alone queues instead of offering Stop
        self.assertEqual((empty, file), (True, False))  # nothing to send, then a screenshot alone
        self.assertEqual(sent, [["uploads", None, None], ["message", "", ["u1"]]])  # the panel words it for the agent

    def test_files_dropped_anywhere_and_in_the_first_message(self):
        got = self.run_js(r"""
          STATE = { attachments: { max_file_bytes: 100, max_files: 2 }, agents_list: [] };
          const cls = () => { const set = new Set(); return { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c), toggle() {} }; };
          const fire = (type, files, types = ["Files"]) => { let stopped = false;
            const e = { dataTransfer: { types, files, dropEffect: "" }, preventDefault() { stopped = true; } };
            for (const f of document.ls[type] || []) f(e); return stopped; };
          const out = [];
          // New agent: dragging files over any part of the window outlines its message box, and a drop adds them
          UI.view = "new";
          VIEWS.new.p = { box: el("div"), attachRow: el("div") };
          VIEWS.new.p.box.classList = cls();
          const f1 = { name: "shot.png", size: 10 }, big = { name: "huge.bin", size: 1000 };
          fire("dragenter", []); out.push(VIEWS.new.p.box.classList.contains("drop"));
          out.push(fire("dragover", []));  // taken, or the browser would open the file
          out.push(fire("drop", [f1, big]), VIEWS.new.p.box.classList.contains("drop"), NEW.attach.map((f) => f.name));
          out.push(fire("dragover", [], ["text/plain"]));  // dragged text isn't a file: left alone
          // the agent is made without its first message, which then goes like any message, files and all
          const calls = [];
          api = async (m, path, body) => { calls.push([path, body]); return { id: "abcd1234" }; };
          loadState = async () => {}; go = () => {}; let sent = null;
          sendMessage = async () => { sent = Object.assign({}, composerState("abcd1234")); };
          VIEWS.new.p.inject = { get: async () => null, clear() {} }; VIEWS.new.p.cpus = { value: 2 }; VIEWS.new.p.mem = { value: 2048 };
          VIEWS.new.p.keepBox = { hidden: true }; VIEWS.new.update = () => {};
          NEW.text = "Fix what's in the screenshot"; NEW.name = "fixer";
          await create();
          out.push(calls[0][1].instructions, sent.draft, sent.attach.map((f) => f.name), sent.cont, NEW.attach.length);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, True, True, False, ["shot.png"], False,
                               "", "Fix what's in the screenshot", ["shot.png"], False, 0])

    def test_the_model_menu_warns_of_mcp_tools_on_your_own_models(self):
        got = self.run_js(self.COMPOSER + r"""
          STATE.model_servers = [];
          const text = (n) => n.textContent || "";
          const warned = (x) => text(modelMenu(Object.assign({}, a, x)).node).includes("every MCP server sends all its tools");
          console.log(JSON.stringify([warned({ model: "qwen3:8b", model_server: "vast", mcp: ["rea"] }),
            warned({ model: "qwen3:8b", model_server: "vast", mcp: [] }), warned({ model: "opus", mcp: ["rea"] })]));
        """)
        self.assertEqual(got, [True, False, False])  # Claude's models load them only when needed

    MODEL_MENU = r"""
      const calls = [], toasts = [];
      api = async (m, path, body) => { calls.push([path, body]); return path === "/api/models" ? { servers: { vast: { models: ["hf.co/org/Qwen-27B:Q8_0"] } } } : {}; };
      loadState = async () => {}; toast = (m) => toasts.push(m);
      const tick = () => new Promise((r) => setTimeout(r, 0));
      const walk = (n, f, out = []) => { if (n instanceof Node) { if (f(n)) out.push(n); n.kids.forEach((k) => walk(k, f, out)); } return out; };
      const has = (n, cls) => n.className.split(" ").includes(cls);
      const part = (n, cls) => walk(n, (k) => has(k, cls))[0];
      const rows = (box) => walk(box, (k) => has(k, "mp-row")).map((r) => [part(r, "mp-name").textContent, has(r, "on"),
        (part(r, "mp-key") || part(r, "mp-check")).textContent, (part(r, "mp-tag") || part(r, "mp-warn"))?.textContent || ""]);
    """

    def test_the_model_menu_lists_the_models_with_number_keys(self):
        got = self.run_js(self.COMPOSER + self.MODEL_MENU + r"""
          STATE.model_servers = ["vast"];
          a.model = "sonnet"; a.effort = "high";
          const m = modelMenu(a), main = part(m.node, "mp-main");
          await tick();
          const out = [rows(main), walk(main, (k) => has(k, "mp-sec")).map((k) => k.textContent),
            walk(main, (k) => k.textContent === "More models…" && k.tag === "button").length];
          const key = (k, extra) => m.key(Object.assign({ key: k, target: {} }, extra));
          out.push(key("3", { target: { tagName: "INPUT", type: "text" } }), key("3", { ctrlKey: true }), key("9"), calls.length);
          out.push(key("2")); await tick();
          out.push(key("6")); await tick();
          out.push(calls.slice(1));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            [["Default model", False, "1", ""], ["Opus", False, "2", ""], ["Fable", False, "3", ""],
             ["Sonnet", True, "✓", ""], ["Haiku", False, "5", ""], ["hf.co/org/Qwen-27B:Q8_0", False, "6", ""]],
            ["Your models"], 1,
            False, False, False, 1,  # typing in a field, with a modifier, or past the last model: left alone
            True, True,
            [["/api/agents/a1/model", {"model": "opus", "server": None}], ["/api/agents/a1/model", {"model": "hf.co/org/Qwen-27B:Q8_0", "server": "vast"}]]])

    def test_the_effort_submenu_explains_and_warns(self):
        got = self.run_js(self.COMPOSER + self.MODEL_MENU + r"""
          STATE.model_servers = [];
          a.effort = "high";
          const m = modelMenu(a), main = part(m.node, "mp-main"), sub = part(m.node, "mp-sub"), row = part(m.node, "mp-effort");
          const out = [row.textContent, sub.hidden];
          row.fire("click");
          out.push(sub.hidden, main.hidden, row.attrs["aria-expanded"], part(sub, "mp-about").textContent, rows(sub));
          out.push(m.key({ key: "2", target: {} }), m.key({ key: "Escape", target: {} }), sub.hidden, m.key({ key: "Escape", target: {} }));
          row.fire("click"); out.push(m.key({ key: "ArrowLeft", target: {} }), sub.hidden);
          // on a phone the submenu takes the menu's place in the sheet, with a way back
          window.matchMedia = () => ({ matches: true });
          row.fire("click"); out.push(main.hidden, sub.hidden);
          part(sub, "mp-back").fire("click"); out.push(main.hidden, sub.hidden);
          walk(sub, (k) => has(k, "mp-row"))[5].fire("click"); await new Promise((r) => setTimeout(r, 0));
          out.push(calls, toasts);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            "EffortHigh›", True,
            False, False, "true", "Higher effort means more thorough answers, but they take longer and cost more.",
            [["Default", False, "", ""], ["Low", False, "", ""], ["Medium", False, "", "Recommended"], ["High", True, "✓", ""],
             ["Extra", False, "", ""], ["Max", False, "", "Uses many more tokens"]],
            False, True, True, False,  # Esc closes the submenu first, then is left to close the menu
            True, True,
            True, False, False, True,
            [["/api/agents/a1/model", {"effort": "max"}]], ["Max effort from the next message"]])

    def test_the_policy_gates_the_models_on_offer(self):
        got = self.run_js(self.COMPOSER + self.MODEL_MENU + r"""
          STATE.model_servers = [];
          STATE.available_models = ["opus", "haiku", "claude-sonnet-5-5"];
          const node = modelMenu(a).node;
          const select = modelSelect(null, () => {}, () => {});
          console.log(JSON.stringify([rows(node).slice(0, 4).map((r) => r[0]), walk(node, (k) => k.textContent === "More models…" && k.tag === "button").length,
            walk(select, (k) => k.tag === "option").map((o) => o.textContent)]));
        """)
        self.assertEqual(got, [["Default model", "Opus", "Haiku", "claude-sonnet-5-5"], 0,
                               ["Default", "Opus", "Haiku", "claude-sonnet-5-5"]])

    def test_the_model_menu_takes_number_keys_only_while_open(self):
        got = self.run_js(self.COMPOSER + self.MODEL_MENU + r"""
          STATE.model_servers = [];
          const anchor = el("button", {}); anchor.getBoundingClientRect = () => ({ left: 0, right: 100, top: 500, bottom: 520 });
          window.innerHeight = 860;
          const before = (document.ls.keydown || []).length;
          openModelMenu(anchor, a, { width: 260, above: true, align: "left" });
          const press = (k) => { const e = { key: k, target: {}, preventDefault() {}, stopPropagation() { e.stopped = true; } }; (document.ls.keydown || []).forEach((f) => f(e)); return !!e.stopped; };
          const out = [(document.ls.keydown || []).length - before, press("4")];
          await tick();
          closePop();
          out.push((document.ls.keydown || []).length - before, press("4"), calls);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [1, True, 0, False, [["/api/agents/a1/model", {"model": "sonnet", "server": None}]]])

    def test_long_pasted_text_goes_along_as_a_file(self):
        """Text copied out of a chat can hold whole commands and their output, far past what a message takes."""
        got = self.run_js(self.COMPOSER + r"""
          const toasts = []; toast = (m) => toasts.push(m);
          const paste = (text) => AV.c.ta.fire("paste", { clipboardData: { files: [], getData: () => text } }).prevented || false;
          const c = composerState("a1");
          const out = [paste("short"), c.attach.length, paste("x".repeat(50001)), c.attach.map((f) => [f.name, f.size, f.type])];
          console.log(JSON.stringify([...out, toasts, tooLong(61234)]));
        """)
        self.assertEqual(got, [False, 0, True, [["pasted-text.txt", 50001, "text/plain"]],
                               ["The pasted text has 50,001 characters, so it's attached as pasted-text.txt"],
                               "This message has 61,234 characters, and one can have at most 50,000. Put the long part in a file and attach it with +."])

    def test_queued_messages_wait_in_cards(self):
        got = self.run_js(self.COMPOSER + r"""
          const q = (id, instructions, extra) => Object.assign({ id, state: "queued", instructions, created: at(5) }, extra);
          a.tasks = [{ id: "t1", state: "running", instructions: "first", created: at(60), started: at(60) },
            q("t2", "second\nwith more\tlines", { attachments: ["a.png", "b.txt"] }), q("t3", "third"), q("t4", "attach", { attach: "me/app" }),
            { id: "t5", state: "cancelled", instructions: "taken back", created: at(9) }];
          a.queue = ["t3", "t2", "t4"];
          const cards = () => [AV.c.queued.hidden, AV.c.queued.kids.filter((k) => k.tag).map((k) => k.textContent)];
          const out = [];
          redraw(); out.push(cards());
          a.state = "booting"; redraw(); out.push(cards()[1][0]);
          window.matchMedia = () => ({ matches: true }); redraw(); out.push(cards()); window.matchMedia = () => ({ matches: false });
          a.tasks = a.tasks.filter((t) => t.state !== "queued"); a.queue = []; redraw(); out.push(cards());
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            [False, ["Queued. It runs after the current task.thirdEditCancelSend now",  # in queue order, text on one line
                     "Queued. It runs after the one above.second with more lines2 filesEditCancelSend now"]],  # the repository attach stays in the chat
            "Queued. Sends when the VM is ready.thirdEditCancelSend now",
            [False, ["Queued. Sends when the VM is ready.thirdEditCancelSend nowSend it before the other messages", "1 more queued"]],  # a phone has no hover: the tip is shown
            [True, []]])

    def test_a_message_goes_straight_in_once_the_turn_is_over(self):
        """When Claude's turn is over and only background work runs, a plain message goes in like a
        normal send, so the button says Send, not Queue. A message that can't go in still queues, and
        Stop asks first, since it ends the background work too."""
        got = self.run_js(self.COMPOSER + r"""
          const btn = () => [AV.c.send.kids[0].attrs["aria-label"] || AV.c.send.kids[0].textContent, AV.c.send.kids[0].attrs.title];
          const c = composerState("a1"), out = [];
          a.tasks = [{ id: "t1", state: "running", instructions: "first", created: at(60), started: at(60), live: true, background: 2 }];
          c.draft = "the code is 1234"; redraw(); out.push(btn());
          c.attach = [{ name: "a.png" }]; redraw(); out.push(btn()[0]);
          c.attach = []; c.newBranch = true; redraw(); out.push(btn()[0]);
          c.newBranch = false; a.model = "opus"; redraw(); out.push(btn()[0]);
          a.model = null; delete a.tasks[0].background; redraw(); out.push(btn()[0]);
          a.tasks[0].background = 2; a.tasks.push({ id: "t2", state: "queued", instructions: "then this", created: at(5) });
          a.queue = ["t2"]; a.deliver = ["t2"]; redraw(); out.push(AV.c.queued.kids[0].kids[0].kids[0].textContent);
          const asked = [], calls = [];
          confirmModal = async (title, body) => { asked.push([title, body]); return false; };
          api = async (m, url) => { calls.push(url); return {}; }; toast = () => {}; loadState = async () => {}; pollAgent = () => {};
          (async () => {
            await interruptTask(a); out.push(asked.pop(), calls.length);
            delete a.tasks[0].background; await interruptTask(a); out.push(asked.length, calls.length);  // nothing in the background: no question
            console.log(JSON.stringify(out));
          })();
        """)
        self.assertEqual(got, [
            ["Send", "Claude reads it now. Background work keeps running."],
            "Queue ↑", "Queue ↑", "Queue ↑", "Queue ↑",
            "Going in now. Background work keeps running.",
            ["Stop this task?", "2 background jobs are still running and would be stopped too. What they did so far is kept."], 0,
            0, 1])

    def test_send_now_says_what_happens(self):
        got = self.run_js(self.COMPOSER + r"""
          const q = (id, extra) => Object.assign({ id, state: "queued", instructions: "msg " + id, created: at(5) }, extra);
          a.tasks = [{ id: "t1", state: "running", instructions: "first", created: at(60), started: at(60), live: true },
            q("t2"), q("t3", { attachments: ["a.png"] })];
          a.queue = ["t2", "t3"]; a.deliver = ["t2"];
          const all = (n) => [n, ...(n.kids || []).flatMap(all)];
          const tips = () => all(AV.c.queued).filter((n) => n.tag === "button" && n.textContent === "Send now").map((n) => n.attrs.title || n.title);
          const out = [];
          redraw(); out.push(tips());
          const asked = [], toasts = [];
          confirmModal = async (title, body) => { asked.push(body); return false; };
          const bodies = [];
          api = async (m, url, body) => { bodies.push(body); return { result: "delivered" }; };
          toast = (m) => toasts.push(m); loadState = async () => {}; pollAgent = () => {};
          (async () => {
            await sendNow(a, a.tasks[1]);  // goes in: nothing to confirm, nothing stops
            await sendNow(a, a.tasks[2]);  // with a file: it would stop the task, so it asks
            a.state = "ready"; a.deliver = []; redraw(); out.push(tips());
            out.push(asked, toasts, bodies);
            // in the chat, the delivered message sits inside the running task's block
            globalThis.renderMarkdown = (text) => new Node("#text", text);  // md.js isn't loaded here
            Object.defineProperty(Node.prototype, "dataset", { get() { return this.ds || (this.ds = {}); } });
            const block = taskBlock(a, a.tasks[0], { evs: [{ seq: 1, task: "t1", k: "you", msg: "t2", text: "cut" },
              { seq: 2, task: "t1", k: "you", msg: "gone", text: "kept start" }], reqs: [], dels: [], denied: [], asks: [] });
            out.push(block.filter((n) => n.className === "msg-you").map((n) => n.textContent));
            // the Tasks tab says where it went, and when Claude Code didn't answer it
            a.tasks[1] = Object.assign({}, a.tasks[1], { state: "delivered", into: "t1", lost: "refused" });
            a.tasks[2] = Object.assign({}, a.tasks[2], { state: "delivered", into: "t1" });
            AV.pane = new Node("div"); SIGS = {}; renderTasks(a);
            out.push(all(AV.pane).filter((n) => /^tc( |$)/.test(n.className || "") && find(n, "task-chip").textContent === "Delivered")
              .map((n) => [find(n, "task-tag").textContent, find(n, "task-tag").attrs.title, find(n, "tc-why")?.textContent || ""]));
            console.log(JSON.stringify(out));
          })();
        """)
        self.assertEqual(got, [
            ["Claude reads it now. Background work keeps running.", "This stops the current task, then sends this message."],
            ["Send it before the other messages", "Send it before the other messages"],
            ["This stops the current task, and its background work too. What it did so far is kept. "
             "Your message runs next, in the same conversation. Or cancel, and it waits for the task to end."],
            ["Sent. Claude reads it now. Background work keeps running."],
            [{"deliver_only": True}],  # not asked, so the server must not stop the task
            ["first", "msg t2", "kept start"],
            [["Sent into a task", "Sent into task t1 while it ran", ""],
             ["Sent into a task", "Sent into task t1 while it ran", "Sent into task t1 while it ran. Claude Code refused it."]]])

    PROBE = r"""
      a.tasks = [{ id: "t1", state: "running", instructions: "go", created: at(1925), started: at(1920), tokens: { in: 150000, out: 30000 }, checkins: 2 }];
      a.summary = "Fixing the login timeout, tests next";
      CHAT.a1 = { last: 7, events: [
        { seq: 1, task: "t1", k: "text", text: "I'll start with the tests.", ts: at(1900) },
        { seq: 2, task: "t1", k: "tool", id: "ag1", tool: "Agent", verb: "Delegated", target: "Find the callers", sub: "Explore", ts: at(125) },
        { seq: 3, task: "t1", k: "sub", id: "ag1", state: "running", desc: "Find the callers", sub: "Explore", summary: "Reading auth.py", ts: at(60) },
        { seq: 4, task: "t1", k: "tool", id: "c1", tool: "Grep", verb: "Searched", target: "login", parent: "ag1", ts: at(30) },
        { seq: 5, task: "t1", k: "text", text: "The timeout is set\n\nin two places. " + "x".repeat(400), ts: at(50) },
        { seq: 6, task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(40) },
        { seq: 7, task: "t1", k: "text", text: "a subagent's words", parent: "ag1", ts: at(5) }] };
      const walk = (n, f, out = []) => { if (n instanceof Node) { if (f(n)) out.push(n); n.kids.forEach((k) => walk(k, f, out)); } return out; };
      const button = (root, label) => walk(root, (n) => n.tag === "button" && n.textContent === label)[0];
      const chips = () => AV.c.chips.kids.filter((k) => k.tag).map((k) => k.textContent);
      const card = () => AV.c.probe.hidden ? null : AV.c.probe.kids[0].kids.filter((k) => k.tag).map((k) => k.textContent);
    """

    def test_hows_it_going_shows_only_while_a_task_runs(self):
        got = self.run_js(self.COMPOSER + self.PROBE + r"""
          const out = [];
          redraw(); out.push(chips().includes("How's it going?"));
          a.state = "ready"; a.tasks[0].state = "done"; redraw(); out.push(chips().includes("How's it going?"));
          const menu = (busy) => { a.state = busy ? "busy" : "ready"; a.tasks[0].state = busy ? "running" : "done"; window.matchMedia = (q) => ({ matches: q === PHONE_QUERY });
            const items = walk(agentMenu(a), (n) => n.className.startsWith("menu-item")).map((n) => n.textContent);
            window.matchMedia = () => ({ matches: false }); return items.some((t) => t.startsWith("How's it going?")); };
          out.push(menu(true), menu(false));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, False, True, False])

    def test_hows_it_going_tells_what_the_panel_knows(self):
        got = self.run_js(self.COMPOSER + self.PROBE + r"""
          const calls = []; api = async (m, path) => { calls.push(path); return {}; };
          const out = [];
          redraw(); out.push(card());
          button(AV.c.chips, "How's it going?").fire("click");
          out.push(card(), AV.c.chips.kids.find((k) => k.textContent === "How's it going?").className);
          delete a.summary; a.tasks[0].checkins = 1; delete a.tasks[0].tokens;
          CHAT.a1.events = CHAT.a1.events.filter((e) => e.k === "text" && !e.parent); redraw();  // a poll: it updates itself
          out.push(card(), calls);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], None)
        self.assertEqual(got[1][:4], [
            "How's it going?Refresh×",
            "Fixing the login timeout, tests next",
            "Working for 32 min 0 s · 180k tokens · 2 check-ins",
            "Find the callersReading auth.py2 min 5 s./gradlew testrunning40 s"])
        self.assertEqual(got[1][4], "Last tool: Ran ./gradlew test, 40 s ago")
        words = got[1][5]
        self.assertTrue(words.startswith("The timeout is set in two places. xxx"), words)  # Claude's own words, on one line
        self.assertTrue(words.endswith("… Show in chat"), words)
        self.assertEqual(len(words), 300 + len(" Show in chat"))
        self.assertEqual(got[1][6:], ["Ask Claude"])
        self.assertEqual(got[2], "chip on")
        self.assertEqual(got[3][1:4], ["No status line yet", "Working for 32 min 0 s · 1 check-in", "Nothing in the background"])
        self.assertEqual(got[3][4:], [got[1][5], "Ask Claude"])  # no tool call yet: no line for it
        self.assertEqual(got[4], [])  # all from what the panel has, Claude isn't asked

    def test_hows_it_going_refreshes_asks_and_closes(self):
        got = self.run_js(self.COMPOSER + self.PROBE + r"""
          Node.prototype.dispatchEvent = function (e) { this.fire(e.type); };
          const calls = []; api = async (m, path) => { calls.push(path); return {}; };
          openProbe(a);
          const out = [], n = AV.c.probe.redraws;
          updateComposer(a); out.push(AV.c.probe.redraws - n);  // a poll with nothing new: left alone
          button(AV.c.probe, "Refresh").fire("click"); out.push(AV.c.probe.redraws - n);
          composerState("a1").draft = "";
          button(AV.c.probe, "Ask Claude").fire("click");
          out.push(AV.c.ta.value, calls, card() !== null);
          button(AV.c.probe, "×").fire("click"); out.push(card(), PROBE.id);
          openProbe(a); a.state = "ready"; a.tasks[0].state = "done"; redraw(); out.push(card());  // the task ended
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [0, 1, "How's it going? Say in one short message where you are and what's left.", [], True, None, None, None])

    def test_a_queued_message_says_when_the_run_is_finishing(self):
        """Claude's turn was over, then `background` went away without a message going in: the run is
        ending, so the queued message can't go in and runs after it."""
        got = self.run_js(self.COMPOSER + r"""
          a.tasks = [{ id: "t1", state: "running", instructions: "first", created: at(60), started: at(60), live: true, background: 1 },
            { id: "t2", state: "queued", instructions: "then this", created: at(5) }, { id: "t3", state: "queued", instructions: "and this", created: at(4) }];
          a.queue = ["t2", "t3"]; a.deliver = ["t2", "t3"];
          const lines = () => AV.c.queued.kids.filter((k) => k.tag).map((k) => k.kids[0].kids.filter((x) => x.tag && x.className.startsWith("when")).map((x) => x.textContent));
          const out = [];
          updateComposer(a); out.push(lines());
          delete a.tasks[0].background; updateComposer(a); out.push(lines());  // a poll, no forced redraw
          // a message went in instead: a new turn, not the end of the run
          a.tasks[0].background = 1; updateComposer(a);
          a.tasks.push({ id: "t4", state: "delivered", into: "t1", instructions: "x", created: at(3) }); delete a.tasks[0].background;
          updateComposer(a); out.push(lines());
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            [["Going in now. Background work keeps running."], ["Queued. It runs after the one above."]],
            [["Queued. It runs after the current task.", "The current task is finishing up. Your message runs next."], ["Queued. It runs after the one above."]],
            [["Queued. It runs after the current task."], ["Queued. It runs after the one above."]]])

    def test_the_subagent_strip_opens_to_what_each_is_doing(self):
        """Older runners send no parent ids: still a flat list, one row per job."""
        got = self.run_js(self.COMPOSER + r"""
          a.tasks = [{ id: "t1", state: "running", instructions: "go", created: at(90), started: at(90) }];
          CHAT.a1 = { last: 6, events: [
            { seq: 1, task: "t1", k: "tool", id: "ag1", tool: "Agent", verb: "Delegated", target: "Find the recipe API", sub: "Explore", ts: at(62) },
            { seq: 2, task: "t1", k: "tool", id: "c1", tool: "Grep", verb: "Searched", target: "Recipe", parent: "ag1", ts: at(50) },
            { seq: 3, task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(18) },
            { seq: 4, task: "t1", k: "sub", id: "b1", state: "running", desc: "./gradlew test", ts: at(17) },
            { seq: 5, task: "t1", k: "sub", id: "x9", state: "running", desc: "Write docs", sub: "Writer", ts: at(3700) },
            { seq: 6, task: "t1", k: "sub", id: "x9", state: "running", desc: "Write docs", sub: "Writer", ts: at(1) }] };
          // a command not started in the background that Claude Code reports as a task: still a command, not a subagent
          const moved = subagentsOf([{ k: "tool", id: "s1", tool: "Bash", verb: "Ran", target: "sleep 40", ts: at(40) },
            { k: "sub", id: "s1", state: "running", desc: "sleep 40", ts: at(39) }], true).subs.s1;
          const strip = () => [AV.c.running.hidden, AV.c.running.kids.filter((k) => k.tag).map((k) => k.textContent)];
          const out = [];
          redraw(); out.push(strip());
          RUNNING_OPEN.add("a1"); renderRunning(a); out.push(strip());
          out.push(find(AV.c.running, "tree-rows").kids.map((r) => find(r, "tree-branch") ? "child" : "top"));
          a.tasks[0].state = "done"; renderRunning(a); out.push(strip());
          out.push([moved.isAgent, moved.call?.tool, agentCard(moved, {}, true).textContent.slice(0, 18)]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got.pop(), [False, "Bash", "Backgroundsleep 40"])
        self.assertEqual(got, [
            [False, ["Explore, ./gradlew test and Writer runningSubagentsStop task and background work▼"]],
            [False, ["Explore, ./gradlew test and Writer runningSubagentsStop task and background work▲",
                     "ExploreFind the recipe APISearched Recipe1:02shell./gradlew test0:18WriterWrite docs1:01:40"]],
            ["top", "top", "top"],
            [True, []]])

    TREE = r"""
      a.tasks = [{ id: "t1", state: "running", instructions: "go", created: at(300), started: at(300) }];
      CHAT.a1 = { last: 13, events: [
        { seq: 1, task: "t1", k: "tool", id: "ag1", tool: "Agent", verb: "Delegated", target: "Find the recipe parser", sub: "Explore", ts: at(72) },
        { seq: 2, task: "t1", k: "sub", id: "ag1", state: "running", desc: "Find the recipe parser", sub: "Explore", tokens: 18200, ts: at(70) },
        { seq: 3, task: "t1", k: "tool", id: "ag3", tool: "Agent", verb: "Delegated", target: "Find callers", sub: "Explore", parent: "ag1", ts: at(40) },
        { seq: 4, task: "t1", k: "sub", id: "ag3", state: "running", desc: "Find callers", sub: "Explore", tokens: 6100, ts: at(39) },
        { seq: 5, task: "t1", k: "tool", id: "g1", tool: "Grep", verb: "Searched", target: "parseIngredients", parent: "ag3", ts: at(10) },
        { seq: 6, task: "t1", k: "tool", id: "ag4", tool: "Agent", verb: "Delegated", target: "Check the Gradle setup", sub: "general", parent: "ag1", ts: at(30) },
        { seq: 7, task: "t1", k: "sub", id: "ag4", state: "completed", desc: "Check the Gradle setup", sub: "general", tokens: 4300, ms: 22000, summary: "JUnit 5", ts: at(8) },
        { seq: 8, task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(220) },
        { seq: 9, task: "t1", k: "sub", id: "b1", state: "running", desc: "./gradlew test", ts: at(219) },
        { seq: 10, task: "t1", k: "tool", id: "ag2", tool: "Agent", verb: "Delegated", target: "Write docs", sub: "Writer", bg: true, ts: at(245) },
        { seq: 11, task: "t1", k: "sub", id: "ag2", state: "running", desc: "Write docs", sub: "Writer", tokens: 21600, ts: at(3) },
        { seq: 12, task: "t1", k: "tool", id: "ag5", tool: "Agent", verb: "Delegated", target: "Find the old notes", sub: "Explore", parent: "ag2", ts: at(20) },
        { seq: 13, task: "t1", k: "sub", id: "ag5", state: "failed", desc: "Find the old notes", sub: "Explore", tokens: 2000, summary: "wiki/ not in the repo", ts: at(5) }] };
    """

    def test_the_strip_nests_subagents_under_the_one_that_started_them(self):
        got = self.run_js(self.COMPOSER + self.TREE + r"""
          const out = [];
          RUNNING_OPEN.add("a1"); redraw();
          const head = AV.c.running.kids[0];
          out.push(head.textContent);
          out.push(find(AV.c.running, "tree-rows").kids.map((r) => [find(r, "tree-branch")?.textContent || "", find(r, "sdot").className,
            find(r, "tree-desc").textContent, find(r, "tree-count")?.textContent || "", find(r, "tree-now").textContent]));
          window.matchMedia = (q) => ({ matches: q === PHONE_QUERY }); redraw();
          out.push(AV.c.running.kids[0].textContent);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [
            "Explore, ./gradlew test and Writer running (+3 nested)52k tokensSubagentsStop task and background work▲",
            [["", "sdot running", "Find the recipe parser", "+2", "Delegated Check the Gradle setup"],
             ["├", "sdot running", "Find callers", "", "Searched parseIngredients"],
             ["└", "sdot done", "Check the Gradle setup", "", "Done: JUnit 5"],
             ["", "sdot running", "./gradlew test", "", ""],
             ["", "sdot running", "Write docs", "+1", "Delegated Find the old notes"],
             ["└", "sdot failed", "Find the old notes", "", "Failed: wiki/ not in the repo"]],
            "3 running (+3 nested)Stop▲"])

    PANE = r"""
      a.tasks = [{ id: "t1", state: "running", instructions: "go", created: at(900), started: at(900) }];
      const ev = [], seq = () => ev.length + 1;
      const call = (id, target, sub, ts, extra) => ev.push({ seq: seq(), task: "t1", k: "tool", id, tool: "Agent", verb: "Delegated", target, sub, ts: at(ts), ...extra });
      const sub = (id, state, desc, sub, ts, extra) => ev.push({ seq: seq(), task: "t1", k: "sub", id, state, desc, sub, ts: at(ts), ...extra });
      call("ag1", "Avatar", "Explore", 220); sub("ag1", "running", "Avatar", "Explore", 200, { summary: "assessing deformation candidates" });
      call("n1", "Find callers", "Explore", 100, { parent: "ag1" }); sub("n1", "running", "Find callers", "Explore", 90, { last: "Grep" });
      call("n2", "Read the parser", "Explore", 50, { parent: "n1" }); sub("n2", "running", "Read the parser", "Explore", 40);
      ev.push({ seq: seq(), task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(300) });
      sub("b1", "running", "Run the tests", "", 299);
      call("ag2", "Check every page of the user guide for old screenshots", "Writer", 30);
      call("ag3", "Skeletal", "general", 20);
      for (let i = 0; i < 10; i++) { call("d" + i, "Done " + i, "Explore", 800 - i); sub("d" + i, "completed", "Done " + i, "Explore", 600 - i * 60, { summary: `Result ${i}\nmore` }); }
      call("bad", "Find the old notes", "Explore", 700); sub("bad", "failed", "Find the old notes", "Explore", 30, { summary: "wiki/ not in the repo" });
      CHAT.a1 = { last: ev.length, events: ev };
      AV.main = new Node("main"); AV.subs = new Node("aside");
      globalThis.CSS = { escape: (x) => x };
      const texts = (n) => n.kids.filter((k) => k.tag).map((k) => k.textContent);
      const rowsOf = () => find(AV.subs, "subs-list").kids.map((r) => r.className === "subs-row" || r.className === "subs-row nested"
        ? [r.className, find(r, "sub-mark").className.replace(/mk\d/, "mk"), find(r, "subs-name").kids[0].textContent, find(r, "subs-type").textContent,
           find(r, "subs-word")?.textContent || "", find(r, "subs-line").textContent, find(r, "subs-when").textContent, r.style.paddingLeft || ""]
        : r.textContent);
    """

    def test_the_subagents_pane_lists_active_and_done(self):
        got = self.run_js(self.COMPOSER + self.PANE + r"""
          const out = [];
          SUBS_OPEN.add("a1"); renderSubs(a);
          out.push(AV.subs.hidden, texts(find(AV.subs, "subs-title")), rowsOf());
          // Show more adds the next ones in place
          find(AV.subs, "subs-list").kids.filter((k) => k.className === "show-more").at(-1).fire("click");
          out.push(SHOWN["subs-d:a1"]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], False)
        self.assertEqual(got[1], ["Subagents", "×"])
        self.assertEqual(got[2], [
            "Active · 6",
            ["subs-row", "sub-mark mk running", "Avatar", "Explore", "", "assessing deformation candidates", "3:40", ""],
            ["subs-row nested", "sub-mark mk running", "Find callers", "Explore", "", "Last tool: Grep", "1:40", ""],
            ["subs-row nested", "sub-mark mk running", "Read the parser", "Explore", "", "Starting", "0:50", "44px"],
            ["subs-row", "sub-mark mk running", "./gradlew test", "shell", "", "running", "5:00", ""],
            "Show 2 more (2 not shown)",
            "Done · 11",
            ["subs-row", "sub-mark mk failed", "Find the old notes", "Explore", "Failed", "wiki/ not in the repo", "just now", ""],
            *[["subs-row", "sub-mark mk completed", f"Done {i}", "Explore", "", f"Result {i}", f"{10 - i} min ago", ""] for i in range(9, 2, -1)],
            "Show 3 more (3 not shown)"])
        self.assertEqual(got[3], 16)

    def test_the_subagents_pane_cuts_long_names_and_keeps_colors(self):
        got = self.run_js(self.COMPOSER + self.PANE + r"""
          SUBS_OPEN.add("a1"); SHOWN["subs-a:a1"] = 8; renderSubs(a);
          const long = find(AV.subs, "subs-list").kids.find((r) => r.textContent.includes("Writer"));
          const name = find(long, "subs-name").kids[0];
          const s = { desc: "Avatar", type: "Explore" };
          const colors = new Set(Array.from({ length: 40 }, (_, i) => markColor({ desc: "job " + i, type: "Explore" })));
          // a running one that ends keeps its color
          const before = markColor(subagentsOf(ev, true).subs.ag1);
          console.log(JSON.stringify([name.textContent, name.attrs.title, markColor(s) === markColor({ ...s }), markColor(s) === markColor({ desc: "Avatar", type: "Writer" }),
            colors.size, before === markColor(subagentsOf(ev, false).subs.ag1), subagentsOf(ev, false).subs.ag1.state]));
        """)
        self.assertEqual(got[0], "Check every page of the user guide for…")
        self.assertEqual(got[1], "Check every page of the user guide for old screenshots")
        self.assertLessEqual(len(got[0]), 40)
        self.assertEqual(got[2:4], [True, False])
        self.assertEqual(got[4], 8)  # all 8 colors in use
        self.assertEqual(got[5:], [True, "stopped"])

    def test_a_progress_summary_is_not_the_result(self):
        got = self.run_js(r"""
          const evs = [{ k: "sub", id: "x", state: "running", desc: "d", summary: "reading the parser" },
            { k: "sub", id: "x", state: "running", desc: "d", summary: "writing the fix" }];
          const running = subagentsOf(evs, true).subs.x;
          const done = subagentsOf([...evs, { k: "sub", id: "x", state: "completed", desc: "d" }], true).subs.x;
          const told = subagentsOf([...evs, { k: "sub", id: "x", state: "completed", desc: "d", summary: "Fixed it" }], true).subs.x;
          console.log(JSON.stringify([[running.progress, running.summary ?? null], [done.progress, done.summary ?? null], told.summary]));
        """)
        self.assertEqual(got, [["writing the fix", None], ["writing the fix", None], "Fixed it"])

    def test_the_subagents_pane_says_when_there_are_none(self):
        got = self.run_js(self.COMPOSER + r"""
          AV.main = new Node("main"); AV.subs = new Node("aside");
          a.tasks = [{ id: "t1", state: "done", instructions: "go" }];
          CHAT.a1 = { last: 1, events: [{ seq: 1, task: "t1", k: "tool", id: "r1", tool: "Read", verb: "Read", target: "x" }] };
          SUBS_OPEN.add("a1"); renderSubs(a);
          console.log(JSON.stringify([find(AV.subs, "subs-list").textContent, subsCount(a)]));
        """)
        self.assertEqual(got, ["No subagents in this task yet. Claude starts them for parallel work.", ""])

    def test_the_subagents_pane_covers_the_last_task_when_none_runs(self):
        got = self.run_js(self.COMPOSER + self.PANE + r"""
          a.tasks[0].state = "done"; a.tasks.push({ id: "t2", state: "queued", instructions: "next" });
          SUBS_OPEN.add("a1"); renderSubs(a);
          console.log(JSON.stringify([subsCount(a), find(AV.subs, "subs-list").kids.filter((k) => k.className === "subs-head").map((k) => k.textContent)]));
        """)
        self.assertEqual(got, ["0 working · 17 done", ["Done · 17"]])  # what ran is stopped now

    def test_the_subagents_pane_opens_from_the_strip_more_and_the_header(self):
        got = self.run_js(self.COMPOSER + self.PANE + r"""
          const out = [], state = () => [SUBS_OPEN.has("a1"), AV.subs.hidden];
          redraw();
          const btn = find(AV.c.running.kids[0], "subs-btn");
          const e = btn.fire("click"); out.push([btn.textContent, !!e.stopped, ...state(), RUNNING_OPEN.has("a1")]);
          find(AV.c.running.kids[0], "subs-btn").fire("click"); out.push(state());
          // More in the tabs
          let pop = null;
          openPop = (anchor, node) => { pop = node; }; closePop = () => {};
          AV.tabs = Object.assign(new Node("div"), { querySelector: () => null }); renderTabs(a);
          AV.tabs.kids.at(-1).fire("click");
          const item = pop.kids.at(-1); out.push(item.textContent); item.fire("click"); out.push(state());
          // the header's second line
          SUBS_OPEN.delete("a1"); renderSubs(a);
          AV.head = new Node("div"); AV.sub = new Node("div"); renderHead(a);
          const meta = find(AV.sub, "subs-meta"); out.push(meta.textContent); meta.fire("click"); out.push(state());
          // a row shows its top job's card in the chat
          const opened = []; renderChat = () => opened.push([...OPEN_TOOLS]);
          AV.chat = Object.assign(new Node("div"), { querySelector: (q) => ({ scrollIntoView() { opened.push(q); } }) });
          find(AV.subs, "subs-list").kids.find((r) => r.textContent.includes("Read the parser")).fire("click");
          out.push(opened);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], ["Subagents", True, True, False, False])  # the strip itself didn't toggle
        self.assertEqual(got[1], [False, True])
        self.assertEqual(got[2], "Subagents6 working · 11 done")
        self.assertEqual(got[3], [True, False])
        self.assertEqual(got[4], "6 working · 11 done")
        self.assertEqual(got[5], [True, False])
        self.assertEqual(got[6], [["a1"], '[data-key="a1"]'])  # Avatar's card, the first event

    def test_the_subagents_pane_is_a_screen_with_back_on_a_phone(self):
        got = self.run_js(self.COMPOSER + self.PANE + r"""
          window.matchMedia = (q) => ({ matches: q === PHONE_QUERY });
          UI.view = "agent";
          const out = [];
          redraw(); out.push(!!find(AV.c.running.kids[0], "subs-btn"));  // no room on the strip: it's under More
          toggleSubs("a1", true);
          const back = find(AV.subs, "subs-title").kids[0];
          out.push([back.className, back.attrs["aria-label"], AV.subs.hidden]);
          upTarget()(); out.push([SUBS_OPEN.has("a1"), AV.subs.hidden]);
          toggleSubs("a1", true); find(AV.subs, "subs-title").kids[0].fire("click"); out.push(SUBS_OPEN.has("a1"));
          // a row closes the screen and shows the card
          renderChat = () => {}; AV.chat = Object.assign(new Node("div"), { querySelector: () => null });
          toggleSubs("a1", true); find(AV.subs, "subs-list").kids[1].fire("click"); out.push(SUBS_OPEN.has("a1"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [False, ["icon-btn m-back", "Back", False], [False, True], False, False])

    def test_stop_all_asks_before_it_stops_the_task(self):
        got = self.run_js(self.COMPOSER + self.TREE + r"""
          redraw();
          const asked = [], calls = [];
          confirmModal = async (title, body) => { asked.push(title); return false; };
          api = async (m, url) => { calls.push(url); return {}; }; toast = () => {}; loadState = async () => {}; pollAgent = () => {};
          const ev = find(AV.c.running.kids[0], "stop-all").fire("click");
          await new Promise((r) => setTimeout(r, 0));
          console.log(JSON.stringify([asked, calls, !!ev.stopped, RUNNING_OPEN.has("a1")]));
        """)
        self.assertEqual(got, [["Stop this task?"], [], True, False])  # asked, nothing sent, and the strip didn't toggle

    def test_a_background_job_that_ends_after_the_turn_gets_a_result_card(self):
        got = self.run_js(self.COMPOSER + r"""
          globalThis.renderMarkdown = (text) => new Node("#text", text);  // md.js isn't loaded here
          const t = { id: "t1", state: "running", instructions: "go", created: at(300), started: at(300), background: 2 };
          a.tasks = [t];
          const evs = [
            { seq: 1, task: "t1", k: "tool", id: "ag1", tool: "Agent", verb: "Delegated", target: "Find the recipe parser", sub: "Explore", bg: true, ts: at(250) },
            { seq: 2, task: "t1", k: "tool", id: "c1", tool: "Read", verb: "Read", target: "Parser.java", parent: "ag1", ts: at(240) },
            { seq: 3, task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(240) },
            { seq: 4, task: "t1", k: "sub", id: "x7", state: "completed", desc: "Before the end", bg: true, ts: at(200) },
            { seq: 5, task: "t1", k: "done", ok: true, turns: 3, ts: at(180) },
            { seq: 6, task: "t1", k: "sub", id: "ag1", state: "completed", desc: "Find the recipe parser", sub: "Explore", tokens: 18200, ms: 72000,
              summary: "Found it in `Parser.java`.", ts: at(178) },
            { seq: 7, task: "t1", k: "sub", id: "b1", state: "failed", desc: "./gradlew test", summary: "BUILD FAILED in 3m 40s", ts: at(20) }];
          const x = { evs, reqs: [], dels: [], denied: [], asks: [] };
          const cards = (nodes) => nodes.filter((n) => /\bbg-event\b/.test(n.className));
          const out = [];
          let block = taskBlock(a, t, x);
          out.push(cards(block).map((c) => [c.className, c.kids.filter((k) => k.tag).map((k) => k.textContent)]));
          out.push(block.at(-1).className);  // still running: the cards sit above "Working for"
          t.state = "done"; t.finished = at(10); block = taskBlock(a, t, x);
          out.push(block.slice(-3).map((n) => n.className));  // done: where they ended, before the end line
          // the buttons put a message in the box for you to send
          AV.c.ta.dispatchEvent = () => {};
          const [ok, bad] = cards(block), btn = (c, i) => find(c, "bg-event-foot").kids[i];
          btn(ok, 0).fire("click"); out.push(composerState("a1").draft);
          composerState("a1").draft = ""; btn(bad, 0).fire("click"); out.push(composerState("a1").draft);
          // Show steps opens the card's steps in place
          renderChat = () => {}; btn(ok, 1).fire("click"); block = taskBlock(a, t, x);
          out.push([find(cards(block)[0], "bg-event-steps")?.textContent, find(cards(block)[0], "bg-event-foot").kids[1].textContent]);
          console.log(JSON.stringify(out));
        """)
        first = got[0]
        self.assertEqual([c[0] for c in first], ["bg-event", "bg-event failed"])
        ok, bad = first[0][1], first[1][1]
        self.assertEqual(ok[0][:len("Background job finishedExplore · Find the recipe parser · 1 min 12 s · 18k tokensAutomated")],
                         "Background job finishedExplore · Find the recipe parser · 1 min 12 s · 18k tokensAutomated")
        self.assertEqual(ok[1:], ["Found it in `Parser.java`.", "Ask Claude to continueShow steps"])
        self.assertTrue(bad[0].startswith("Background command failed./gradlew test · 3 min 40 sAutomated"), bad[0])
        self.assertEqual(bad[1:], ["BUILD FAILED in 3m 40s", "Ask Claude to fix itShow full output"])
        self.assertEqual(got[1], "working-row")
        self.assertEqual(got[2], ["bg-event", "bg-event failed", "meta-line"])
        self.assertEqual(got[3], "Continue with the result of Find the recipe parser")
        self.assertEqual(got[4], "The background command ./gradlew test failed: fix it")
        self.assertEqual(got[5], ["ReadParser.java", "Hide steps"])

    def test_a_result_card_stays_where_the_job_ended(self):
        # a job that ends between turns gets its card there; one that ends while Claude works again gets none
        got = self.run_js(self.COMPOSER + r"""
          globalThis.renderMarkdown = (text) => new Node("#text", text);
          const t = { id: "t1", state: "done", instructions: "go", created: at(300), started: at(300), finished: at(5) };
          a.tasks = [t];
          const evs = [
            { seq: 1, task: "t1", k: "tool", id: "b1", tool: "Bash", verb: "Ran", target: "./gradlew test", bg: true, ts: at(250) },
            { seq: 2, task: "t1", k: "tool", id: "b2", tool: "Bash", verb: "Ran", target: "./gradlew build", bg: true, ts: at(250) },
            { seq: 3, task: "t1", k: "done", ok: true, turns: 1, ts: at(200) },
            { seq: 4, task: "t1", k: "sub", id: "b1", state: "completed", desc: "./gradlew test", summary: "BUILD SUCCESSFUL", bg: true, ts: at(190) },
            { seq: 5, task: "t1", k: "you", msg: "m2", text: "Now the build", ts: at(180) },
            { seq: 6, task: "t1", k: "text", text: "On it.", ts: at(170) },
            { seq: 7, task: "t1", k: "sub", id: "b2", state: "completed", desc: "./gradlew build", summary: "BUILD SUCCESSFUL", bg: true, ts: at(160) },
            { seq: 8, task: "t1", k: "done", ok: true, turns: 2, ts: at(100) }];
          const block = taskBlock(a, t, { evs, reqs: [], dels: [], denied: [], asks: [] });
          console.log(JSON.stringify(block.map((n) => n.className.split(" ")[0])));
        """)
        self.assertEqual(got, ["msg-you", "agent-card", "agent-card", "bg-event", "msg-you", "msg-claude", "meta-line"])

    def test_new_agent_shows_its_shortcut(self):
        mount = r"""
          document.createElementNS = (ns, t) => new Node(t);
          Node.prototype.querySelector = () => new Node("div");
          STATE = { agents_list: [], projects: [], repos: [], speech: { enabled: false }, mcp_servers: {}, presets: {}, images: [], vm_defaults: {}, setup: {} };
          Object.defineProperty(globalThis, "navigator", { value: { platform: "Win32" }, configurable: true });  // read once, like the rest of the UI
          VIEWS.new.mount(new Node("main"));
          const P = VIEWS.new.p;
          console.log(JSON.stringify([P.create.textContent, P.create.attrs.title, P.ta.attrs.placeholder, modKey()]));
        """
        on = lambda platform: f'Object.defineProperty(globalThis, "navigator", {{ value: {{ platform: "{platform}" }}, configurable: true }});'
        self.assertEqual(self.run_js(mount, on("MacIntel")),
            ["Create and start⌘⏎", "⌘+Enter creates and starts it. Enter adds a new line.",
             "Describe the task, or leave it empty and send instructions later. Enter adds a new line. ⌘+Enter creates and starts it.", "⌘"])
        self.assertEqual(self.run_js(mount, on("Linux x86_64")),
            ["Create and startCtrl ⏎", "Ctrl+Enter creates and starts it. Enter adds a new line.",
             "Describe the task, or leave it empty and send instructions later. Enter adds a new line. Ctrl+Enter creates and starts it.", "Ctrl "])

    def test_new_agent_starts_without_a_repository(self):
        """Also in a project with repositories, so a private session never gets one by accident."""
        got = self.run_js(r"""
          document.createElementNS = (ns, t) => new Node(t);
          Node.prototype.querySelector = () => new Node("div");
          const proj = { id: "p1", name: "Lantern", repos: ["omni/respawn"], pending: [], defaults: { mcp: [] } };
          STATE = { agents_list: [], projects: [proj], repos: ["me/app", "omni/respawn"], speech: { enabled: false }, mcp_servers: {}, presets: {},
            images: [], vm_defaults: {}, setup: { steps: [], claude: "pasted" }, tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 } };
          Object.defineProperty(globalThis, "navigator", { value: { platform: "Linux" }, configurable: true });
          VIEWS.new.mount(new Node("main")); VIEWS.new.update(true);
          const P = VIEWS.new.p, opts = () => P.repo.kids.filter((k) => k.tag === "option" && !k.disabled).map((k) => k.textContent);
          const out = [P.repo.value, opts()];
          NEW.project = "p1"; VIEWS.new.update(true);
          out.push(P.repo.value, opts());
          NEW.repo = "me/app"; VIEWS.new.update(true);
          out.push(P.repo.value);  // what you picked stays
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, ["", ["No repository (scratch folder)", "me/app", "omni/respawn"],
                               "", ["No repository (scratch folder)", "omni/respawn", "me/app"], "me/app"])

    def test_new_agent_offers_an_account_only_for_a_shared_repository(self):
        got = self.run_js("""
          document.createElementNS = (ns, t) => new Node(t);
          Node.prototype.querySelector = () => new Node("div");
          const proj = { id: "p1", name: "Acme", repos: ["me/app"], pending: [], defaults: { mcp: [], account: "work" } };
          STATE = { agents_list: [], projects: [proj], repos: ["me/app", "me/solo"], speech: { enabled: false }, mcp_servers: {}, presets: {},
            images: [], vm_defaults: {}, setup: { steps: [], claude: "pasted" }, tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 },
            accounts: [{ token: "bot", name: "cillybox", repos: ["me/app", "me/solo"] }, { token: "work", name: "acme-agent", repos: ["me/app"] }] };
          Object.defineProperty(globalThis, "navigator", { value: { platform: "Linux" }, configurable: true });
          VIEWS.new.mount(new Node("main"));
          const P = VIEWS.new.p, opts = () => P.account.kids.map((k) => k.textContent);
          const out = [];
          NEW.repo = "me/solo"; VIEWS.new.update(true);
          out.push(!!P.accountRow.hidden);  // one account has it
          NEW.repo = "me/app"; VIEWS.new.update(true);
          out.push(!!P.accountRow.hidden, opts(), P.account.value);
          NEW.project = "p1"; VIEWS.new.update(true);  // the project's account
          out.push(P.account.value);
          let body = null;
          api = async (m, path, b) => { body = b; return { id: "abcd1234" }; };
          loadState = async () => {}; go = () => {};
          P.inject = { get: async () => null, clear() {} };
          await create();
          out.push(body.account, body.repo);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, False, ["cillybox (default)", "acme-agent"], "bot", "work", "work", "me/app"])

    def test_a_kept_disk_is_only_offered_bigger_sizes(self):
        got = self.run_js("""
          STATE = { role: "owner", agents_list: [], vm_defaults: { max_cpus: 8, max_memory_mb: 16384, max_disk_gb: 200, disk_gb: 20 } };
          const sizes = (a) => {
            AV = AV || {}; AV.res = null; resetPicks(a);
            const walk = (n, out) => { if (n && n.tag === "select" && n.attrs["aria-label"] === "Disk") out.push(n); (n?.kids || []).forEach((k) => typeof k === "object" && walk(k, out)); return out; };
            const sel = walk(resourcesRow(a), [])[0];
            return [sel.kids.map((o) => o.textContent).join(","), String(sel.value)];
          };
          const base = { id: "a1", name: "x", cpus: 2, memory_mb: 2048, state: "stopped", running: false };
          console.log(JSON.stringify([sizes(Object.assign({ disk_gb: 60, mode: "persistent" }, base)),
            sizes(Object.assign({ disk_gb: 60, mode: "ephemeral" }, base)), sizes(Object.assign({ mode: "ephemeral" }, base))]));
        """)
        self.assertEqual(got, [["60 GB,80 GB,100 GB,150 GB,200 GB", "60"],
                               ["20 GB,30 GB,40 GB,60 GB,80 GB,100 GB,150 GB,200 GB", "60"],
                               ["20 GB,30 GB,40 GB,60 GB,80 GB,100 GB,150 GB,200 GB", "20"]])

    def test_secrets_list_order_and_names(self):
        got = self.run_js("""
          const st = { "token:bot": "pasted", "panel_token": "missing", "mcp:PIXELLAB_API_KEY": "missing",
            "agent:claude:CLAUDE_CODE_OAUTH_TOKEN": "command (not loaded yet)", "research:CLAUDE_CODE_OAUTH_TOKEN": "saved on this PC" };
          const cfg = { agents: { claude: { label: "Claude Code" } }, tokens: { bot: { repos: ["me/app"] } } };
          const list = secretList(st, cfg);
          const agents = [{ name: "coder", repo: "me/app", agent: "claude", mcp: ["pixellab"] }, { name: "r", profile: "research" }];
          const lib = { pixellab: { secrets: ["PIXELLAB_API_KEY"] } };
          console.log(JSON.stringify([list.map((s) => s.key), list.map((s) => s.name), list.map((s) => secretUsedBy(s.key, cfg, agents, lib)),
            list.map((s) => secretUsers(s.key, cfg, agents, lib)),
            storedText("pasted", { pasted: null }, ""), storedText("command (not loaded yet)", {}, "pass show gh"), storedText("missing", {}, "")]));
        """)
        self.assertEqual(got[0], ["mcp:PIXELLAB_API_KEY", "agent:claude:CLAUDE_CODE_OAUTH_TOKEN", "panel_token",
                                  "research:CLAUDE_CODE_OAUTH_TOKEN", "token:bot"])  # missing, locked, then set (an optional one isn't missing)
        self.assertEqual(got[1], ["PIXELLAB_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "Panel GitHub token", "CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN"])
        self.assertEqual(got[2], ["coder", "coder", "Pull requests page", "r", "coder"])  # the table's Used by column
        self.assertEqual(got[3], ["Used by coder (MCP: pixellab)", "Used by coder", "Used by the Pull requests page", "Used by r", "Used by coder"])
        self.assertEqual(got[4:], ["Pasted, kept in memory", "From the command pass show gh, not read yet", ""])

    def test_repo_list_never_drops_a_configured_repo(self):
        got = self.run_js("""
          const listed = [{ full_name: "me/app", permissions: { push: true } }, { full_name: "me/ro", permissions: { pull: true } }];
          console.log(JSON.stringify(repoRows(listed, new Set(["me/app", "me/old"])).map((r) => [r.full_name, r.usable, !!r.missing])));
        """)
        self.assertEqual(got, [["me/app", True, False], ["me/ro", False, False], ["me/old", True, True]])

    def test_never_reach_takes_addresses_only(self):
        got = self.run_js("""
          console.log(JSON.stringify(["203.0.113.7", "2001:db8::/32", "10.0.0.0/8", "example.com", "*.ngrok.io", "1.2.3.4 x"].map(looksLikeAddress)));
        """)
        self.assertEqual(got, [True, True, True, False, False, False])

    def test_inbox_device_and_note_items(self):
        got = self.run_js("""
          const dev = { kind: "device", name: "Work laptop", code: "004213" }, note = { kind: "note", project_name: "Lantern", agent: null };
          console.log(JSON.stringify([itemTitle(dev), itemSummary(dev), itemFrom(dev), KIND.device, itemTitle(note)]));
        """)
        self.assertEqual(got, ["Pair Work laptop?", "Check that it shows the code 004 213", "A new device", ["Device", "lavender"], "Add a note to Lantern?"])

    def test_a_device_is_paired_only_from_its_review_page(self):
        got = self.run_js("""
          STATE = { role: "owner" };
          const card = inboxCard({ kind: "device", key: "dev:d1", id: "d1", name: "Work laptop", code: "004213" });
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          console.log(JSON.stringify(all(card).filter((n) => n.tag === "button").map((n) => n.textContent)));
        """)
        self.assertEqual(got, ["Deny", "Review"])
        src = "".join(read(os.path.join(STATIC, f)) for f in FILES)
        # the one place that approves: reviewDevice, next to the whole code
        self.assertEqual(src.count("decideDevice(it, true)"), 1)
        self.assertIn("done(await decideDevice(it, true))", read(os.path.join(STATIC, "inbox.js")).split("function reviewDevice")[1].split("\nfunction ")[0])
        self.assertNotIn("/approve`", read(os.path.join(STATIC, "pages.js")).split("async function refreshPaired")[1].split("\nfunction ")[0])
        self.assertNotIn("read files", src)

    def test_vm_image_rows_stack_on_phones(self):
        css = read(os.path.join(STATIC, "style.css"))
        phone = "".join(part.split("\n}\n")[0] for part in css.split("@media %s {" % PHONE_MQ)[1:])
        self.assertIn(".image-line { grid-template-columns: minmax(0, 1fr) 36px;", phone)
        self.assertIn(".image-cards { grid-template-columns: 1fr; }", phone)

    def test_only_the_owner_can_add_an_mcp_server(self):
        got = self.run_js("""
          const text = (role) => { STATE = { role, mcp_servers: {} }; return mcpControls({ id: "a1", name: "x", mcp: [] }).map((n) => n.textContent).join("|"); };
          console.log(JSON.stringify([text("owner").includes("+ Add a server"), text("device").includes("+ Add a server")]));
        """)
        self.assertEqual(got, [True, False])

    def test_add_a_server_takes_a_new_key_by_name_and_value(self):
        got = self.run_js("""
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          const sent = [];
          globalThis.api = async (m, u, body) => { sent.push([m, u, body]); return { name: body.name, server: {}, note: "" }; };
          loadState = async () => {};
          const dialog = async (fill) => {
            document.body.kids = []; STATE = { role: "owner", can_save_secrets: true };
            mcpAddDialog("x", () => {});
            const nodes = all(document.body), by = (l) => nodes.find((n) => n.attrs["aria-label"] === l);
            for (const n of nodes) if (["input", "textarea"].includes(n.tag)) n.value = "";
            by("Sent as").value = "bearer";
            const btn = (t) => nodes.find((n) => n.tag === "button" && n.textContent === t);
            const keySw = nodes.find((n) => n.className.includes("switch") && n.parent?.textContent.includes("It needs an API key"));
            fill({ by, btn, keySw, type: (l, v) => { by(l).value = v; by(l).fire("input"); } });
            const add = btn("Add");
            const ready = !add.disabled;
            if (ready) { add.fire("click"); await Promise.resolve(); }
            return [ready, nodes.find((n) => n.attrs["aria-label"] === "Key").type];
          };
          const out = [];
          out.push(await dialog(({ type, keySw, by }) => { type("Name", "pixellab"); type("URL", "https://api.pixellab.ai/mcp"); keySw.fire("click");
            out.push(by("Key name").value); by("Sent as").value = "x-api-key"; type("Key", "pk-123"); }));
          out.push(await dialog(({ type, keySw, btn }) => { btn("Local").fire("click"); type("Name", "files"); type("Command", "npx -y srv /work"); keySw.fire("click"); type("Key name", "lower"); }));
          out.push(await dialog(({ type, keySw, btn }) => { btn("Local").fire("click"); type("Name", "files"); type("Command", "npx -y srv /work"); keySw.fire("click"); type("Key name", "FILES_TOKEN"); }));
          out.push(await dialog(({ type, btn }) => { btn("Paste a command").fire("click");
            type("claude mcp add command", 'claude mcp add ref https://mcp.ref.example/mcp -t http -H "Authorization: Bearer ref-123"'); }));
          console.log(JSON.stringify([out, sent]));
        """)
        out, sent = got
        self.assertEqual(out[0], "PIXELLAB_API_KEY")  # suggested from the name
        self.assertEqual(out[1:], [[True, "password"], [False, "password"], [True, "password"], [True, "password"]])  # a key name in capitals only
        self.assertEqual(sent[0], ["POST", "/api/mcp", {"name": "pixellab", "url": "https://api.pixellab.ai/mcp",
                                                         "key": {"name": "PIXELLAB_API_KEY", "header": "x-api-key", "value": "pk-123", "remember": True}}])
        self.assertEqual(sent[1][2], {"name": "files", "command": "npx", "args": ["-y", "srv", "/work"],
                                      "key": {"name": "FILES_TOKEN", "header": "bearer", "value": "", "remember": True}})
        self.assertEqual(sent[2][2], {"name": "ref", "server": {"type": "http", "url": "https://mcp.ref.example/mcp", "headers": {"Authorization": "Bearer ${REF_API_KEY}"}},
                                      "keys": {"REF_API_KEY": "ref-123"}, "remember": True})
        self.assertEqual(len(sent), 3)

    def test_the_mcp_library_sets_keys_duplicates_and_removes(self):
        got = self.run_js("""
          const lib = { pixellab: { type: "http", url: "https://api.pixellab.ai/mcp", headers: { "x-api-key": "${PIXELLAB_API_KEY}" } },
            files: { type: "stdio", command: "npx", args: ["srv"] } };
          const calls = [];
          globalThis.api = async (m, u, body) => { calls.push([m, u, body]);
            if (u === "/api/policy" && m === "GET") return { policy: { permission_mode: "dontAsk", claude_md: "", managed_settings: {} }, mcp_servers: lib, mcp_keys: { PIXELLAB_API_KEY: "missing" } };
            if (u.endsWith("/delete")) delete lib.files;
            if (u.endsWith("/duplicate")) lib[body.name] = lib.pixellab;
            return {}; };
          loadState = async () => {};
          STATE = { role: "owner", policy_version: 3, plugins: {}, agents_list: [{ id: "a1", name: "coder", mcp: ["files"] }] };
          const main = new Node("main");
          VIEWS.policy.mount(main);
          for (let i = 0; i < 4; i++) await Promise.resolve();
          const P = VIEWS.policy.p, rows = () => P.mcpList.querySelectorAll(".mcp-item");
          const first = rows().map((r) => r.textContent);
          // the JSON has an unsaved edit: a removal follows it there, so Save doesn't bring the server back
          P.mcp.value = JSON.stringify(Object.assign(JSON.parse(P.mcp.value), { extra: { type: "stdio", command: "x" } })); P.mcp.fire("input");
          confirmModal = async () => true; promptModal = async () => "pixel2";
          openPop = (anchor, node) => { globalThis.MENU = node; return true; };
          rows()[0].kids.at(-1).fire("click");
          const items = MENU.kids.map((k) => k.textContent);
          rows()[1].kids.at(-1).fire("click");
          MENU.kids.find((k) => k.textContent === "Remove").fire("click");
          for (let i = 0; i < 8; i++) await Promise.resolve();
          rows()[0].fire("contextmenu");
          MENU.kids.find((k) => k.textContent === "Duplicate…").fire("click");
          for (let i = 0; i < 8; i++) await Promise.resolve();
          console.log(JSON.stringify([first, items, calls.filter(([m]) => m === "POST"), Object.keys(JSON.parse(P.mcp.value)), rows().map((r) => r.kids[0].kids[0].textContent)]));
        """)
        first, items, posts, json_keys, names = got
        self.assertIn("http · api.pixellab.ai", first[0])
        self.assertIn("PIXELLAB_API_KEYNot setSet key", first[0])
        self.assertIn("On for coder", first[1])
        self.assertIn("stdio · npx srv", first[1])
        self.assertEqual(items, ["Set PIXELLAB_API_KEY…", "Duplicate…", "", "Remove"])
        self.assertEqual(posts, [["POST", "/api/mcp/files/delete", {}], ["POST", "/api/mcp/pixellab/duplicate", {"name": "pixel2"}]])
        self.assertEqual(json_keys, ["pixellab", "extra", "pixel2"])
        self.assertEqual(names, ["pixellab", "pixel2"])

    def test_add_a_server_that_signs_in_with_oauth(self):
        got = self.run_js("""
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          const sent = [];
          globalThis.api = async (m, u, body) => { sent.push(body); return { name: body.name, server: { auth: body.auth }, note: "" }; };
          loadState = async () => {};
          document.body.kids = []; STATE = { role: "owner", can_save_secrets: true };
          mcpAddDialog("x", () => {});
          const nodes = all(document.body), by = (l) => nodes.find((n) => n.attrs["aria-label"] === l);
          for (const n of nodes) if (["input", "textarea"].includes(n.tag)) n.value = "";
          by("Sent as").value = "bearer";
          const type = (l, v) => { by(l).value = v; by(l).fire("input"); };
          const swOf = (t) => nodes.find((n) => n.className.includes("switch") && n.parent?.textContent.includes(t));
          const key = swOf("It needs an API key"), oauth = swOf("Sign in with the provider (OAuth)");
          type("Name", "eleven"); type("URL", "https://api.eleven.example/mcp");
          key.fire("click"); oauth.fire("click");
          const exclusive = [key.attrs["aria-checked"], oauth.attrs["aria-checked"]];
          type("Client ID", " cid-9 ");
          const oauthRow = oauth.parent;
          nodes.find((n) => n.tag === "button" && n.textContent === "Local").fire("click");
          const hiddenForLocal = oauthRow.hidden;
          nodes.find((n) => n.tag === "button" && n.textContent === "Remote").fire("click");
          nodes.find((n) => n.tag === "button" && n.textContent === "Add").fire("click");
          for (let i = 0; i < 4; i++) await Promise.resolve();
          console.log(JSON.stringify([exclusive, hiddenForLocal, sent]));
        """)
        exclusive, hidden_for_local, sent = got
        self.assertEqual(exclusive, ["false", "true"])  # one way to sign in
        self.assertTrue(hidden_for_local)  # only a remote server signs in with OAuth
        self.assertEqual(sent, [{"name": "eleven", "url": "https://api.eleven.example/mcp", "auth": "oauth", "client_id": "cid-9"}])

    def test_the_mcp_library_shows_and_starts_oauth_sign_ins(self):
        got = self.run_js("""
          const srv = { type: "http", url: "https://api.eleven.example/mcp", auth: "oauth" };
          const lib = { a: srv, b: srv, c: srv };
          const calls = [], opened = [];
          globalThis.api = async (m, u, body) => { calls.push([m, u, body]);
            if (u === "/api/policy") return { policy: { permission_mode: "dontAsk", claude_md: "", managed_settings: {} }, mcp_servers: lib, mcp_keys: {} };
            if (u.endsWith("/sign-in")) return { url: "https://auth.eleven.example/authorize?state=s" };
            return {}; };
          window.open = (u, t, f) => opened.push([u, t, f]);
          const realTimeout = setTimeout; globalThis.setTimeout = (f, ms) => (ms === 2000 ? (f(), {}) : realTimeout(f, ms));
          let polls = 0;
          loadState = async () => { if (++polls === 2) STATE.mcp_servers.c.oauth = "signed-in"; };
          confirmModal = async () => true;
          STATE = { role: "owner", policy_version: 3, plugins: {}, agents_list: [],
            mcp_servers: Object.fromEntries([["a", "signed-in"], ["b", "needs-sign-in"], ["c", "signed-out"]].map(([n, oauth]) =>
              [n, { type: "http", hosts: ["api.eleven.example"], secrets: [], oauth }])) };
          const main = new Node("main");
          VIEWS.policy.mount(main);
          for (let i = 0; i < 4; i++) await Promise.resolve();
          const P = VIEWS.policy.p, rows = () => P.mcpList.querySelectorAll(".mcp-item").map((r) => r.textContent);
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          const button = (row, t) => all(P.mcpList.querySelectorAll(".mcp-item")[row]).find((n) => n.tag === "button" && n.textContent === t);
          const first = rows();
          button(2, "Sign in").fire("click");
          for (let i = 0; i < 20; i++) await Promise.resolve();
          const after = rows();
          button(0, "Sign out").fire("click");
          for (let i = 0; i < 8; i++) await Promise.resolve();
          STATE.role = "device";
          const device = mcpControls({ id: "a1", name: "x", mcp: [] }).map((n) => n.textContent);
          console.log(JSON.stringify([first, after, opened, calls.filter(([m]) => m === "POST"), device]));
        """)
        first, after, opened, posts, device = got
        self.assertIn("Signed in · refreshes itselfSign out", first[0])
        self.assertIn("Needs sign-inSign in", first[1])
        self.assertIn("Not signed inSign in", first[2])
        self.assertIn("Signed in · refreshes itself", after[2])
        self.assertEqual(opened, [["https://auth.eleven.example/authorize?state=s", "_blank", "noopener,noreferrer"]])
        self.assertEqual(posts, [["POST", "/api/mcp/c/sign-in", {}], ["POST", "/api/secrets", {"key": "mcp-oauth:a", "forget": True}]])
        self.assertIn("Needs sign-in", device[1])  # a paired device sees the state only
        self.assertNotIn("Sign in", "".join(device))

    def test_secrets_lists_oauth_sign_ins_as_mcp(self):
        got = self.run_js("""
          STATE = { mcp_servers: { eleven: { oauth: "needs-sign-in" }, other: { oauth: "signed-out" } } };
          const row = (key, st) => { const state = secretState(key, st); return [secretKind(key), secretChip({ key, st, state }), !!state.missing, secretAbout(key, {}).name]; };
          console.log(JSON.stringify([row("mcp-oauth:eleven", "pasted"), row("mcp-oauth:other", "missing"),
            (STATE.mcp_servers.other.oauth = "signed-in", row("mcp-oauth:other", "saved on this PC"))]));
        """)
        self.assertEqual(got, [["mcp", ["Needs sign-in", "warn"], False, "Sign-in for eleven"],
                               ["mcp", ["Not signed in", ""], False, "Sign-in for other"],  # never Missing: there is nothing to paste
                               ["mcp", ["Signed in", "ok"], False, "Sign-in for other"]])

    def test_agent_links_open_after_showing_where_they_go(self):
        got = self.run_js("""
          const opened = [], asked = [];
          confirmModal = async (title, body) => { asked.push([title, body.textContent]); return asked.length === 1; };
          window.open = (u, t, f) => { opened.push([u, f]); };
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          const links = (text) => all(new Node("p", "")).concat(...inline(text).filter((n) => n instanceof Node).map(all)).filter((n) => n.tag === "a");
          const one = (text) => { const a = links(text)[0]; return a ? [a.href ?? a.attrs.href, a.textContent] : inline(text).map((n) => n.textContent ?? n).join(""); };
          const out = [
            one("see https://docs.example.com/setup."),
            one("the [setup guide](https://docs.example.com/setup?x=1)"),
            one("[github.com/me/app](https://evil.example/steal)"),
            one("[PR](https://github.com/me/app/pull/7)"),
            one("[x](javascript:alert(1))"),
            one("[x](https://github.com@evil.example/a)"),
            one("ftp://files.example/a"),
          ];
          const a = links("https://docs.example.com/setup")[0];
          const e1 = a.fire("click"), e2 = a.fire("click");
          a.fire("auxclick", { button: 1 }); const e3 = a.fire("auxclick", { button: 2 });
          await Promise.resolve(); await Promise.resolve();
          out.push([e1.prevented, e2.prevented, !!e3.prevented, asked.length, asked[0], opened]);
          console.log(JSON.stringify(out));
        """, prelude=read(os.path.join(STATIC, "md.js")).replace('"use strict";', ""))
        self.assertEqual(got[0], ["https://docs.example.com/setup", "https://docs.example.com/setup"])
        self.assertEqual(got[1], ["https://docs.example.com/setup?x=1", "setup guide (docs.example.com)"])
        self.assertEqual(got[2], ["https://evil.example/steal", "github.com/me/app (evil.example)"])  # the real host follows the text
        self.assertEqual(got[3], ["https://github.com/me/app/pull/7", "PR"])  # GitHub opens straight away, as before
        self.assertEqual(got[4:7], ["x (javascript:alert(1))", "x (https://github.com@evil.example/a)", "ftp://files.example/a"])  # never links
        self.assertEqual(got[7], [True, True, False, 3, ["Open this link?", "docs.example.comhttps://docs.example.com/setupAn agent wrote it. Check where it goes."],
                                  [["https://docs.example.com/setup", "noopener,noreferrer"]]])  # opened only when you say Open

    def test_skill_switches_send_the_agents_skills(self):
        got = self.run_js("""
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([u, b]); return {}; };
          toast = () => {}; loadState = async () => {};
          const a = { id: "a1", name: "x", skills: ["pixel-eye"] };
          const run = (role, skills) => { STATE = { role, skills }; return skillControls(a); };
          const box = run("owner", { "pixel-eye": { description: "Draws eyes." }, "notes": { description: "Writes notes." } });
          const sws = box.flatMap((n) => n.kids || []).filter((k) => k.className && k.className.includes("switch"));
          sws[1].fire("click");
          await Promise.resolve();
          console.log(JSON.stringify([box.map((n) => n.textContent), calls, run("device", {}).map((n) => n.textContent)]));
        """)
        self.assertEqual(got[0], ["pixel-eyeDraws eyes.", "notesWrites notes.", "Edit your skills"])
        self.assertEqual(got[1], [["/api/agents/a1/skills", {"skills": ["pixel-eye", "notes"]}]])
        self.assertEqual(got[2], ["No skills yet. Upload them on your PC."])  # a phone can't upload

    def test_keys_from_before_the_rename_move_over_once(self):
        prelude = r"""
          const mem = (init) => { const m = new Map(Object.entries(init)); return { getItem: (k) => (m.has(k) ? m.get(k) : null),
            setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), dump: () => Object.fromEntries(m) }; };
          globalThis.LS = mem({ "vmpanel-device-token": "dev-old", "vmpanel-sidebar": "{}", "cilly-notify": "new", "vmpanel-notify": "old" });
          globalThis.SS = mem({ "vmpanel-token": "tok", "vmpanel-view": "{}" });
        """
        got = self.run_js("""
          console.log(JSON.stringify([LS.dump(), SS.dump(), TOKEN]));
        """, prelude=prelude + "Object.assign(globalThis, { localStorage: LS, sessionStorage: SS });")
        self.assertEqual(got[0], {"cilly-device-token": "dev-old", "cilly-sidebar": "{}", "cilly-notify": "new"})  # a newer value wins
        self.assertEqual(got[1], {"cilly-token": "tok", "cilly-view": "{}"})
        self.assertEqual(got[2], "tok")

    PROJECT_PRELUDE = """
          const all = (n, out = []) => { if (n instanceof Node) { out.push(n); n.kids.forEach((k) => all(k, out)); } return out; };
          const buttons = (n) => all(n).filter((x) => x.tag === "button").map((x) => x.textContent);
          const text = (nodes) => nodes.map((n) => (n instanceof Node ? n.textContent : "")).join("|");
          const item = (id, text, state) => ({ id, text, state, task: null, agent_id: null, agent: null, created: "" });
          const p = { id: "p1", name: "Lantern", instructions: "A notes app.", notes: [{ id: "n1", text: "Run pnpm test." }], files: [{ name: "spec.md", size: 2048 }],
            allow: ["crates.io"], repos: ["me/demo-repo"], route: null, research_agent: "r1", research_auto: false,
            pending: [{ id: "s1", text: "Redis is on 6379.", agent: "a1", created: "" }, { id: "s2", text: "Use SQLite 3.45.", agent: "a1", created: "" }],
            defaults: { mcp: [], auto_stop: null, mode: null, image: null, model: null, effort: null } };
          const coder = { id: "a1", name: "coder", project: "p1", profile: "coding", repo: "me/demo-repo", branch: "agent/wc", pr: "https://github.com/me/demo-repo/pull/7",
            pr_ci: "passed", summary: "Added per-site ports", status: { key: "waiting" }, tasks: [],
            backlog: [item("b1", "Show the word count.", "doing"), item("b2", "Export as Markdown.", "open"), item("b3", "Set up pnpm.", "done")] };
          const fixer = { id: "a2", name: "web-fixer", project: "p1", profile: "coding", repo: "me/plugin-lib", branch: "agent/sync", pr: "", status: { key: "idle" }, tasks: [],
            backlog: [item("b4", "Sync settings.", "open"), item("b5", "Load test the server.", "open")] };
          const researcher = { id: "r1", name: "researcher", project: "p1", profile: "research", status: { key: "idle" }, tasks: [] };
          STATE = { role: "owner", repos: ["me/demo-repo", "me/plugin-lib"], mcp_servers: {}, images: [], projects: [p], agents_list: [coder, fixer, researcher],
            routes: { standard: "direct", names: [], kinds: {}, tor: {} } };
          const members = [coder, fixer, researcher];
          const PRS = [{ repo: "me/demo-repo", number: 7, title: "Add a word count", branch: "agent/wc", url: "https://github.com/me/demo-repo/pull/7", draft: false },
            { repo: "me/plugin-lib", number: 9, title: "Sync settings", branch: "someone/else", url: "https://github.com/me/plugin-lib/pull/9", draft: true },
            { repo: "me/other", number: 4, title: "Not ours", branch: "agent/x", url: "https://github.com/me/other/pull/4", draft: false }];
          PROJECT_PRS.list = PRS;
          const prs = projectPrs(members);
          const calls = [], went = [];
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return {}; };
          globalThis.loadState = async () => {}; globalThis.pollInbox = async () => {};
          go = (view, o) => { went.push([view, o || {}]); Object.assign(UI, { view, sec: null }, o || {}); };
          UI.sec = null;
    """

    def test_project_header(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const header = (role) => { STATE.role = role; const h = projectHeader(p, members, prs); return [h.textContent, buttons(h)]; };
          const owner = header("owner"), device = header("device");
          console.log(JSON.stringify({ owner, device }));
        """)
        self.assertIn("2 open PRs", got["owner"][0])
        self.assertIn("+ New agent here", got["owner"][1])
        self.assertIn("···", got["owner"][1])
        self.assertNotIn("Delete project", got["owner"][0])  # in the ··· menu now
        self.assertIn("+ New agent here", got["device"][1])
        self.assertNotIn("···", got["device"][1])  # a paired device can't change projects

    def test_the_project_summary_counts_and_links(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const scrolled = [];
          Node.prototype.scrollIntoView = function () { scrolled.push(Object.keys(IDS).find((k) => IDS[k] === this)); };
          const sum = projectSummary(p, members, prs), links = sum.kids.filter((k) => k.tag === "button");
          const words = sum.textContent;
          for (const b of links) { UI.sec = null; b.fire("click"); }
          const fromOverview = [went.splice(0), scrolled.splice(0)];
          UI.sec = "files";
          links.at(-1).fire("click");
          const fromFiles = [[UI.sec, went.length], scrolled.splice(0)];  // in place on the PC: no go()
          STATE.role = "device";
          const ro = projectSummary(p, members, prs);
          coder.project = researcher.project = null;
          const bare = projectSummary({ ...p, pending: [] }, [fixer], []).textContent;
          console.log(JSON.stringify({ words, fromOverview, fromFiles, bare, ro: [ro.textContent, buttons(ro)] }));
        """)
        self.assertEqual(got["words"], "3 agents·1 needs you·2 open PRs·4 backlog items·2 suggested notes")
        # the overview is open: only the backlog switches tabs, the rest scroll to their group
        self.assertEqual(got["fromOverview"], [[["project", {"projectId": "p1", "sec": "backlog"}]],
                                               ["proj-agents", "proj-agents", "proj-prs", "proj-pending"]])
        self.assertEqual(got["fromFiles"], [["overview", 0], ["proj-pending"]])
        self.assertEqual(got["bare"], "1 agent·2 backlog items")  # no zero counts
        self.assertEqual(got["ro"], ["3 agents·1 needs you·2 open PRs·4 backlog items·2 suggested notes", []])  # to read on a paired device

    def test_the_project_header_has_a_row_per_agent_with_its_pr(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const rows = members.map(projectAgentRow);
          const pr = all(rows[0]).find((n) => n.tag === "a");
          rows[1].kids[0].fire("click");
          const empty = projectHeader(p, [], []).textContent;
          console.log(JSON.stringify({ rows: rows.map((r) => r.textContent), href: pr.attrs.href, dot: all(pr).find((n) => n.className.startsWith("st-dot")).className,
            went, empty }));
        """)
        self.assertEqual(got["rows"], ["coderme/demo-repoWaiting for you · Added per-site portsPR #7· checks passed",
                                       "web-fixerme/plugin-libIdleNo PR yet", "researcherOpen webIdle"])
        self.assertEqual((got["href"], got["dot"]), ("https://github.com/me/demo-repo/pull/7", "st-dot ok"))
        self.assertEqual(got["went"], [["agent", {"agentId": "a2", "tab": "chat"}]])
        self.assertIn("No agents yet.", got["empty"])

    def test_the_project_goal_is_a_field_next_to_the_progress(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const saved = [];
          updateProject = async (pid, body, ok) => { saved.push([pid, body, ok]); return body.goal === "Bad" ? null : {}; };
          const head = (q) => projectHeader(q, members, prs);
          const empty = head(p), field = (h) => all(h).find((n) => n.className === "goal-field");
          const before = [field(empty).value, field(empty).attrs.placeholder, empty.textContent.includes("Goal:"), all(empty).find((n) => n.className === "prog-fill").style.width];
          const withGoal = head({ ...p, goal: "Ship the Christmas event by 12-24." }), f = field(withGoal);
          const shown = [all(withGoal).find((n) => n.className.includes("ph-goal")).textContent, f.value];
          f.value = "Other"; const esc = f.fire("keydown", { key: "Escape" });
          const afterEsc = [f.value, !!esc.stopped];
          f.value = "  Ship it by 12-20. "; f.fire("keydown", { key: "Enter" });
          f.value = "Ship the Christmas event by 12-24."; f.fire("blur");  // unchanged
          f.value = ""; f.fire("blur");
          f.value = "Bad"; f.fire("blur");
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          const ro = head({ ...p, goal: "Ship it." });
          const roNone = head(p);
          for (const a of [coder, fixer]) a.backlog = [];
          STATE.role = "owner";
          const noItems = head(p).textContent;
          console.log(JSON.stringify({ before, shown, afterEsc, saved, bad: f.value, ro: [ro.textContent.includes("Goal: Ship it."), all(ro).some((n) => n.tag === "input" && n.className === "goal-field")],
            roNone: roNone.textContent.includes("Goal"), noItems: [noItems.includes("done"), noItems.includes("Set a goal")] }));
        """)
        self.assertEqual(got["before"], ["", "Set a goal", False, "20%"])  # 1 of the 5 items is done
        self.assertEqual(got["shown"], ["Goal:1 of 5 done", "Ship the Christmas event by 12-24."])
        self.assertEqual(got["afterEsc"], ["Ship the Christmas event by 12-24.", True])
        self.assertEqual(got["saved"], [["p1", {"goal": "Ship it by 12-20."}, "Goal saved"], ["p1", {"goal": ""}, "Goal removed"],
                                        ["p1", {"goal": "Bad"}, "Goal saved"]])
        self.assertEqual(got["bad"], "Ship the Christmas event by 12-24.")  # refused: back to the saved one
        self.assertEqual(got["ro"], [True, False])  # a paired device reads it
        self.assertFalse(got["roNone"])
        self.assertEqual(got["noItems"], [False, False])  # no bar without items; the field's placeholder isn't text

    def test_the_project_menu_renames_and_deletes(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          let pop = null;
          const log = [];
          openPop = (anchor, node) => { pop = node; };
          confirmModal = async (title, body, action) => { log.push([title, action]); return true; };
          const h = projectHeader(p, members, prs), title = all(h).find((n) => n.tag === "input");
          title.focus = () => log.push("focus"); title.select = () => log.push("select");
          all(h).find((n) => n.textContent === "···").fire("click");
          const items = buttons(pop);
          all(pop).find((n) => n.textContent === "Rename").fire("click");
          all(pop).find((n) => n.textContent === "Delete project").fire("click");
          await new Promise((r) => setTimeout(r, 10));
          console.log(JSON.stringify({ items, log, calls, went }));
        """)
        self.assertEqual(got["items"], ["Rename", "Delete project"])
        self.assertEqual(got["log"], ["focus", "select", ["Delete Lantern?", "Delete project"]])
        self.assertEqual(got["calls"], [["POST", "/api/projects/p1/delete", {}]])
        self.assertEqual(got["went"], [["new", {}]])

    def test_the_project_tabs_start_on_the_overview(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const tabs = projectPage(p, members, {}, prs)[1];
          const labels = tabs.kids.map((t) => t.textContent), on = tabs.kids.filter((t) => t.className === "tab on").map((t) => t.textContent);
          tabs.kids[2].fire("click");
          UI.sec = "files";
          const now = projectPage(p, members, {}, prs)[1].kids.filter((t) => t.className === "tab on").map((t) => t.textContent);
          UI.sec = "nonsense";
          console.log(JSON.stringify({ labels, on, went, now, fallback: projectTab() }));
        """)
        self.assertEqual(got["labels"], ["Overview", "Instructions and notes", "Backlog4", "Files1", "Settings"])
        self.assertEqual(got["on"], ["Overview"])
        self.assertEqual(got["went"], [["project", {"projectId": "p1", "sec": "backlog"}]])
        self.assertEqual(got["now"], ["Files1"])
        self.assertEqual(got["fallback"], "overview")

    def test_a_project_tab_changes_in_place_on_the_pc_and_keeps_the_scroll(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const saved = {};
          sessionStorage.setItem = (k, v) => { saved[k] = v; };
          Object.assign(UI, { view: "project", projectId: "p1", sec: "overview" });
          const page = new Node("div"); page.className = "page"; page.scrollTop = 640;
          const main = new Node("main"); main.append(page); IDS.main = main;
          let updates = 0;
          VIEWS.project.update = () => { updates++; };
          const tabs = projectPage(p, members, {}, prs)[1];
          tabs.kids[3].fire("click");                     // Files, on the PC
          const pc = [UI.sec, updates, page.scrollTop, went.length, JSON.parse(saved["cilly-view"]).sec];
          window.matchMedia = () => ({ matches: true });  // a phone: each tab is its own screen
          tabs.kids[4].fire("click");
          console.log(JSON.stringify({ pc, phone: went.at(-1) }));
        """)
        self.assertEqual(got["pc"], ["files", 1, 640, 0, "files"])
        self.assertEqual(got["phone"], ["project", {"projectId": "p1", "sec": "settings"}])

    def test_the_project_tab_is_kept_for_a_reload(self):
        got = self.run_js("""
          const saved = {};
          sessionStorage.setItem = (k, v) => { saved[k] = v; }; sessionStorage.getItem = (k) => saved[k] ?? null;
          globalThis.api = async () => ({ prs: [], errors: [] });
          renderSidebar = () => {}; renderMobileNav = () => {}; lookBar = () => {}; checkNotify = () => {}; checkPairing = () => {}; applyLook = () => {};
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], pending: [], defaults: { mcp: [] } };
          STATE = { role: "owner", repos: [], mcp_servers: {}, images: [], projects: [p], agents_list: [], setup: { done: true }, tools: {} };
          go("project", { projectId: "p1", sec: "files" });
          const kept = JSON.parse(saved["cilly-view"]).sec;
          Object.assign(UI, { view: null, projectId: null, sec: null });
          route();
          const after = [UI.view, UI.projectId, UI.sec];
          go("project", { projectId: "p1" });  // the sidebar's link: the overview
          console.log(JSON.stringify({ kept, after, fresh: [UI.sec, JSON.parse(saved["cilly-view"]).sec] }));
        """)
        self.assertEqual(got, {"kept": "files", "after": ["project", "p1", "files"], "fresh": [None, None]})

    def test_each_project_tab_shows_its_part(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const tab = (k) => { UI.sec = k; return projectPage(p, members, {}, prs).slice(2); };
          const over = tab("overview"), review = all(over[1]).filter((n) => n.tag === "a").map((n) => [n.textContent, n.attrs.href]);
          const notes = tab("notes"), backlog = tab("backlog"), files = tab("files"), settings = tab("settings");
          PROJECT_PRS.list = null;
          const loading = text(tab("overview"));
          PROJECT_PRS.errors = ["me/demo-repo: the panel's token can't see this repository"];
          const failed = text(tab("overview"));
          const notesIn = all(over[0]).filter((n) => n.tag === "textarea").map((n) => n.value);
          console.log(JSON.stringify({ over: text(over), notesIn, overButtons: buttons(over[1]), review, notes: [text(notes), buttons(el("div", {}, ...notes)),
            all(notes[0]).find((n) => n.tag === "textarea").value], backlog: text(backlog), backlogButtons: buttons(backlog[0]), files: [text(files), buttons(files[0])],
            settings: [text(settings), buttons(settings[0]), settings[0].kids.map((c) => c.kids.length)], loading, failed }));
        """)
        over = got["over"]
        self.assertEqual(got["notesIn"], ["Redis is on 6379.", "Use SQLite 3.45."])  # to edit before adding
        for want in ("Suggested notes", "Add to notes", "Export as Markdown.", "Being worked on", "Load test the server.",
                     "Add a word count", "me/demo-repo #7 · coder · Open · checks passed", "Sync settings", "me/plugin-lib #9 · Draft"):
            self.assertIn(want, over)
        self.assertNotIn("Set up pnpm.", over)  # the overview has what's open, the Backlog tab all of it
        self.assertNotIn("Not ours", over)  # a PR on a repository no agent here works on
        self.assertEqual(got["overButtons"], ["All items", "Open backlog", "Do now", "Open backlog", "Do now", "Do now", "All PRs"])
        self.assertEqual(got["review"], [["Review", "https://github.com/me/demo-repo/pull/7"], ["Review", "https://github.com/me/plugin-lib/pull/9"]])
        self.assertIn("Run pnpm test.", got["notes"][0])
        self.assertEqual(got["notes"][1], ["Save", "Remove", "Add"])
        self.assertEqual(got["notes"][2], "A notes app.")
        self.assertIn("Set up pnpm.", got["backlog"])
        self.assertIn("Done", got["backlog"])
        self.assertLess(got["backlog"].index("Show the word count."), got["backlog"].index("Export as Markdown."))  # doing, open, then done
        self.assertLess(got["backlog"].index("Export as Markdown."), got["backlog"].index("Set up pnpm."))
        self.assertEqual(got["backlogButtons"], ["Open backlog", "Do now", "Open backlog", "Do now", "Do now"])
        self.assertEqual((("spec.md" in got["files"][0]), got["files"][1]), (True, ["i", "Remove", "+ Upload files"]))  # i: the (i) with the details
        for want in ("Defaults for new agents", "Web research", "Answered by", "YOLO mode", "Allowed sites", "Route"):
            self.assertIn(want, got["settings"][0])
        self.assertIn("Save sites", got["settings"][1])
        self.assertEqual(got["settings"][2], [1, 3])  # the defaults in the wide column, research, handoffs and sites beside them
        self.assertIn("Loading…", got["loading"])
        self.assertIn("the panel's token can't see this repository", got["failed"])

    def test_the_lifecycle_list_and_the_attach_dialog_keep_their_own_styles(self):
        css = read(os.path.join(STATIC, "style.css"))
        for rule in (".radio-list {", ".radio-row {", ".radio {", ".keycap {", "textarea.editor.prose {"):
            self.assertEqual(css.count("\n" + rule), 1, rule)
        pages = read(os.path.join(STATIC, "pages.js"))
        self.assertIn('class: "mode-list"', pages)
        self.assertNotIn("radio-row", pages)

    def test_links_into_settings_open_their_tab(self):
        src = read(os.path.join(STATIC, "app.js")) + read(os.path.join(STATIC, "agent.js"))
        self.assertIn('openSettings("images") }, el("span", { class: "pulse" }), "Building an image")', src)
        self.assertIn('openSettings("github"); } }, "refresh in Settings → GitHub access")', src)
        tabs = re.findall(r'openSettings\("(\w+)"\)', src)
        keys = re.findall(r'\["(\w+)", "[^"]+"\]', read(os.path.join(STATIC, "pages.js")).split("const SETTINGS_TABS = ", 1)[1].split(";", 1)[0])
        self.assertTrue(tabs and set(tabs) <= set(keys), (tabs, keys))

    def test_a_whisper_server_that_cant_be_reached_never_locks_the_box(self):
        """The box stayed read-only, with a red mic and no way to type, while every phrase waited for a
        whisper server that wasn't there: only reopening the panel got it back."""
        got = self.run_js(r"""
          STATE = { speech: { enabled: true, timeout_s: 60 } };
          navigator.mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) };
          globalThis.AudioContext = class { constructor() { this.sampleRate = 48000; this.destination = {}; }
            createMediaStreamSource() { return { connect() {} }; } createScriptProcessor() { return { connect() {} }; } close() {} };
          const box = () => { const ta = el("textarea"); Object.assign(ta, { value: "Fix ", selectionStart: 4, selectionEnd: 4, setSelectionRange() {}, dispatchEvent() {} }); return ta; };
          const tick = (ms = 20) => new Promise((r) => setTimeout(r, ms));
          const toasts = [];
          toast = (m) => toasts.push(m);
          const phrase = () => {  // a phrase you finished saying
            VOICE.seg = { id: ++VOICE.segId, frames: [new Float32Array(480)], ms: 1000, voicedMs: 1000, silentMs: 0, dirty: false };
            voiceCloseSegment();
          };
          const state = (ta, b) => [VOICE.on, !!VOICE.area, ta.readOnly, b.classList.contains("recording"), ta.value];
          const mic = (ta) => {  // a button with a working class list (the fake DOM's ignores add and remove)
            const b = micButton(ta, null, "agent:a1"), on = new Set();
            b.classList = { add: (c) => on.add(c), remove: (c) => on.delete(c), toggle() {}, contains: (c) => on.has(c) };
            return b;
          };
          const out = [];
          // 1. the server can't be reached: one toast, the recording stops, the box comes back with your text
          let calls = 0;
          api = async () => { calls++; await tick(); throw new Error("can't reach the whisper server at gpu-box:8080: no answer within 5 s"); };
          let ta = box(), b = mic(ta);
          b.fire("click"); await tick();
          phrase(); phrase(); phrase();
          // and one you're still saying when the failure comes back: stopping closes it, and it mustn't wait
          VOICE.seg = { id: ++VOICE.segId, frames: [new Float32Array(480)], ms: 600, voicedMs: 600, silentMs: 0, dirty: false };
          for (let i = 0; i < 10; i++) await tick();
          out.push([calls, toasts, state(ta, b)]);
          // 2. the server hangs: stopping shows Cancel, and the mic (or Esc) gives the box back at once
          let answer;
          api = () => new Promise((r) => { answer = r; });
          ta = box(); b = mic(ta);
          b.fire("click"); await tick();
          phrase();
          b.fire("click"); await tick();  // stop: it waits for the phrase
          out.push([b.title, state(ta, b)]);
          b.fire("click"); await tick(); await tick(80);  // cancel
          out.push(state(ta, b));
          // 3. a new recording; the old answer comes back late and stays out of it
          b.fire("click"); await tick();
          answer({ text: "old words" }); await tick();
          out.push([VOICE.texts, ta.value]);
          b.fire("click"); await tick(80);
          // 4. a hanging server can't hold the box past its time limit, even when timers run late
          api = () => new Promise(() => {});
          ta = box(); b = mic(ta);
          b.fire("click"); await tick(); phrase();
          b.fire("click"); await tick();
          const now = Date.now; Date.now = () => now() + 71000; await tick(80); Date.now = now;
          out.push(state(ta, b));
          console.log(JSON.stringify(out));
        """)
        failed, cancel_shown, cancelled, late, timed_out = got
        self.assertEqual(failed[0], 1)  # the first failure ends it: no request per phrase
        self.assertEqual(failed[1], ["Voice input stopped: can't reach the whisper server at gpu-box:8080: no answer within 5 s"])
        self.assertEqual(failed[2], [False, False, False, False, "Fix "])
        self.assertEqual(cancel_shown, ["Turning your words into text. Click to cancel.", [False, True, True, True, "Fix "]])
        self.assertEqual(cancelled, [False, False, False, False, "Fix "])
        self.assertEqual(late, [[], "Fix "])
        self.assertEqual(timed_out, [False, False, False, False, "Fix "])
        app = read(os.path.join(STATIC, "app.js"))
        self.assertIn('else if (typeof VOICE !== "undefined" && VOICE.area) voiceCancel();', app)  # Esc cancels too

    def test_the_mic_always_lets_go(self):
        """Drawing the message box again (another tab and back) made a new mic button that couldn't stop the
        recording: the browser kept the microphone, and a new recording couldn't start."""
        got = self.run_js(r"""
          STATE = { speech: { enabled: true } };
          const tracks = [];
          let asked = 0;
          navigator.mediaDevices = { getUserMedia: async () => { asked++; const t = { live: true, stop() { this.live = false; } }; tracks.push(t); return { getTracks: () => [t] }; } };
          globalThis.AudioContext = class { constructor() { this.sampleRate = 48000; this.destination = {}; }
            createMediaStreamSource() { return { connect() {} }; } createScriptProcessor() { return { connect() {} }; } close() {} };
          const box = () => { const ta = el("textarea"); Object.assign(ta, { value: "", selectionStart: 0, selectionEnd: 0, setSelectionRange() {}, dispatchEvent() {} }); return ta; };
          const gone = (n) => Object.defineProperty(n, "isConnected", { get: () => false });
          const live = () => tracks.filter((t) => t.live).length;
          const tick = () => new Promise((r) => setTimeout(r, 20));
          const out = [];
          const ta1 = box(), b1 = micButton(ta1, null, "agent:a1");
          b1.fire("click"); b1.fire("click"); await tick();  // a double click opens the microphone once
          out.push([asked, live(), VOICE.on]);
          gone(ta1);  // the box is drawn again: the new one takes over
          const ta2 = box(), b2 = micButton(ta2, null, "agent:a1");
          out.push([VOICE.btn === b2, ta2.readOnly, b2.title]);
          b2.fire("click"); await tick(); await tick();  // and its button stops it
          out.push([live(), VOICE.on, !!VOICE.area, ta2.readOnly]);
          const b3 = micButton(box(), null, "agent:a2");
          b3.fire("click"); await tick();
          b2.fire("click"); await tick(); await tick();  // any mic button stops the one recording
          out.push([asked, live(), VOICE.on]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[1, 1, True], [True, True, "Stop recording (Esc)"], [0, False, False, False], [2, 0, False]])

    def test_the_new_agent_prompt_keeps_the_mic_on_its_row(self):
        pages, css = read(os.path.join(STATIC, "pages.js")), read(os.path.join(STATIC, "style.css"))
        self.assertIn('P.repo, P.name, el("div", { class: "acts" }, P.attachBtn, P.files, P.mic)', pages)
        self.assertIn(".new-main .composer .bottom { column-gap: 6px; }", css)

    def test_the_phone_review_bar_says_approve_and_send(self):
        got = self.run_js("""
          STATE = { role: "owner", agents_list: [{ id: "r1", name: "researcher", profile: "research", tasks: [] }, { id: "c1", name: "coder", tasks: [] }] };
          const it = { kind: "research", agent: "c1", text: "How?", name: "q", research_agent: "r1" };
          const label = () => reviewResearch(it, []).map((b) => b.textContent);
          const desk = label();
          window.matchMedia = () => ({ matches: true });
          console.log(JSON.stringify([desk, label()]));
        """)
        self.assertEqual(got, [["Deny", "Approve"], ["Deny", "Approve and send"]])

    def test_phone_files_footer_and_attach_sheet(self):
        got = self.run_js("""
          const e = (name, kind, size) => ({ name, kind, size, mtime: 0 });
          const sums = [folderSummary([e("a", "dir", 0), e("b.png", "file", 6348), e("c.json", "file", 412)]), folderSummary([e("a", "dir", 0)]), folderSummary([])];
          STATE = { role: "device", repos: ["me/sprites"], agents_list: [] };
          const a = { id: "a1", name: "sprite-maker" }, anchor = new Node("button");
          attachDialog(a, anchor);
          const desk = [POP === null, document.body.kids.at(-1).className];
          window.matchMedia = () => ({ matches: true });
          attachDialog(a, anchor);
          console.log(JSON.stringify({ sums, desk, sheet: POP.node.className, anchored: POP.anchor === anchor }));
        """)
        self.assertEqual(got["sums"], ["1 folder, 2 files, 6.8 KB", "1 folder", "Empty"])
        self.assertEqual(got["desk"], [True, "modal-back"])  # a dialog on the PC
        self.assertEqual((got["sheet"], got["anchored"]), ("stack tight attach-sheet", True))  # a bottom sheet on a phone

    def test_export_one_file_or_folder_from_its_row(self):
        got = self.run_js("""
          const all = (n, out = []) => { if (n instanceof Node) { out.push(n); n.kids.forEach((k) => all(k, out)); } return out; };
          globalThis.setInterval = () => 0;
          Node.prototype.getBoundingClientRect = () => ({ top: 0, right: 0, bottom: 0, left: 0 });
          const calls = [];
          const listing = { "": [{ name: "renders", kind: "dir", size: 0, mtime: 0 }, { name: "report.md", kind: "file", size: 2048, mtime: 0 },
                                 { name: "passwd", kind: "link", size: 0, mtime: 0 }],
                            renders: [{ name: "a.png", kind: "file", size: 1024, mtime: 0 }, { name: "b.png", kind: "file", size: 2048, mtime: 0 }] };
          globalThis.api = async (m, u, b) => {
            calls.push([m, u, b]);
            if (u.includes("/files?")) return { entries: listing[decodeURIComponent(u.split("path=")[1])] };
            return { export: { id: "e9" }, agent: {} };
          };
          globalThis.loadState = async () => {};
          const tick = () => new Promise((r) => setTimeout(r, 0));
          const a = { id: "a1", name: "coder", running: true, state: "ready", mode: "ephemeral", tasks: [], export_dest: "/home/me/out",
            exports: [{ id: "e1", what: "outbox", subpath: "renders", state: "done", created: "2026-12-16T10:00:00Z", files: 2, bytes: 3072, dest: "/home/me/out" }] };
          const view = (role) => {
            STATE = { role, agents_list: [a], repos: [] }; AV = { id: "a1", pane: new Node("div") }; SIGS = {};
            Object.assign(FB, { key: "a1", what: "outbox", path: "", sel: null });
            renderFiles(a);
            return AV.pane;
          };
          let pane = view("owner");
          await tick(); await tick();
          const acts = all(pane).filter((n) => n.className.includes("fb-act"));
          const rowsWithActs = acts.map((b) => b.parent.kids[0].textContent);
          acts[0].fire("click");
          const menu = all(POP.node).filter((n) => n.tag === "button").map((n) => n.textContent);
          all(POP.node).find((n) => n.textContent === "Export…" && n.tag === "button").fire("click");
          await tick(); await tick();
          const pop = POP.node, title = find(pop, "title").textContent, keep = !!find(pop, "keep-outbox");
          const recent = all(pop).filter((n) => n.className.includes("grow ellipsis")).map((n) => n.textContent);
          all(pop).find((n) => n.tag === "button" && n.textContent === "Export").fire("click");
          await tick();
          const posted = calls.find((c) => c[0] === "POST");
          closePop();
          acts[1].fire("click");
          all(POP.node).find((n) => n.textContent === "Export…" && n.tag === "button").fire("click");
          const fileTitle = find(POP.node, "title").textContent;
          closePop();
          pane = view("device");
          await tick(); await tick();
          const device = [all(pane).filter((n) => n.className.includes("fb-act")).length, pane.textContent.includes("Export is for your PC")];
          console.log(JSON.stringify({ rowsWithActs, menu, title, keep, recent, posted, fileTitle, device }));
          process.exit(0);
        """)
        self.assertEqual(got["rowsWithActs"], ["renders", "report.md2 KB"])  # not the link
        self.assertEqual(got["menu"], ["Export…"])
        self.assertEqual(got["title"], "Export outbox/renders (2 files, 3.1 KB)")
        self.assertFalse(got["keep"])  # keeping the whole outbox is for the whole-outbox Export…
        self.assertIn("outbox/renders", got["recent"][0])
        self.assertEqual(got["posted"], ["POST", "/api/agents/a1/export", {"what": "outbox", "dest": "/home/me/out", "path": "renders"}])
        self.assertEqual(got["fileTitle"], "Export outbox/report.md (2 KB)")
        self.assertEqual(got["device"], [0, True])

    def test_the_project_on_a_phone_is_a_list_of_screens(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          window.matchMedia = () => ({ matches: true });
          const list = projectPhone(p, members, {}, prs);
          const rows = list.at(-1).kids.map((r) => r.textContent), head = list[0];
          list.at(-1).kids[1].fire("click");
          const sub = projectPhone(p, members, {}, prs);
          sub[0].kids[0].fire("click");
          UI.sec = "settings";
          const settings = projectPhone(p, members, {}, prs);
          console.log(JSON.stringify({ rows, head: [find(head, "m-back-link").textContent, find(head, "wide-add").textContent, head.textContent.includes("4 backlog items")],
            sub: [sub[0].textContent, sub[1].textContent, buttons(el("div", {}, ...sub))], went, settings: [settings[1].textContent, buttons(el("div", {}, ...settings)).includes("Save sites")] }));
        """)
        self.assertEqual(got["rows"], ["Overview2›", "Instructions and notes1›", "Backlog4›", "Files1›", "Settings›"])
        self.assertEqual(got["head"], ["← Agents", "+ New agent here", True])
        self.assertEqual(got["sub"], ["← Lantern", "Instructions and notes", ["← Lantern", "Save", "Remove", "Add"]])
        self.assertEqual(got["went"], [["project", {"projectId": "p1", "sec": "notes"}], ["project", {"projectId": "p1"}]])
        self.assertEqual(got["settings"], ["Settings", True])

    BACKLOG_PRELUDE = """
          const all = (n, out = []) => { if (n instanceof Node) { out.push(n); n.kids.forEach((k) => all(k, out)); } return out; };
          const buttons = (n) => all(n).filter((x) => x.tag === "button").map((x) => x.textContent);
          const item = (id, text, state, extra) => ({ id, text, state, task: null, agent_id: null, agent: null, created: "", ...extra });
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], pending: [], defaults: { mcp: [] } };
          const coder = { id: "a1", name: "coder", project: "p1", profile: "coding", state: "ready", running: true, tasks: [],
            backlog_pending: [{ id: "s1", text: "Add a dark theme.", agent: "a1", created: "" }],
            backlog: [item("b1", "Open one", "open"), item("b2", "Being done", "doing", { task: "t1", agent_id: "a1" }), item("b3", "Old", "done"),
              item("b4", "Says done", "check", { agent_id: "a1" })] };
          const helper = { id: "a2", name: "helper", project: "p1", profile: "coding", state: "ready", running: true, tasks: [],
            backlog: [item("b5", "By the other", "doing", { task: "t2", agent_id: "a2" }), item("b6", "Helper's open one", "open")] };
          const loner = { id: "a3", name: "loner", profile: "coding", state: "ready", running: true, tasks: [], backlog: [item("b7", "Alone", "open")] };
          STATE = { role: "owner", repos: [], mcp_servers: {}, images: [], projects: [p], agents_list: [coder, helper, loner,
            { id: "r1", name: "researcher", project: "p1", profile: "research", tasks: [] }] };
          const calls = [];
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return {}; };
          globalThis.loadState = async () => {}; globalThis.pollInbox = async () => {};
    """

    def test_the_project_backlog_is_an_overview_per_agent(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const grouped = (nodes) => el("div", {}, ...nodes).kids.map((g) => [g.kids[0].kids[0].textContent, buttons(g.kids[0]),
            all(g).filter((n) => n.className.includes("backlog-row")).map((r) => [r.kids[0].kids[0].textContent, buttons(r)])]);
          const body = el("div", {}, ...backlogOverview(p, true));
          const groups = grouped(backlogOverview(p, true)), full = grouped(projectParts(p, {}).backlog.body);
          const inputs = all(body).filter((n) => n.tag === "input").length;
          all(body).find((x) => x.textContent === "Do now").fire("click");
          await new Promise((r) => setTimeout(r));
          const count = projectTabs(p).kids[2].textContent;
          STATE.role = "device";
          const ro = el("div", {}, ...projectReadParts(p).backlog.body);
          console.log(JSON.stringify({ groups, full, inputs, count, calls, ro: buttons(ro),
            empty: [el("div", {}, ...backlogOverview({ id: "p9" }, true)).textContent, el("div", {}, ...backlogOverview({ id: "p9" }, true, true)).textContent] }));
        """)
        # the overview: each member's open and doing items under its name (what's being done first), not the done or checked ones,
        # and not the research agent or an agent in no project
        self.assertEqual(got["groups"], [["coder", ["Open backlog"], [["Being done", []], ["Open one", ["Do now"]]]],
                                         ["helper", ["Open backlog"], [["By the other", []], ["Helper's open one", ["Do now"]]]]])
        # the Backlog tab: all of them, done and checked ones last
        self.assertEqual(got["full"], [["coder", ["Open backlog"], [["Being done", []], ["Open one", ["Do now"]], ["Says done", []], ["Old", []]]],
                                       ["helper", ["Open backlog"], [["By the other", []], ["Helper's open one", ["Do now"]]]]])
        self.assertEqual((got["inputs"], got["count"]), (0, "Backlog4"))  # no add box: items belong to an agent
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/backlog/b1/do-now", {}]])
        self.assertEqual(got["ro"], ["Open backlog", "Open backlog"])  # a paired device reads it, no Do now
        self.assertEqual(got["empty"], ["Nothing open.", "No backlog items yet."])

    def test_a_long_backlog_is_paged(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          coder.backlog = Array.from({ length: 25 }, (_, i) => item(`${i}`.padStart(8, "0"), `item ${i}`, "open"));
          const nodes = backlogList(coder, true);
          const over = backlogOverview(p, true)[0].kids[1];
          console.log(JSON.stringify([all(nodes[0]).filter((n) => n.className.includes("backlog-row")).length, nodes[0].kids.at(-1).textContent,
            over.kids.at(-1).textContent]));
        """)
        self.assertEqual(got, [20, "Show 5 more (5 not shown)", "Show 5 more (5 not shown)"])

    def test_the_backlog_tab_on_an_agent(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const tabBar = () => Object.assign(new Node("div"), { querySelector: () => null });
          AV = { id: "a3", tabs: tabBar(), pane: new Node("div") };
          UI.tab = "chat";
          let pop = null;
          openPop = (anchor, node) => { pop = node; };
          const moreLabels = () => { AV.tabs.kids.at(-1).fire("click"); return pop.kids.map((k) => find(k, "grow").kids[0].textContent); };
          renderTabs(loner);
          const tabs = moreLabels();
          AV.tabs = tabBar();
          renderTabs(STATE.agents_list[3]);
          const research = moreLabels();
          AV = { id: "a1", pane: new Node("div") };
          renderBacklog(coder);
          const head = [AV.pane.kids[0].kids[0].textContent, all(AV.pane.kids[0].kids[2]).some((n) => n.tag === "input")];
          const rows = all(AV.pane).filter((n) => n.className.includes("backlog-row")).map((r) => [r.kids[0].kids[0].textContent, buttons(r)]);
          const suggested = all(AV.pane).find((n) => n.className.includes("note-pending"));
          all(AV.pane).find((x) => x.textContent === "Do now").fire("click");
          await new Promise((r) => setTimeout(r));
          AV.backlogIn.input.value = "Write the docs.";
          AV.backlogIn.add();
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          renderBacklog(coder);
          console.log(JSON.stringify({ tabs, research, head, rows, suggested: buttons(suggested), calls,
            device: [buttons(AV.pane), AV.pane.textContent.includes("Changed on your PC."), AV.pane.textContent.includes("Add a dark theme.")] }));
        """)
        self.assertEqual(got["tabs"], ["Logs", "Backlog", "Subagents"])  # under More; an agent in no project has one too
        self.assertNotIn("Backlog", got["research"])
        self.assertEqual(got["head"], ["Backlog", True])  # the add box on top
        self.assertEqual(got["rows"], [["Says done", ["Reopen", "Confirm"]], ["Being done", ["coder", "Reopen", "Done"]],
                                       ["Open one", ["Priority", "Remove", "Done", "Do now"]], ["Old", ["Remove", "Reopen"]]])  # the done one folded away
        self.assertEqual(got["suggested"], ["Dismiss", "Add to backlog"])
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/backlog/b1/do-now", {}], ["POST", "/api/agents/a1/backlog", {"text": "Write the docs.", "priority": "normal"}]])
        self.assertEqual(got["device"], [["Priority", "Added"], True, False])  # read only but for the sort, no suggestions to decide

    def test_backlog_items_have_a_priority_and_two_orders(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const day = (d) => `2026-01-0${d}T10:00:00Z`;
          coder.backlog = [item("b1", "Old normal", "open", { created: day(1) }), item("b2", "New high", "open", { created: day(3), priority: "high" }),
            item("b3", "Low", "open", { created: day(2), priority: "low" }), item("b4", "Doing low", "doing", { created: day(4), priority: "low", task: "t1", agent_id: "a1" }),
            item("b5", "Done high", "done", { created: day(5), priority: "high" }), item("b6", "Same second", "open", { created: day(3) })];
          coder.backlog_pending = [{ id: "s1", text: "Add snow.", agent: "a1", created: "", priority: "high" }, { id: "s2", text: "Add rain.", agent: "a1", created: "", priority: "normal" }];
          helper.backlog = [];
          let pop = null;
          openPop = (anchor, node) => { pop = node; POP = { node }; return true; };
          AV = { id: "a1", pane: new Node("div") };
          renderBacklog(coder);
          const texts = (n) => all(n).filter((x) => x.className.includes("backlog-row")).map((r) => r.kids[0].kids[0].kids.at(-1).textContent);  // after the tag
          const rows = () => texts(AV.pane);
          const tags = (n) => all(n).filter((x) => x.className.startsWith("tag ")).map((x) => x.className + " " + x.textContent);
          const overview = () => texts(el("div", {}, ...backlogOverview(p, true)));
          const byPriority = [rows(), overview(), tags(AV.pane)];
          const seg = all(AV.pane).find((n) => n.className.startsWith("seg") && n.kids[0].textContent === "Priority");
          const sortLabel = seg.parent.kids[0].textContent;
          seg.kids[1].fire("click");  // Added: newest first
          const byAdded = [rows(), overview(), BACKLOG_SORT];
          const card = inboxCard({ kind: "backlog", key: "backlog:a1:s1", id: "s1", agent: "a1", created: "", text: "Add snow.", check: false, priority: "high" });
          const plain = inboxCard({ kind: "backlog", key: "backlog:a1:s2", id: "s2", agent: "a1", created: "", text: "Add rain.", check: false, priority: "normal" });
          all(AV.pane).find((x) => x.attrs.title === "Change its priority").fire("click");  // the first open row's, not the sort control
          const menu = pop.kids.map((k) => k.className + " " + k.textContent);
          pop.kids[2].fire("click");
          await new Promise((r) => setTimeout(r));
          AV.backlogIn.pick.kids[0].fire("click");
          AV.backlogIn.input.value = "Ship it.";
          AV.backlogIn.add();
          await new Promise((r) => setTimeout(r));
          BACKLOG_SORT = "priority";
          console.log(JSON.stringify({ byPriority, byAdded, sortLabel, menu, calls, cards: [tags(card), tags(plain)] }));
        """)
        # doing first, then open items by priority, the oldest first; done folded away. The project overview follows
        self.assertEqual(got["byPriority"], [["Doing low", "New high", "Old normal", "Same second", "Low", "Done high"], ["Doing low", "New high", "Old normal", "Same second", "Low"],
                                             ["tag warn High", "tag dim Low", "tag warn High", "tag dim Low", "tag warn High"]])  # suggested, then the rows
        # newest first, and of two added in the same second the later one first
        self.assertEqual(got["byAdded"], [["Doing low", "Same second", "New high", "Low", "Old normal", "Done high"], ["Doing low", "Same second", "New high", "Low", "Old normal"], "added"])
        self.assertEqual(got["sortLabel"], "Sort by")
        self.assertEqual(got["menu"], ["menu-item High", "menu-item on Normal", "menu-item Low"])  # the first open row's, "Same second"
        self.assertEqual(got["calls"], [["POST", "/api/agents/a1/backlog/b6/priority", {"priority": "low"}], ["POST", "/api/agents/a1/backlog", {"text": "Ship it.", "priority": "high"}]])
        self.assertEqual(got["cards"], [["tag ok Backlog", "tag warn High"], ["tag ok Backlog"]])

    def test_the_backlog_tab_shows_each_agents_progress(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const heads = el("div", {}, ...projectParts(p, {}).backlog.body).kids.map((g) => g.kids[0].textContent);
          console.log(JSON.stringify(heads));
        """)
        self.assertEqual(got, ["coder1 of 4 doneOpen backlog", "helper0 of 2 doneOpen backlog"])

    STUCK = """
          const stuck = { kind: "stuck", key: "stuck:p1", id: "p1", agent: null, project: "p1", project_name: "Lantern", created: "",
            text: "Lantern hasn't moved for 26 h: 2 open items, nothing done or started since Tue 14:02", reason: "idle", item: null,
            goal: "Ship the Christmas event by 12-24.", progress: { done: 1, total: 6 }, last: "2026-12-15T14:02:00Z",
            open: [{ agent: "a1", id: "b1", text: "Open one" }, { agent: "a2", id: "b6", text: "Helper's open one" }] };
    """

    def test_a_stuck_project_in_the_inbox_and_its_review_page(self):
        got = self.run_js(self.BACKLOG_PRELUDE + self.STUCK + """
          window.matchMedia = () => ({ matches: false });
          const card = (it) => { const c = inboxCard(it); return [c.kids[0].textContent, c.kids[1].textContent, c.kids[2].textContent, buttons(c)]; };
          const out = { card: card(stuck), kind: KIND.stuck, from: itemFrom(stuck) };
          all(inboxCard(stuck)).find((x) => x.textContent === "Dismiss").fire("click", { stopPropagation() {} });
          await new Promise((r) => setTimeout(r));
          VIEWS.review.p = { inner: el("div"), key: null };
          const parts = [];
          const acts = reviewStuck({ ...stuck, reason: "bounce", item: "b6" }, parts);
          const page = el("div", {}, ...parts);
          out.review = [page.textContent, acts.map((b) => b.textContent), buttons(page),
            all(page).filter((n) => n.className.includes("stuck-item")).map((n) => n.kids[0].kids[0].textContent)];
          all(page).find((x) => x.textContent === "Do now").fire("click");
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          const dparts = [];
          out.device = [buttons(inboxCard(stuck)), reviewStuck(stuck, dparts).map((b) => b.textContent), buttons(el("div", {}, ...dparts))];
          console.log(JSON.stringify({ out, calls }));
        """)
        o = got["out"]
        self.assertEqual(o["kind"], ["Stuck", "warn"])
        self.assertEqual(o["from"], "Lantern")
        self.assertTrue(o["card"][0].startswith("StuckLantern"))
        self.assertEqual(o["card"][1:], ["Lantern hasn't moved for 26 h: 2 open items, nothing done or started since Tue 14:02",
                                         "Goal: Ship the Christmas event by 12-24. · 1 of 6 done", ["Dismiss", "Review"]])
        text, acts, btns, marked = o["review"]
        for part in ("GoalShip the Christmas event by 12-24.", "Progress1 of 6 done", "Last activity", "Open items2", "Open onecoder", "Helper's open onehelper"):
            self.assertIn(part, text)
        self.assertEqual((acts, btns, marked), (["Open project", "Dismiss"], ["Do now", "Do now"], ["Helper's open one"]))
        self.assertEqual(o["device"], [["Review"], ["Open project"], []])  # a paired device reads it
        self.assertEqual(got["calls"], [["POST", "/api/projects/p1/stuck/dismiss", {}], ["POST", "/api/agents/a1/backlog/b1/do-now", {}]])

    def test_backlog_items_in_the_inbox(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          window.matchMedia = () => ({ matches: false });
          const base = { kind: "backlog", project: "p1", agent: "a1", created: "", text: "Add a dark theme." };
          const card = (it) => { const c = inboxCard(it); return [c.kids[0].textContent, c.kids[1].textContent, buttons(c)]; };
          const out = [card({ ...base, id: "s1", key: "backlog:a1:s1", check: false }), card({ ...base, id: "b4", key: "backlog:a1:b4", check: true })];
          all(inboxCard({ ...base, id: "b4", check: true })).find((x) => x.textContent === "Confirm").fire("click", { stopPropagation() {} });
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          out.push(card({ ...base, id: "s1", check: false }));
          console.log(JSON.stringify({ out, calls }));
        """)
        self.assertEqual([o[1:] for o in got["out"]], [["Add to its backlog?", ["Dismiss", "Add"]], ["coder says it did this", ["Reopen", "Confirm"]],
                                                     ["Add to its backlog?", ["Review"]]])
        self.assertTrue(got["out"][0][0].startswith("Backlog"))
        self.assertIn("coder", got["out"][0][0])
        self.assertEqual(got["calls"][0], ["POST", "/api/agents/a1/backlog/b4/done", {}])

    SCHED_PRELUDE = BACKLOG_PRELUDE + """
          const sched = (extra) => ({ id: "s1", name: "Digest", agent: "a1", prompt: "Write it.", kind: "daily", at: "06:00", enabled: true,
            last_run: null, created: "", by: "you", next_text: "tomorrow at 06:00", ...extra });
    """

    def test_the_words_for_each_kind_of_schedule(self):
        got = self.run_js(self.SCHED_PRELUDE + """
          const all4 = [sched(), sched({ kind: "weekly", day: 0, at: "09:30" }), sched({ kind: "weekly", day: 6 }), sched({ kind: "every", hours: 12 }),
            sched({ kind: "every", hours: 1 }), sched({ kind: "once", time: "2026-12-16T17:00:00Z", time_text: "Dec 16 at 18:00" })];
          console.log(JSON.stringify([all4.map(scheduleWords), scheduleNext(sched()), scheduleNext(sched({ enabled: false })),
            scheduleNext(sched({ kind: "once", enabled: false, last_run: "2026-12-16T17:00:05Z", next_text: null })), scheduleLast(sched())]));
        """)
        self.assertEqual(got, [["Daily at 06:00", "Mondays at 09:30", "Sundays at 06:00", "Every 12 hours", "Every hour", "Once, Dec 16 at 18:00"],
                               "Next tomorrow at 06:00", "Off", "Done", "Not run yet"])

    def test_the_schedules_tab_lists_them_and_acts_right_away(self):
        got = self.run_js(self.SCHED_PRELUDE + """
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return { schedules: SCHED.list }; };
          VIEWS.settings.p = {};
          const T = schedulesTab();
          VIEWS.settings.p.schedules = T;
          T.render();
          const loading = T.node.textContent;
          Object.assign(SCHED, { loaded: true, zone: "CET", list: [sched(), sched({ id: "s2", name: "Heap check", agent: "a2", kind: "once",
            time_text: "today at 18:00", by: "helper", error: "its agent was deleted", enabled: false })] });
          T.render();
          const rows = all(T.node).filter((n) => n.className === "set-row");
          const text = rows.map((r) => r.textContent);
          all(rows[0]).find((n) => n.textContent === "Run now").fire("click");
          await new Promise((r) => setTimeout(r));
          const empty = schedulesTab(); SCHED.list = []; SIGS.schedulesTab = null; empty.render();
          console.log(JSON.stringify([loading, buttons(rows[0]), text, calls.map((c) => c.slice(0, 2)), empty.node.textContent.includes("No schedules yet")]));
        """)
        self.assertEqual(got[0], "Loading…")
        self.assertEqual(got[1], ["Run now", "Edit", "Delete", ""])  # and the switch
        self.assertIn("Digest", got[2][0])
        self.assertIn("coder · Daily at 06:00 · Next tomorrow at 06:00", got[2][0])
        self.assertIn("helper · Once, today at 18:00 · Off", got[2][1])
        self.assertIn("Asked for by helper.", got[2][1])
        self.assertIn("Failed: its agent was deleted", got[2][1])
        self.assertEqual(got[3], [["POST", "/api/schedules/s1/run-now"]])
        self.assertTrue(got[4])

    def test_the_schedule_form_sends_what_applies(self):
        got = self.run_js(self.SCHED_PRELUDE + """
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return { schedules: [] }; };
          scheduleDialog(null, "a2");
          const modal = document.body.kids.at(-1);
          const inputs = all(modal).filter((n) => ["input", "select", "textarea"].includes(n.tag));
          const [agent, name, prompt, kind] = inputs;
          const fields = all(modal).filter((n) => n.className === "field");
          const shown = () => fields.filter((f) => !f.hidden).map((f) => f.kids[0].textContent);
          const out = [agent.value, shown()];
          kind.value = "weekly"; kind.fire("change"); out.push(shown());
          kind.value = "every"; kind.fire("change"); out.push(shown());
          kind.value = "once"; kind.fire("change"); out.push(shown());
          name.value = " Heap check "; prompt.value = "Check the heap.";
          all(modal).find((n) => n.textContent === "Add schedule").fire("click");
          await new Promise((r) => setTimeout(r));
          console.log(JSON.stringify([out, calls]));
        """)
        self.assertEqual(got[0], ["a2", ["Agent", "Name", "Message", "Repeat", "Time"], ["Agent", "Name", "Message", "Repeat", "Day", "Time"],
                                  ["Agent", "Name", "Message", "Repeat", "Every how many hours"], ["Agent", "Name", "Message", "Repeat", "Date", "Time"]])
        self.assertEqual(got[1][0][:2], ["POST", "/api/schedules"])
        self.assertEqual({k: got[1][0][2][k] for k in ("agent", "name", "prompt", "kind", "enabled")},
                         {"agent": "a2", "name": "Heap check", "prompt": "Check the heap.", "kind": "once", "enabled": True})

    def test_schedules_in_the_agent_menu_the_tasks_tab_and_the_inbox(self):
        got = self.run_js(self.SCHED_PRELUDE + """
          const a = STATE.agents_list[0];
          const owner = agentMenu(a).textContent.includes("Schedule a message…");
          STATE.role = "device";
          const device = agentMenu(a).textContent.includes("Schedule a message…");
          STATE.role = "owner";
          const row = taskRow(a, { id: "t1", state: "done", created: "2026-12-15T06:00:01Z", instructions: "Write it.", schedule: "Digest" }).textContent;
          const it = { kind: "schedule", key: "sched:a1:p1", id: "p1", agent: "a1", created: "", time: "2026-12-15T17:00:00Z", when_text: "today at 18:00", text: "Check the heap." };
          const card = inboxCard(it);
          const out = [owner, device, row.includes("Scheduled: Digest"), itemTitle(it), card.textContent.includes("Check the heap."), buttons(card), KIND.schedule];
          all(card).find((x) => x.textContent === "Approve").fire("click", { stopPropagation() {} });
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          out.push(buttons(inboxCard(it)));
          console.log(JSON.stringify([out, calls]));
        """)
        self.assertEqual(got[0], [True, False, True, "coder wants to wake today at 18:00", True, ["Dismiss", "Approve"], ["Follow-up", "accent"], ["Review"]])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/schedule-proposals/p1/approve", {}]])

    def test_a_handoff_in_the_inbox_the_review_page_and_the_agent_tabs(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const files = [{ path: "report.md", size: 2048 }, { path: "notes/todo.txt", size: 11 }];
          const it = { kind: "handoff", key: "hand:a1:h1", id: "h1", agent: "a1", created: "", to: "a2", reply_to: null,
            why: "It owns the parser.", message: "Check it.", reply: true, files };
          const rep = { ...it, key: "hand:a2:h2", id: "h2", agent: "a2", to: "a1", reply_to: "h1", why: "", message: "", reply: false,
            files: [{ path: "reply.md", size: 9 }] };
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return m === "GET" ? { files: [{ path: "report.md", content: "# Report" }] } : {}; };
          const card = inboxCard(it);
          const out = [itemTitle(it), itemSummary(it), buttons(card), KIND.handoff, itemTitle(rep), buttons(inboxCard(rep))];
          Object.assign(INBOX, { items: [], loaded: true });
          VIEWS.review.p = { inner: el("div"), key: null };
          const parts = [el("div"), el("div"), el("h1"), el("div")];
          const acts = reviewHandoff(it, parts);
          const page = el("div", {}, ...parts);
          const sel = all(page).find((x) => x.tag === "select");
          out.push(all(sel).filter((x) => x.tag === "option").map((x) => x.textContent), sel.value, page.textContent.includes("report.md (2 KB)"),
            page.textContent.includes("Why"), page.textContent.includes("Asked for."), acts.map((b) => b.textContent));
          sel.value = "a3";
          acts[1].fire("click");
          await new Promise((r) => setTimeout(r));
          const rparts = [el("div"), el("div"), el("h1"), el("div")];
          const racts = reviewHandoff(rep, rparts);
          out.push(all(el("div", {}, ...rparts)).some((x) => x.tag === "select"));
          racts[0].fire("click");
          await new Promise((r) => setTimeout(r));
          out.push(taskRow(STATE.agents_list[1], { id: "t1", state: "done", created: "", instructions: "Handoff h1", from_agent: "a1" }).textContent.includes("From coder"));
          out.push(["waiting", "sent", "replied", "dismissed"].map((st) => all(handoffRow(STATE.agents_list[0], { id: "h1", kind: "send", to: "a2", why: "x", files, state: st, created: "" }))
            .filter((x) => x.tag === "button").map((x) => x.textContent).join()));
          console.log(JSON.stringify([out, calls.filter((c) => c[0] === "POST")]));
        """)
        self.assertEqual(got[0], ["coder wants to send 2 files to helper", "It owns the parser.", ["Dismiss", "Review"], ["Handoff", "accent"],
                                  "helper replies to coder", ["Dismiss", "Review"], ["helper", "loner"], "a2", True, True, True,
                                  ["Dismiss", "Approve"], False, True, ["Review", "", "", ""]])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/handoffs/h1/approve", {"to": "a3"}], ["POST", "/api/agents/a2/handoffs/h2/dismiss", {}]])

    def test_a_file_that_isnt_text_shows_its_kind_and_size_never_its_bytes(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const files = [{ path: "plugin.zip", size: 13002342, kind: "zip" }, { path: "notes.txt", size: 2048 }];
          const it = { kind: "handoff", key: "hand:a1:h1", id: "h1", agent: "a1", created: "", to: "a2", reply_to: null,
            why: "It owns the parser.", message: "", reply: false, files };
          globalThis.api = async () => ({ files: [files[0], { path: "notes.txt", content: "Plain notes" }] });
          const parts = [el("div"), el("div"), el("h1"), el("div")];
          reviewHandoff(it, parts);
          await new Promise((r) => setTimeout(r, 10));
          const page = el("div", {}, ...parts).textContent;
          const row = handoffRow(STATE.agents_list[0], { id: "h1", kind: "send", to: "a2", why: "x", files, state: "sent", created: "" }).textContent;
          console.log(JSON.stringify([page.includes("zip, 13 MB"), page.includes("Plain notes"), row.includes("13 MB")]));
        """)
        self.assertEqual(got, [True, True, True])

    def test_roles_show_in_the_header_the_sidebar_and_the_project_rows(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          Object.assign(coder, { role: "Reviewer", role_note: "Reviews every PR.", repo: "me/app", branch: "agent/x", mode: "persistent" });
          STATE.egress_ports = [443];
          const popped = [];
          openPop = (anchor, node) => popped.push(node);
          const head = () => { AV = { id: "a1", head: new Node("div"), sub: new Node("div") }; SIGS = {}; renderHead(coder);
            return [AV.head.kids.slice(0, 3).map((k) => [k.className, k.textContent]), AV.sub.kids.slice(0, 1).map((k) => k.className)]; };
          const out = [head()];
          const chip = AV.head.kids[1];
          out.push(chip.attrs.title);
          chip.fire("click");
          const fields = all(popped[0]).filter((n) => n.tag === "input");
          out.push(fields.map((f) => [f.value, f.attrs.maxlength, f.attrs.placeholder]));
          fields[0].value = " Lead reviewer "; fields[0].fire("change");
          await new Promise((r) => setTimeout(r));
          out.push(head()[0].map((k) => k[0]).includes("role-chip"));
          window.matchMedia = () => ({ matches: true }); out.push(head()[1]); window.matchMedia = () => ({ matches: false });
          const tag = (a, opts) => all(sidebarRow(a, opts)).filter((n) => n.className.includes("sb-ptag")).map((n) => [n.textContent, n.attrs.title]);
          out.push(tag(coder, { tag: true, compact: true }), tag(helper, { tag: true, compact: true }), tag(coder, { member: true, compact: true }));
          out.push(all(projectAgentRow(coder)).filter((n) => n.className === "role-chip").map((n) => n.textContent), all(projectAgentRow(helper)).some((n) => n.className === "role-chip"));
          console.log(JSON.stringify([out, calls]));
        """)
        self.assertEqual(got[0], [
            [[["name", "coder"], ["role-chip", "Reviewer"], ["br-chip", "me/app · agent/x"]], []],
            "Reviews every PR. Click to change the role.",
            [["Reviewer", 40, "Role, such as Reviewer"], ["Reviews every PR.", 200, "What it does, in one line"]],
            True, ["role-chip"],
            [["Reviewer", "Reviews every PR. · Lantern"]], [["Lantern", "Lantern"]], [],
            ["Reviewer"], False])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/organize", {"role": "Lead reviewer"}]])

    def test_new_agent_takes_a_role_and_links_to_whos_who(self):
        got = self.run_js(r"""
          document.createElementNS = (ns, t) => new Node(t);
          Node.prototype.querySelector = () => new Node("div");
          STATE = { agents_list: [{ id: "a1", name: "coder", profile: "coding", role: "Reviewer", tasks: [] }, { id: "a2", name: "helper", profile: "coding", tasks: [] },
              { id: "r1", name: "finder", profile: "research", tasks: [] }], projects: [], repos: [], speech: { enabled: false }, mcp_servers: {}, presets: {},
            images: [], vm_defaults: {}, setup: { steps: [], claude: "pasted" }, tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 } };
          Object.defineProperty(globalThis, "navigator", { value: { platform: "Linux" }, configurable: true });
          VIEWS.new.mount(new Node("main")); VIEWS.new.update(true);
          const P = VIEWS.new.p, out = [];
          out.push(P.role.attrs.maxlength, P.roleNote.attrs.maxlength, !!P.roleRow.hidden, P.who.hidden, P.whoLine.textContent);
          let body = null, went = null;
          api = async (m, path, b) => { body = b; return { id: "abcd1234" }; };
          loadState = async () => {}; go = (v) => { went = v; };
          P.inject = { get: async () => null, clear() {} };
          P.role.value = "Reviewer"; P.role.fire("input"); P.roleNote.value = "Reviews every PR."; P.roleNote.fire("input");
          await create();
          out.push(body.role, body.role_note, NEW.role, NEW.roleNote);
          NEW.profile = "research"; VIEWS.new.update(true);
          out.push(!!P.roleRow.hidden);
          await create();
          out.push("role" in body);
          P.who.fire("click");
          out.push(went);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [40, 200, False, False, "2 coding agents, 1 with a role", "Reviewer", "Reviews every PR.", "", "", True, False, "team"])

    def test_whos_who_lists_the_coding_agents_and_edits_their_roles(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          Object.assign(coder, { role: "Reviewer", role_note: "Reviews every PR.", pr: "https://github.com/me/app/pull/7" });
          STATE.agents_list.push({ id: "a4", name: "gone", profile: "coding", archived: true, tasks: [] });
          const main = new Node("main");
          VIEWS.team.mount(main); VIEWS.team.update();
          const list = VIEWS.team.p.list;
          const rows = list.kids.map((r) => [r.kids[0].textContent, all(r).filter((n) => n.tag === "input").map((n) => n.value), r.kids[2].textContent]);
          const before = list.redraws;
          VIEWS.team.update();
          const same = list.redraws === before;
          const note = all(list.kids[2]).filter((n) => n.tag === "input")[1];
          note.value = "Owns the event parser"; note.fire("change");
          await new Promise((r) => setTimeout(r));
          console.log(JSON.stringify([main.textContent.includes("Who's who"), rows, same, calls]));
        """)
        self.assertEqual(got[0], True)
        self.assertEqual([r[0] for r in got[1]], ["lonerNo project · Stopped", "coderLantern · Stopped", "helperLantern · Stopped"])  # no research or archived agents
        self.assertEqual([r[1] for r in got[1]], [["", ""], ["Reviewer", "Reviews every PR."], ["", ""]])
        self.assertEqual([r[2] for r in got[1]][0], "No PR yet")
        self.assertIn("#7", got[1][1][2])
        self.assertTrue(got[2])
        self.assertEqual(got[3], [["POST", "/api/agents/a2/organize", {"role_note": "Owns the event parser"}]])

    def test_a_new_agent_request_in_the_inbox_and_its_review_page(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          STATE.repos = ["me/app", "me/web"];
          const it = { kind: "new_agent", key: "newagent:a1:n1", id: "n1", agent: "a1", created: "", name: "reviewer", role: "Reviewer",
            role_note: "Reviews every PR.", why: "Nobody reviews the PRs.", repo: "me/web", for_project: "p1", instructions: "Review only." };
          const out = [itemTitle(it), itemSummary(it), buttons(inboxCard(it)), KIND.new_agent];
          Object.assign(INBOX, { items: [], loaded: true });
          VIEWS.review.p = { inner: el("div"), key: null };
          const parts = [el("div"), el("div"), el("h1"), el("div")];
          const acts = reviewNewAgent(it, parts);
          const page = el("div", {}, ...parts), fields = all(page).filter((n) => ["input", "select", "textarea"].includes(n.tag));
          out.push(fields.map((f) => [f.attrs["aria-label"], f.value]), page.textContent.includes("Nobody reviews the PRs."), acts.map((b) => b.textContent));
          fields[0].value = "pr-reviewer"; fields[3].value = ""; fields[4].value = "";
          acts[1].fire("click");
          await new Promise((r) => setTimeout(r));
          acts[0].fire("click");
          await new Promise((r) => setTimeout(r));
          STATE.role = "device";
          const dparts = [el("div"), el("div"), el("h1"), el("div")];
          out.push(buttons(inboxCard(it)), reviewNewAgent(it, dparts).map((n) => n.textContent),
            all(el("div", {}, ...dparts)).filter((n) => n.tag === "input").every((n) => n.disabled));
          console.log(JSON.stringify([out, calls]));
        """)
        self.assertEqual(got[0], ["coder asks for a new agent: Reviewer", "Nobody reviews the PRs.", ["Dismiss", "Review"], ["New agent", "lavender"],
                                  [["Name", "reviewer"], ["Role", "Reviewer"], ["What it does", "Reviews every PR."], ["Repository", "me/web"],
                                   ["Project", "p1"], ["Instructions", "Review only."]], True, ["Dismiss", "Create"],
                                  ["Review"], ["Decide it from your PC."], True])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/new-agents/n1/create", {"name": "pr-reviewer", "role": "Reviewer", "role_note": "Reviews every PR.",
                                                                                    "repo": None, "project": None, "instructions": "Review only."}],
                                  ["POST", "/api/agents/a1/new-agents/n1/dismiss", {}]])

    def test_handoffs_without_review_are_a_project_switch_for_the_owner(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const asked = [];
          confirmModal = async (title) => { asked.push(title); return true; }; toast = () => {};
          const handoffs = (q) => { UI.sec = "settings"; return el("div", {}, ...projectPage(q, members, {}, prs).slice(2)); };
          const card = (page) => all(page).find((n) => n.className === "card flush" || n.className === "card flush yolo-on" ? n.textContent.startsWith("Handoffs") : false);
          STATE.yolo_rounds = 3;
          const off = card(handoffs(p));
          const label = all(off).filter((n) => n.tag === "label")[1], b = all(label).find((n) => n.tag === "button");
          const out = [off.className, label.textContent, b.attrs["aria-checked"]];
          b.fire("click");
          await new Promise((r) => setTimeout(r));
          out.push(asked, calls.filter((c) => c[0] === "POST"));
          const paused = card(handoffs({ ...p, handoff_auto: true, handoff_paused: true, handoff_rounds: 3 }));
          out.push(paused.className, paused.textContent.includes("Paused after 3 rounds without review. New handoffs wait in the inbox until you message an agent here."));
          STATE.yolo_rounds = null;
          out.push(card(handoffs({ ...p, handoff_auto: true })).textContent.includes("There's no round limit in Settings"));
          const parts = projectReadParts({ ...p, handoff_auto: true });
          STATE.role = "device";
          const ro = el("div", {}, ...projectPageReadOnly({ ...p, handoff_auto: true }, members, prs));
          out.push(el("div", {}, ...parts.handoffs.body).textContent, all(card(ro)).some((n) => n.attrs?.role === "switch"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], "card flush")
        self.assertEqual(got[1], "Agents here may hand work to each other without my review"
                                 "Only between coding agents in this project. Their files are still checked, and after 3 rounds in a row the next handoff waits for you.")
        self.assertEqual(got[2], "false")
        self.assertEqual(got[3], ["Let agents here hand work to each other?"])
        self.assertEqual(got[4], [["POST", "/api/projects/p1", {"handoff_auto": True}]])
        self.assertEqual(got[5:8], ["card flush yolo-on", True, True])
        self.assertEqual(got[8:], ["Kept to themselvesOffWithout my reviewOnWorker agents without my reviewOff", False])

    def test_keeping_a_projects_agents_to_themselves_is_a_switch_above_the_other(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const asked = [];
          confirmModal = async (title) => { asked.push(title); return true; }; toast = () => {};
          const handoffs = (q) => { UI.sec = "settings"; return el("div", {}, ...projectPage(q, members, {}, prs).slice(2)); };
          const card = (page) => all(page).find((n) => n.className === "card flush" || n.className === "card flush yolo-on" ? n.textContent.startsWith("Handoffs") : false);
          const labels = all(card(handoffs({ ...p, agents_private: true }))).filter((n) => n.tag === "label");
          const b = all(labels[0]).find((n) => n.tag === "button");
          const out = [labels.map((n) => n.textContent), b.attrs["aria-checked"]];
          b.fire("click");
          await new Promise((r) => setTimeout(r));
          out.push(b.attrs["aria-checked"], asked, calls.filter((c) => c[0] === "POST"));
          STATE.role = "device";
          const ro = card(el("div", {}, ...projectPageReadOnly({ ...p, agents_private: true }, members, prs)));
          out.push(ro.textContent, all(ro).some((n) => n.attrs?.role === "switch"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0][0], "Keep this project's agents to themselves"
                                    "Agents here only know, and can only hand work to, the other agents in this project.")
        self.assertTrue(got[0][1].startswith("Agents here may hand work to each other without my review"))
        self.assertEqual(got[1:5], ["true", "false", [], [["POST", "/api/projects/p1", {"agents_private": False}]]])
        self.assertEqual(got[5:], ["HandoffsKept to themselvesOnWithout my reviewOffWorker agents without my reviewOff", False])

    def test_worker_agents_are_a_third_project_switch_for_the_owner(self):
        got = self.run_js(self.PROJECT_PRELUDE + """
          const asked = [];
          confirmModal = async (title) => { asked.push(title); return true; }; toast = () => {};
          const handoffs = (q) => { UI.sec = "settings"; return el("div", {}, ...projectPage(q, members, {}, prs).slice(2)); };
          const card = (page) => all(page).find((n) => n.className === "card flush" || n.className === "card flush yolo-on" ? n.textContent.startsWith("Handoffs") : false);
          STATE.workers_max = 3;
          const off = card(handoffs(p));
          const label = all(off).filter((n) => n.tag === "label")[2], b = all(label).find((n) => n.tag === "button");
          const out = [off.className, label.textContent, b.attrs["aria-checked"]];
          b.fire("click");
          await new Promise((r) => setTimeout(r));
          out.push(asked, calls.filter((c) => c[0] === "POST"), card(handoffs({ ...p, workers_auto: true })).className);
          STATE.role = "device";
          const ro = card(el("div", {}, ...projectPageReadOnly({ ...p, workers_auto: true }, members, prs)));
          out.push(ro.className, ro.textContent.endsWith("Worker agents without my reviewOn"), all(ro).some((n) => n.attrs?.role === "switch"));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], "card flush")
        self.assertEqual(got[1], "Agents here may start worker agents for one job"
                                 "A worker is a new agent in this project with its defaults, which reports back and is then archived. "
                                 "At most 3 workers run at once, and each counts as a round.")
        self.assertEqual(got[2], "false")
        self.assertEqual(got[3], ["Let agents here start worker agents?"])
        self.assertEqual(got[4], [["POST", "/api/projects/p1", {"workers_auto": True}]])
        self.assertEqual(got[5:], ["card flush yolo-on", "card flush yolo-on", True, False])

    def test_a_worker_request_in_the_inbox_its_review_page_and_the_research_tab(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const files = [{ path: "notes.txt", size: 2048 }];
          const it = { kind: "worker", key: "worker:a1:w1", id: "w1", agent: "a1", created: "", name: "tester", role: "Tester", why: "The parser needs a fuzz run.",
            repo: "me/app", job: "Fuzz the parser.", files, for_project: "p1", wait: "3 workers already running", project: "p1" };
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return m === "GET" ? { files: [{ path: "notes.txt", content: "1. ship it" }] } : {}; };
          const out = [itemTitle(it), itemSummary(it), buttons(inboxCard(it)), KIND.worker];
          Object.assign(INBOX, { items: [], loaded: true });
          VIEWS.review.p = { inner: el("div"), key: null };
          const parts = [el("div"), el("div"), el("h1"), el("div")];
          const acts = reviewWorker(it, parts);
          await new Promise((r) => setTimeout(r));
          const page = el("div", {}, ...parts);
          out.push(["Fuzz the parser.", "The parser needs a fuzz run.", "Lantern", "me/app", "notes.txt (2 KB)", "1. ship it",
            "It waits because 3 workers already running."].map((t) => page.textContent.includes(t)), acts.map((b) => b.textContent));
          acts[1].fire("click");
          await new Promise((r) => setTimeout(r));
          acts[0].fire("click");
          await new Promise((r) => setTimeout(r));
          const row = (w) => { const r = workerRow(coder, { id: "w1", name: "tester-w1", why: "x", job: "y", files: [], created: "", ...w });
            return [all(r).find((x) => x.className.startsWith("tag ")).textContent, buttons(r)]; };
          out.push(row({ state: "waiting" }), row({ state: "running" }), row({ state: "replied" }), row({ state: "ended" }));
          STATE.role = "device";
          out.push(buttons(inboxCard(it)), reviewWorker(it, [el("div"), el("div"), el("h1"), el("div")]).map((n) => n.textContent));
          console.log(JSON.stringify([out, calls.filter((c) => c[0] === "POST")]));
        """)
        self.assertEqual(got[0][:4], ["coder wants a worker agent: Tester", "Waits because 3 workers already running. The parser needs a fuzz run.",
                                      ["Dismiss", "Review", "Approve"], ["Worker", "lavender"]])
        self.assertEqual(got[0][4], [True] * 7)
        self.assertEqual(got[0][5], ["Dismiss", "Approve"])
        self.assertEqual(got[0][6:10], [["waiting", ["Review"]], ["running", []], ["replied", []], ["ended", []]])
        self.assertEqual(got[0][10:], [["Review"], ["Decide it from your PC."]])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/workers/w1/approve", {}], ["POST", "/api/agents/a1/workers/w1/dismiss", {}]])

    def test_a_worker_has_a_tag_under_its_project_and_its_role_chip_elsewhere(self):
        got = self.run_js(self.SIDEBAR_STATE + """
          STATE.agents_list.push(ag("a10", "tester-w1", "idle", { project: "p1", role: "Worker", worker: { for: "a1", state: "running" } }),
            ag("a11", "fixer-w2", "waiting", { project: "p1", role: "Worker", worker: { for: "a1", state: "running" } }));
          UI.openGroups.add("p:p1");
          renderSidebar();
          const tag = find(box.kids.find((k) => k.className.includes("member") && k.textContent.includes("tester-w1")), "sb-wtag");
          console.log(JSON.stringify([rows().filter((r) => r.includes("-w")), tag.attrs.title]));
        """)
        self.assertEqual(got[0], ["row:fixer-w2@Worker", "row:tester-w1@worker member", "row:fixer-w2@worker member"])
        self.assertEqual(got[1], "Worker for asker")

    def test_a_handoff_sent_without_review_is_a_record_not_a_wait(self):
        got = self.run_js(self.BACKLOG_PRELUDE + """
          const files = [{ path: "report.md", size: 2048 }, { path: "notes/todo.txt", size: 11 }];
          const it = { kind: "handoff", key: "hand:a1:h1", id: "h1", agent: "a1", created: "", to: "a2", reply_to: null, project: "p1",
            why: "It owns the parser.", message: "Check it.", reply: true, files, done: true, sent: "" };
          globalThis.api = async (m, u, b) => { calls.push([m, u, b]); return m === "GET" ? { files: [{ path: "report.md", content: "# Report" }] } : {}; };
          const card = inboxCard(it);
          const out = [itemTitle(it), all(card).find((n) => n.className.startsWith("tag ")).textContent, buttons(card)];
          INBOX.items = [it];
          out.push(waitItems(STATE.agents_list[0]).length);
          const told = [];
          globalThis.notify = (...a) => told.push(a); globalThis.notePrefs = () => ({ on: true, needs: true }); globalThis.watching = () => false;
          NOTE.inbox = new Set();
          checkInboxNotify();
          out.push(told.length);
          Object.assign(INBOX, { loaded: true });
          VIEWS.review.p = { inner: el("div"), key: null };
          const parts = [el("div"), el("div"), el("h1"), el("div")];
          const acts = reviewHandoff(it, parts);
          const page = el("div", {}, ...parts);
          out.push(all(page).some((x) => x.tag === "select"), page.textContent.includes("without your review, because Lantern lets its agents hand work to each other"),
            acts.map((b) => b.textContent));
          acts[0].fire("click");
          await new Promise((r) => setTimeout(r));
          const row = (h) => all(handoffRow(STATE.agents_list[0], { id: "h1", kind: "send", to: "a2", why: "x", files, created: "", ...h })).find((x) => x.className.startsWith("tag ")).textContent;
          out.push(row({ state: "sent", auto: true }), row({ state: "sent" }), row({ state: "replied", auto: true }));
          console.log(JSON.stringify([out, calls.filter((c) => c[0] === "POST")]));
        """)
        self.assertEqual(got[0], ["coder sent 2 files to helper", "Sent without review", ["Dismiss", "View"], 0, 0, False, True, ["Dismiss"],
                                  "sent (no review)", "sent", "replied"])
        self.assertEqual(got[1], [["POST", "/api/agents/a1/handoffs/h1/dismiss", {}]])

    def test_save_settings_keeps_the_themes_appearance_saved(self):
        # Save settings sends the whole config: what the Appearance tab saved goes with it, without the panel's own themes
        got = self.run_js("""
          STATE = { appearance: { theme: "0123abcd", themes: { classic: { name: "Classic", colors: {}, font: "geist", mono: "geist-mono", builtin: true },
            "0123abcd": { name: "Night shift", colors: { "--bg": "#101418" }, font: "4567cdef", mono: "geist-mono", size: 110, mono_size: 100, builtin: false } } } };
          console.log(JSON.stringify(savedAppearance()));
        """)
        self.assertEqual(got, {"theme": "0123abcd", "themes": {"0123abcd": {"name": "Night shift", "colors": {"--bg": "#101418"},
                                                                            "font": "4567cdef", "mono": "geist-mono", "size": 110,
                                                                            "mono_size": 100}}})

    def test_the_state_poll_says_when_you_typed_and_only_the_owner_sends_a_time_zone(self):
        got = self.run_js("""
          const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
          STATE = null;
          const first = statePath();
          STATE = { role: "device" };
          const device = statePath();
          noteTyping();
          const typed = statePath();
          STATE = { role: "owner" };
          const owner = new URLSearchParams(statePath().split("?")[1]);
          TYPED_AT = Date.now() - 3 * 60 * 1000 - 1;
          const later = new URLSearchParams(statePath().split("?")[1]);
          console.log(JSON.stringify([first, device, typed, owner.get("tz") === tz, owner.get("typing"), later.get("typing"), later.has("tz")]));
        """)
        self.assertEqual(got, ["/api/state", "/api/state", "/api/state?typing=1", True, "1", None, True])

    def test_typing_in_a_message_box_counts(self):
        got = self.run_js("""
          const before = TYPED_AT;
          const a = { id: "a1", name: "x", state: "ready", running: true, mode: "persistent", queue: [], mcp: [], tasks: [] };
          STATE = { agents_list: [a], speech: { enabled: false }, mcp_servers: {} };
          UI.agentId = "a1"; AV = { id: "a1" };
          composer(a);
          AV.c.ta.fire("input");
          const chat = TYPED_AT > 0;
          TYPED_AT = 0; NEW.text = "";
          VIEWS.new.mount(new Node("div"));
          VIEWS.new.p.ta.fire("input");
          console.log(JSON.stringify([before, chat, TYPED_AT > 0]));
        """)
        self.assertEqual(got, [0, True, True])

    def test_the_time_zone_switch_renders_and_saves(self):
        from cilly import config as C
        got = self.run_js("""
          const calls = [], cfg = %s;
          STATE = { role: "owner", tools: {}, host: { cmds: {} }, service: {}, build: {}, images: [], presets: {}, recipes: {}, base_image: "",
            appearance: { theme: "classic", themes: {} }, agents_list: [], projects: [] };
          appearanceSection = () => ({ node: new Node("div"), render() {} }); imagesSection = () => new Node("div");  // not what this checks
          api = async (m, path, body) => { calls.push([m, path, body]);
            return path === "/api/settings" ? { config: JSON.parse(JSON.stringify(cfg)), secrets: {}, secret_times: {}, tokens: {} } : { devices: [], pending: [] }; };
          VIEWS.settings.mount(new Node("div"));
          await new Promise((r) => setTimeout(r, 10));
          const P = VIEWS.settings.p, off = P.shareTz.classList.contains("on");
          P.shareTz.classList.contains = () => true;  // the fake DOM's classList keeps no state: as after a click
          VIEWS.settings.markDirty();
          const dirty = P.dirtyTabs.has("host");
          await VIEWS.settings.save();
          const put = calls.find(([m]) => m === "PUT");
          console.log(JSON.stringify([P.panels.host.textContent.includes("Tell agents my time zone"), off, dirty, put[2].config.owner]));
        """ % json.dumps(C.DEFAULT_CONFIG))
        self.assertEqual(got, [True, False, True, {"share_timezone": True}])

    def test_phone_settings_list_summaries(self):
        got = self.run_js("""
          STATE = { role: "owner", base_image: "b1", policy_version: 14, agents_list: [], images: [{ name: "b1", preset: "full", toolchains: ["java"] }], presets: { full: { label: "Everything" } },
            appearance: { theme: "0123abcd", themes: { classic: { name: "Classic" }, "0123abcd": { name: "Night shift" } } } };
          const c = { tokens: { bot: { repos: ["me/a", "me/b"] }, other: { repos: ["me/a"] } }, egress: { allow: Array(12).fill("x") },
            vm: { max_cpus: 8, max_memory_mb: 16384 }, speech: { enabled: true, whisper_url: "http://gpu-box.local:8080" }, agents: {} };
          const s = settingsSummaries(c, { "agent:claude:X": "missing", "token:bot": "pasted" });
          const off = settingsSummaries({ ...c, speech: { enabled: false, whisper_url: "" }, vm: { max_cpus: 4, max_memory_mb: 6144 } }, { "token:bot": "command (not loaded yet)" });
          console.log(JSON.stringify([s, [off.secrets, off.missing, off.vm, off.speech]]));
        """)
        self.assertEqual(got[0], {"missing": 1, "secrets": "1 missing", "github": "2 repos", "network": "12 hosts", "models": "None", "images": "Everything",
                                  "vm": "8 vCPU, 16 GiB", "notifications": "Off", "speech": "gpu-box", "policy": "v14", "host": "Ready",
                                  "appearance": "Night shift"})
        self.assertEqual(got[1], ["1 locked", 0, "4 vCPU, 6 GiB", "Off"])


    def test_a_paired_device_sees_itself_as_a_card(self):
        got = self.run_js("""
          const now = Date.now() / 1000;
          STATE = { role: "device", device: { id: "d1", name: "Pixel 8", created: now - 7200, last_seen: now - 900 }, tools: {}, build: {}, agents_list: [] };
          CONN.at = Date.now();
          const main = new Node("div");
          const find = (n, cls) => n instanceof Node ? (n.className.split(" ").includes(cls) ? n : n.kids.map((k) => find(k, cls)).find(Boolean)) : undefined;
          VIEWS.more.mount(main); VIEWS.more.update();
          const card = find(main, "dev-card"), forget = find(main, "err-out");
          const ok = [find(card, "title").textContent, [...card.querySelectorAll(".dev-kv")].map((r) => r.kids.map((k) => k.textContent)).slice(0, 2),
            find(card, "conn").textContent, find(card, "dot").className];
          CONN.ok = false; VIEWS.more.update();
          const down = [find(main, "conn").textContent, find(main, "dot").className];
          console.log(JSON.stringify([ok, down, forget.textContent, forget.className, main.textContent.includes("Notify me in this browser")]));
        """)
        self.assertEqual(got, [["Pixel 8", [["Paired", "2 h ago"], ["Last seen", "Just now"]], "Connected", "dot s-ready"],
                               ["Can't reach cilly", "dot s-failed"], "Forget this device", "btn err-out wide", True])

    def test_settings_shows_this_browser_and_each_paired_device_as_a_card(self):
        got = self.run_js("""
          const now = Date.now() / 1000;
          globalThis.setTimeout = () => 0;
          api = async () => ({ devices: [{ id: "d1", name: "Pixel", created: now - 7200, last_seen: now - 600 }], pending: [] });
          STATE = { role: "owner", agents_list: [] };
          const box = pairedSection();
          await refreshPaired();
          const cards = box.querySelectorAll(".dev-card").map((c) => [find(c, "title").textContent,
            c.querySelectorAll(".dev-kv").map((r) => r.kids[0].textContent), find(c, "dev-foot")?.textContent || ""]);
          console.log(JSON.stringify([cards, find(box, "pair-help").textContent.startsWith("Pair a new device")]));
        """)
        self.assertEqual(got, [[["This browser", ["Signed in", "Can use"], ""], ["Pixel", ["Paired", "Last seen"], "Revoke"]], True])

    def run_settings(self, body: str, phone: bool = False, edit: str = ""):
        """Settings mounted on the default config, after `edit` changed it, then `body` with P."""
        from cilly import config as C
        return self.run_js("""
          const DEFAULTS = %s, cfg = JSON.parse(JSON.stringify(DEFAULTS));
          %s;
          window.matchMedia = () => ({ matches: %s });
          STATE = { role: "owner", tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, host: { cmds: {} }, service: {}, build: {}, images: [], presets: {}, recipes: {},
            base_image: "b1", agents_list: [], projects: [], can_save_secrets: true, setup: { done: true }, policy_version: 1,
            appearance: { theme: "classic", themes: { classic: { name: "Classic", builtin: true, colors: {} }, night: { name: "Night", colors: {} } }, fonts: [],
              builtin_fonts: { geist: { name: "Geist", family: "Geist" } } } };
          loadState = async () => {};
          api = async (m, path) => (path === "/api/settings" ? { config: JSON.parse(JSON.stringify(cfg)), defaults: DEFAULTS, secret_times: {}, tokens: {},
            secrets: { "agent:claude:CLAUDE_CODE_OAUTH_TOKEN": "missing" } } : { devices: [], pending: [], servers: {} });
          VIEWS.settings.mount(new Node("main"));
          await new Promise((r) => setTimeout(r, 10));
          const P = VIEWS.settings.p;
          const type = (q) => { P.search.value = q; P.search.fire("input"); };
          const rail = () => P.tabs.kids.map((k) => k.className === "set-group" ? "# " + k.textContent : k.kids[0].textContent);
        """ % (json.dumps(C.DEFAULT_CONFIG), edit, "true" if phone else "false") + body)

    def test_settings_search_lists_every_tabs_rows_from_the_panels(self):
        got = self.run_settings("""
          const rows = settingsIndex();
          console.log(JSON.stringify([[...new Set(rows.map((r) => r.tab))], rows.map((r) => r.tab + "/" + r.label),
            rows.find((r) => r.label === "YOLO round limit").text.includes("For agents in YOLO mode"), rows.every((r) => r.node.setting.label === r.label)]));
        """)
        self.assertEqual(got[0], ["secrets", "github", "models", "network", "images", "vm", "host", "schedules", "speech", "devices", "notifications",
                                  "appearance", "advanced"])
        for label in ["secrets/CLAUDE_CODE_OAUTH_TOKEN", "github/Branch names", "network/Never reach", "network/Routes", "vm/Default memory (MiB)", "vm/Inject limit (GB)",
                      "host/Tell agents my time zone", "speech/whisper-server", "appearance/Fonts", "advanced/Full configuration"]:
            self.assertIn(label, got[1])
        self.assertEqual(got[2:], [True, True])  # a row's help text counts, its tip too

    def test_settings_search_keeps_the_tabs_and_rows_that_match(self):
        got = self.run_settings("""
          const shown = (tab) => settingsIndex().filter((r) => r.tab === tab && !r.node.hidden).map((r) => r.label);
          VIEWS.settings.showTab("vm");
          const out = [];
          type("PROXY");  // VM limits has none: the first tab that does opens
          out.push([rail(), UI.settingsTab, shown("network"), P.panels.vm.hidden, P.panels.network.hidden]);
          type("default memory");  // every word, anywhere in the row
          out.push([rail(), shown("vm")]);
          type("vm");  // the tab's name matches all of its rows; VM limits stays open
          out.push([UI.settingsTab, shown("vm").length]);
          type("zzz");
          out.push(rail());
          const esc = P.search.fire("keydown", { key: "Escape" });
          out.push([P.search.value, rail().length, settingsIndex().every((r) => !r.node.hidden), esc.prevented, esc.stopped, UI.settingsTab]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], [["# Network and VMs", "Network"], "network", ["Routes", "Tokens"], True, False])
        self.assertEqual(got[1], [["# Network and VMs", "VM limits"], ["Default memory (MiB)"]])
        self.assertEqual(got[2][0], "vm")
        self.assertEqual(got[2][1], 9)  # the VM limits rows, Inject limit among them
        self.assertEqual(got[3], ["No settings match."])
        self.assertEqual(got[4], ["", 15, True, True, True, "vm"])

    def test_slash_opens_settings_search_but_not_while_you_type(self):
        got = self.run_settings("""
          let focused = 0;
          P.search.focus = () => { focused++; };
          const press = () => { const e = { key: "/", code: "Slash", altKey: false, shiftKey: false, ctrlKey: false, metaKey: false, prevented: false, preventDefault() { e.prevented = true; } };
            for (const f of document.ls.keydown) f(e); return [focused, e.prevented]; };
          UI.view = "settings";
          const out = [press()];
          const field = new Node("input"); field.tagName = "INPUT"; field.type = "text";
          document.activeElement = field; out.push(press());
          const box = new Node("textarea"); box.tagName = "TEXTAREA";
          document.activeElement = box; out.push(press());
          const sw = new Node("input"); sw.tagName = "INPUT"; sw.type = "checkbox";
          document.activeElement = sw; out.push(press());
          document.activeElement = null; UI.view = "agent"; out.push(press());
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[1, True], [1, False], [1, False], [2, True], [2, False]])

    def test_settings_rail_marks_what_needs_you_and_what_changed_from_the_default(self):
        got = self.run_settings("""
          const dots = () => Object.fromEntries(P.tabs.kids.filter((k) => k.className.startsWith("set-item"))
            .map((k) => [k.kids[0].textContent, k.kids.slice(1).map((d) => d.className + ": " + d.attrs.title)]).filter(([, d]) => d.length));
          const out = [dots(), P.rail.textContent.includes("Needs your attention"), P.rail.textContent.includes("Changed from the default")];
          P.spUrl.value = "http://gpu-box:8080";
          VIEWS.settings.markDirty();
          STATE.tools = { qemu: 1, "qemu-img": 1, bwrap: 1 };  // no /dev/kvm
          STATE.appearance.theme = "night";
          VIEWS.settings.update();
          out.push(dots());
          console.log(JSON.stringify(out));
        """, edit='cfg.vm.cpus = 2; cfg.egress.allow.push("example.com")')
        self.assertEqual(got[0], {"Secrets": ["tab-dot: A secret is missing"], "Network": ["tab-dot changed: Changed from the default"],
                                  "VM limits": ["tab-dot changed: Changed from the default"]})
        self.assertEqual(got[1:3], [True, True])
        self.assertEqual(got[3], {"Secrets": ["tab-dot: A secret is missing"], "Network": ["tab-dot changed: Changed from the default"],
                                  "VM limits": ["tab-dot changed: Changed from the default"], "This PC": ["tab-dot: Something this PC needs is missing"],
                                  "Speech to text": ["tab-dot: Unsaved changes"], "Appearance": ["tab-dot changed: Changed from the default"]})

    def test_phone_settings_search_lists_rows_under_their_screen_and_opens_one(self):
        got = self.run_settings("""
          P.body.parentElement = {};
          const texts = (cls) => P.found.kids.filter((k) => k.className === cls).map((k) => k.textContent);
          const out = [[texts("m-group"), P.found.kids[3].kids[0].kids[0].kids.map((k) => k.className || k.textContent)]];  // Network, with its dot
          type("proxy");
          const list = P.found.kids[1].kids;
          out.push([texts("m-group"), list.map((b) => b.textContent)]);
          const routes = settingsIndex().find((r) => r.label === "Routes"), scrolled = [];
          routes.node.firstElementChild.scrollIntoView = (o) => scrolled.push(o);
          list[0].fire("click");
          out.push([UI.sec, P.body.kids.includes(P.panels.network), scrolled]);
          VIEWS.settings.open(null);
          out.push([P.search.value, texts("m-group")]);
          console.log(JSON.stringify(out));
        """, phone=True, edit='cfg.egress.allow.push("example.com")')
        self.assertEqual(got[0], [["Accounts", "Network and VMs", "Panel"], ["Network", "tab-dot changed"]])
        self.assertEqual(got[1], [["Network"], ["Routes›", "Tokens›"]])
        self.assertEqual(got[2], ["network", True, [{"block": "center"}]])
        self.assertEqual(got[3], ["proxy", ["Network"]])

    SECRETS_JS = """
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          const byClass = (n, cls) => all(n).filter((k) => k.className?.split(" ").includes(cls));
          const now = Math.floor(Date.now() / 1000);
          P.secrets = { "token:bot": "pasted", "panel_token": "missing", "mcp:PIXELLAB_API_KEY": "missing", "agent:claude:CLAUDE_CODE_OAUTH_TOKEN": "command (not loaded yet)",
            "research:CLAUDE_CODE_OAUTH_TOKEN": "saved on this PC", "model-ssh:rented": "pasted" };
          P.times = { "token:bot": { pasted: now - 480 }, "research:CLAUDE_CODE_OAUTH_TOKEN": { saved: now - 7200 }, "model-ssh:rented": { pasted: now - 30 } };
          P.c.tokens.bot.repos = ["me/app"];
          STATE.agents_list = [{ name: "coder", repo: "me/app", agent: "claude", mcp: ["pixellab"] }, { name: "r", profile: "research" }];
          STATE.mcp_servers = { pixellab: { secrets: ["PIXELLAB_API_KEY"] } };
          renderSecrets();
          const rows = () => all(P.secretsBox).filter((n) => n.tag === "tr" && n.setting);
          const chips = () => byClass(P.secretsBox, "chip").map((c) => c.kids.map((k) => k.textContent).join(" ") + (c.className.includes(" on") ? " (on)" : ""));
        """

    def test_secrets_table_lists_missing_first_then_by_kind_with_its_columns(self):
        got = self.run_settings(self.SECRETS_JS + """
          console.log(JSON.stringify([rows().map((r) => r.kids.slice(0, 4).map((td) => td.textContent)),
            all(P.secretsBox).filter((n) => n.tag === "th").map((th) => th.textContent || th.attrs["aria-label"]), byClass(P.secretsBox, "sec-card").length]));
        """)
        self.assertEqual(got[0], [
            ["PIXELLAB_API_KEYMCP server key", "MCP key", "Missing", "coder"],
            ["CLAUDE_CODE_OAUTH_TOKENClaude Code in coding agents", "Claude login", "LockedFrom a command, not read yet", "coder"],
            ["CLAUDE_CODE_OAUTH_TOKENResearch agents", "Claude login", "SetSaved on this PC 2 h ago", "r"],
            ["GH_TOKENGitHub token “bot”", "GitHub token", "SetPasted 8 min ago, kept in memory", "coder"],
            ["SSH key for rentedMade by cilly for its tunnel. The public key is under Local models", "SSH key", "SetPasted just now, kept in memory", "No agent yet"],
            ["Panel GitHub tokenOptional. Public repositories work without it", "Panel", "Not set", "Pull requests page"]])
        self.assertEqual(got[1:], [["Name", "For", "State", "Used by", "Actions"], 0])  # a table on the PC, no cards

    def test_secrets_state_chips_and_the_missing_strip(self):
        got = self.run_settings(self.SECRETS_JS + """
          const strips = byClass(P.secretsBox, "sec-strip").map((x) => x.textContent);
          console.log(JSON.stringify([byClass(P.secretsBox, "sec-chip").map((c) => c.textContent + " " + c.className.split(" ").pop()), strips,
            rows().map((r) => r.className)]));
        """)
        self.assertEqual(got[0], ["Missing err", "Locked warn", "Set ok", "Set ok", "Set ok", "Not set sec-chip"])
        self.assertEqual(got[1], ["1 missing: PIXELLAB_API_KEY. Agents that need it ask for it.Set value", "1 locked until an agent needs it.Unlock now"])
        self.assertEqual(got[2], ["missing", "", "", "", "", ""])

    def test_secrets_filter_chips_count_and_filter_the_rows(self):
        got = self.run_settings(self.SECRETS_JS + """
          const out = [chips()];
          const click = (label) => byClass(P.secretsBox, "chip").find((c) => c.kids[0].textContent === label).fire("click");
          click("GitHub");
          out.push([chips().filter((c) => c.endsWith("(on)")), rows().map((r) => r.setting.label)]);
          click("Missing");
          out.push(rows().map((r) => r.setting.label));
          type("token");  // a search looks through every secret again
          out.push([P.secFilter, rows().length, rows().filter((r) => !r.hidden).map((r) => r.setting.label)]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], ["All 6 (on)", "Missing 1", "Claude 2", "GitHub 1", "MCP 1", "SSH 1", "Panel 1"])  # kinds with none get no chip
        self.assertEqual(got[1], [["GitHub 1 (on)"], ["GH_TOKEN"]])
        self.assertEqual(got[2], ["PIXELLAB_API_KEY"])
        self.assertEqual(got[3], ["all", 6, ["CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "Panel GitHub token"]])

    def test_secrets_actions_set_replace_and_forget_behind_a_confirm(self):
        got = self.run_settings(self.SECRETS_JS + """
          const popped = [], asked = [], calls = [];
          openPop = (anchor, node) => popped.push(node); closePop = () => {};
          confirmModal = async (title, body, action, danger) => { asked.push([title, action, danger]); return true; };
          api = async (m, path, body) => { calls.push([m, path, body]); return path === "/api/settings" ? { secrets: P.secrets, secret_times: P.times } : {}; };
          const acts = rows().map((r) => [r.setting.label, all(r.kids[4]).filter((n) => n.tag === "button").map((b) => b.attrs["aria-label"] || b.textContent)]);
          const gh = rows().find((r) => r.setting.label === "GH_TOKEN"), editRow = () => gh.parent.kids[gh.parent.kids.indexOf(gh) + 1];
          all(gh).find((n) => n.textContent === "Replace" && n.tag === "button").fire("click");
          const input = all(editRow()).find((n) => n.tag === "input");
          const opened = [editRow().hidden, input.attrs.type, input.attrs["aria-label"]];
          all(editRow()).find((n) => n.textContent === "Cancel").fire("click");
          opened.push(editRow().hidden);
          all(gh).find((n) => n.attrs["aria-label"] === "More for GH_TOKEN").fire("click");
          const menu = all(popped[0]).filter((n) => n.tag === "button").map((b) => b.textContent);
          all(popped[0]).find((n) => n.tag === "button" && n.textContent === "Forget").fire("click");
          await new Promise((r) => setTimeout(r, 10));
          console.log(JSON.stringify([acts, opened, menu, asked, calls.filter((c) => c[0] === "POST")]));
        """)
        self.assertEqual(got[0], [["PIXELLAB_API_KEY", ["Set value"]], ["CLAUDE_CODE_OAUTH_TOKEN", ["More for CLAUDE_CODE_OAUTH_TOKEN"]],  # from a command: nothing to paste
                                  ["CLAUDE_CODE_OAUTH_TOKEN", ["Replace", "More for CLAUDE_CODE_OAUTH_TOKEN"]], ["GH_TOKEN", ["Replace", "More for GH_TOKEN"]],
                                  ["SSH key for rented", ["Replace", "More for SSH key for rented"]], ["Panel GitHub token", ["Set value"]]])
        self.assertEqual(got[1], [False, "password", "Value for GH_TOKEN", True])
        self.assertEqual(got[2], ["Forget"])
        self.assertEqual(got[3], [["Forget GH_TOKEN?", "Forget", True]])
        self.assertEqual(got[4], [["POST", "/api/secrets", {"key": "token:bot", "forget": True}]])

    def test_the_missing_strip_opens_the_missing_secret_even_under_another_filter(self):
        got = self.run_settings(self.SECRETS_JS + """
          byClass(P.secretsBox, "chip").find((c) => c.kids[0].textContent === "GitHub").fire("click");
          byClass(P.secretsBox, "sec-strip")[0].kids.at(-1).fire("click");
          const row = rows()[0], edit = row.parent.kids[1];
          console.log(JSON.stringify([P.secFilter, row.setting.label, edit.hidden, all(edit).some((n) => n.attrs["aria-label"] === "Value for PIXELLAB_API_KEY")]));
        """)
        self.assertEqual(got, ["missing", "PIXELLAB_API_KEY", False, True])

    def test_secrets_on_a_phone_are_cards_under_their_kind(self):
        got = self.run_settings(self.SECRETS_JS + """
          P.body.parentElement = {};
          VIEWS.settings.open("secrets");
          const groups = byClass(P.secretsBox, "sec-group").map((g) => [byClass(g, "section-title")[0].textContent,
            byClass(g, "sec-card").map((c) => [c.setting.label, byClass(c, "sec-chip")[0].textContent,
              all(c).filter((n) => n.tag === "button").map((b) => b.attrs["aria-label"] || b.textContent).join(", ")])]);
          console.log(JSON.stringify([groups, rows().length, byClass(P.secretsBox, "chip").length, settingsIndex().filter((r) => r.tab === "secrets").map((r) => r.label)]));
        """, phone=True)
        self.assertEqual(got[0], [["Claude logins", [["CLAUDE_CODE_OAUTH_TOKEN", "Locked", "More for CLAUDE_CODE_OAUTH_TOKEN"],
                                                     ["CLAUDE_CODE_OAUTH_TOKEN", "Set", "Replace, More for CLAUDE_CODE_OAUTH_TOKEN"]]],
                                  ["GitHub tokens", [["GH_TOKEN", "Set", "Replace, More for GH_TOKEN"]]],
                                  ["MCP server keys", [["PIXELLAB_API_KEY", "Missing", "Set value"]]],
                                  ["SSH keys", [["SSH key for rented", "Set", "Replace, More for SSH key for rented"]]],
                                  ["Panel", [["Panel GitHub token", "Not set", "Set value"]]]])
        self.assertEqual(got[1:3], [0, 0])  # no table and no filter chips
        self.assertEqual(got[3], ["CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "PIXELLAB_API_KEY", "SSH key for rented", "Panel GitHub token",
                                  "Save on this PC"])  # Search settings finds the cards

    def test_secrets_turn_into_cards_on_a_narrow_window(self):
        got = self.run_settings(self.SECRETS_JS + """
          const before = [rows().length, byClass(P.secretsBox, "sec-card").length];
          window.matchMedia = (q) => ({ matches: q === "(max-width: 899px)" });  // under 900 px, but not a phone
          VIEWS.settings.update();
          console.log(JSON.stringify([before, rows().length, byClass(P.secretsBox, "sec-card").length, P.phone]));
        """)
        self.assertEqual(got, [[6, 0], 0, 6, False])

    def test_settings_search_lists_and_filters_the_secrets_rows(self):
        got = self.run_settings(self.SECRETS_JS + """
          const out = [settingsIndex().filter((r) => r.tab === "secrets").map((r) => r.label)];
          type("gh_token");
          out.push([rows().filter((r) => !r.hidden).map((r) => r.setting.label), rail()]);
          type("github token");  // what a secret is for counts too
          out.push(rows().filter((r) => !r.hidden).map((r) => r.setting.label));
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], ["PIXELLAB_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "SSH key for rented", "Panel GitHub token",
                                  "Save on this PC"])
        self.assertEqual(got[1], [["GH_TOKEN"], ["# Accounts", "Secrets"]])
        self.assertEqual(got[2], ["GH_TOKEN", "Panel GitHub token"])

    def test_settings_save_bar_shows_only_with_unsaved_changes_and_discard_reverts(self):
        got = self.run_settings("""
          const bar = P.saveNote, out = [[bar.hidden, bar.parent.className]];
          P.network.allow.value += "\\nexample.org";
          VIEWS.settings.markDirty();
          out.push([bar.hidden, bar.kids.map((k) => [k.className, k.textContent])]);
          bar.kids[1].fire("click");  // Discard
          await new Promise((r) => setTimeout(r, 10));
          out.push([bar.hidden, P.network.allow.value.includes("example.org"), [...P.dirtyTabs]]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got[0], [True, "set-main"])  # under the open tab, not the rail
        self.assertEqual(got[1], [False, [["warn small grow", "Unsaved changes in Network"], ["link", "Discard"], ["btn primary", "Save settings"]]])
        self.assertEqual(got[2], [True, False, []])

    def test_settings_tabs_have_a_title_a_help_line_and_titled_cards(self):
        got = self.run_settings("""
          const all = (n) => [n, ...n.kids.flatMap((k) => k.kids ? all(k) : [])];
          console.log(JSON.stringify(Object.entries(P.panels).map(([k, p]) => [k, p.kids[0].className, p.kids[0].kids[0].tag, p.kids[0].kids[1].textContent,
            all(p).filter((n) => n.className === "card set-block").map((c) => c.kids[0].kids[0].textContent.length > 0), SAVED_BY_BUTTON.has(k)])));
        """)
        for key, intro, tag, help_line, titled, by_button in got:
            self.assertEqual([intro, tag], ["set-intro", "h2"], key)
            self.assertTrue(help_line, key)
            self.assertTrue(all(titled), key)
            if not by_button and key != "appearance":
                self.assertIn("saved right away", help_line, key)  # the tabs without Save settings say so
        self.assertIn("A click on a theme uses it right away.", dict((k, h) for k, _, _, h, _, _ in got)["appearance"])
        self.assertGreaterEqual(sum(len(t) for *_, t, _ in got), 18)

    def test_phone_settings_screens_keep_a_sticky_save_for_tabs_saved_with_the_button(self):
        got = self.run_settings("""
          P.body.parentElement = {};
          const foot = (k) => { VIEWS.settings.open(k); return P.body.kids.filter((n) => n.className === "m-foot").map((n) => n.textContent); };
          P.spUrl.value = "http://gpu-box:8080";
          console.log(JSON.stringify([foot("network"), foot("speech"), foot("secrets")]));
        """, phone=True)
        self.assertEqual(got, [["Save settings"], ["Unsaved changesSave settings"], []])  # Secrets saves right away

    def test_devices_on_a_phone_load_when_their_screen_opens(self):
        got = self.run_js("""
          globalThis.setTimeout = () => 0;  // the list is built off the page, so its first refresh finds nothing to fill
          window.matchMedia = () => ({ matches: true });
          const calls = [];
          api = async (m, path) => { calls.push(m + " " + path); return { devices: [{ id: "d1", name: "Pixel", created: 0, last_seen: 0 }], pending: [] }; };
          STATE = { role: "owner", agents_list: [] };
          const box = pairedSection();
          VIEWS.settings.p = { phone: true, body: Object.assign(new Node("div"), { parentElement: {} }), panels: { devices: setPanel("Paired devices", "", box) } };
          VIEWS.settings.open("devices");
          await Promise.resolve(); await Promise.resolve();
          console.log(JSON.stringify([calls, box.textContent.includes("Pixel")]));
        """)
        self.assertEqual(got, [["GET /api/devices"], True])

    def test_a_suggested_note_shows_its_whole_text(self):
        got = self.run_js("""
          const timers = [];
          globalThis.setTimeout = (fn) => { timers.push(fn); return timers.length; };
          window.matchMedia = () => ({ matches: true });
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], research_agent: null, research_auto: false,
            pending: [{ id: "n2", text: "A long note. ".repeat(20), agent: "a1" }], defaults: { mcp: [], auto_stop: null, mode: null, image: null, model: null, effort: null } };
          STATE = { role: "owner", repos: [], mcp_servers: {}, images: [], projects: [p], agents_list: [{ id: "a1", name: "coder", project: "p1", tasks: [], status: { key: "idle" } }] };
          UI.sec = "overview";
          const screen = projectPhone(p, STATE.agents_list, {}, []);
          const t = screen.map((n) => n && n.kids && find(n, "note-edit")).find(Boolean);
          t.scrollHeight = 186; timers.forEach((f) => f());
          const first = t.style.height;
          t.scrollHeight = 210; t.fire("input");
          console.log(JSON.stringify([first, t.style.height]));
        """)
        self.assertEqual(got, ["186px", "210px"])

    def test_text_stays_selectable_off_phones(self):
        css, at, phone_only = read(os.path.join(STATIC, "style.css")), [], True
        depth, media = 0, []
        for m in re.finditer(r"@media[^{]*\{|\{|\}|user-select: none", css):
            tok = m.group(0)
            if tok.startswith("@media"):
                media.append((depth, tok)); depth += 1
            elif tok == "{":
                depth += 1
            elif tok == "}":
                depth -= 1
                if media and media[-1][0] == depth:
                    media.pop()
            else:
                at.append(m.start())
                phone_only &= any("max-width: 767px" in q for _, q in media)
        self.assertTrue(at)
        self.assertTrue(phone_only)

    def test_the_bottom_bar_hides_on_every_project_and_settings_screen(self):
        got = self.run_js("""
          const app = $("app"), on = {};
          app.classList.toggle = (c, v) => { on[c] = v; };
          const bar = (view, sec) => { Object.assign(UI, { view, sec }); renderMobileNav(); return on["m-nav"]; };
          console.log(JSON.stringify([bar("agents", null), bar("project", null), bar("project", "notes"), bar("project", "instructions"),
            bar("settings", null), bar("settings", "devices"), bar("settings", "vm"), bar("agent", null)]));
        """)
        self.assertEqual(got, [True, True, False, False, True, False, False, False])

    def test_back_on_a_phone_goes_up_a_level(self):
        got = self.run_js("""
          window.matchMedia = () => ({ matches: true });
          const log = [];
          history.pushState = () => log.push("push"); history.back = () => log.push("leave");
          go = (view, o) => { log.push(view + (o?.sec ? "/" + o.sec : "")); Object.assign(UI, { view, sec: null }, o || {}); syncBack(); };
          VIEWS.settings = { open: (k) => { log.push("settings/" + k); UI.sec = k; syncBack(); } };
          const at = (view, sec) => { Object.assign(UI, { view, sec, projectId: "p1" }); syncBack(); };
          at("settings", "vm"); at("settings", "vm");  // one entry, however often it's asked
          onBack(); onBack(); onBack();
          const settings = log.splice(0);
          at("project", "notes"); onBack(); onBack();
          const project = log.splice(0);
          at("review"); onBack(); at("agent"); onBack();
          const others = log.splice(0);
          at("agents"); POP = { node: new Node("div") }; closePop = () => { log.push("close"); POP = null; }; syncBack(); onBack(); onBack();
          const sheet = log.splice(0);
          at("agent"); go("agents"); onBack();  // up through the page's own ←, then Back
          const leave = log.splice(0);
          window.matchMedia = () => ({ matches: false }); at("settings", "vm");
          console.log(JSON.stringify({ settings, project, others, sheet, leave, desk: log }));
        """)
        self.assertEqual(got["settings"], ["push", "settings/null", "push", "more"])
        self.assertEqual(got["project"], ["push", "project", "push", "agents"])
        self.assertEqual(got["others"], ["push", "inbox", "push", "agents"])
        self.assertEqual(got["sheet"], ["push", "close"])
        self.assertEqual(got["leave"], ["push", "agents", "leave"])
        self.assertEqual(got["desk"], [])  # a PC keeps its history as it is

    def test_links_to_a_settings_tab_open_its_phone_screen_too(self):
        got = self.run_js("""
          const calls = [];
          go = (view, o) => calls.push([view, o]);
          STATE = { role: "owner", agents_list: [], projects: [], build: { state: "running" } };
          buildLine().fire("click");
          switcherItems().find((x) => x.label === "Network").go();
          console.log(JSON.stringify(calls));
        """)
        self.assertEqual(got, [["settings", {"settingsTab": "images", "sec": "images"}], ["settings", {"settingsTab": "network", "sec": "network"}]])

    def test_phone_rows_keep_their_menu_button(self):
        got = self.run_js("""
          window.matchMedia = () => ({ matches: true });
          STATE = { role: "owner", agents_list: [{ id: "a1", name: "coder", state: "stopped", tasks: [], status: { key: "stopped" } }], projects: [],
            tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, base_image: "b", build: {} };
          VIEWS.agents.mount(new Node("main")); VIEWS.agents.update();
          const more = find(VIEWS.agents.p.list, "sb-more");
          more.fire("click");
          console.log(JSON.stringify([more.textContent, POP?.node.className]));
        """)
        self.assertEqual(got, ["⋮", "menu"])  # the agent menu, as a sheet on a phone
        css = read(os.path.join(STATIC, "style.css"))
        self.assertNotRegex(css, r"\.m-list \.sb-more \{[^}]*display: none")

    def test_only_the_running_icon_turns_and_a_redraw_keeps_its_place(self):
        got = self.run_js("""
          let now = 763200 * 3 + 700;
          Date.now = () => now;
          const a = stateIcon("running"); now += 5000;
          const b = stateIcon("running");
          console.log(JSON.stringify([a.style.animationDelay, b.style.animationDelay, stateIcon("waiting").style.animationDelay,
            stateIcon("idle").style.animationDelay ?? null]));
        """)
        # at the clock's place in a loop that is a multiple of every animated icon's loop
        self.assertEqual(got, ["-700ms", "-5700ms", "-5700ms", None])
        for loop_ms in (1600, 900, 2120):  # Running in Classic and Terminal, and Terminal's Waiting
            self.assertEqual(763200 % loop_ms, 0)
        self.assertIn("animation: cilly-spin8 .9s", read(os.path.join(STATIC, "theme", "terminal.css")))
        self.assertIn("animation: cilly-wait9 2.12s", read(os.path.join(STATIC, "theme", "terminal.css")))
        css = read(os.path.join(STATIC, "style.css"))
        self.assertEqual(re.findall(r"animation(?:-name)?:\s*[^;}]+", css), ["animation: spin 1.6s linear infinite", "animation: none"])
        self.assertIn("@media (prefers-reduced-motion: reduce) { .st-icon.st-running { animation: none; } }", css)
        self.assertNotIn("@keyframes blink", css)
        js = "".join(read(os.path.join(STATIC, f)) for f in FILES)
        self.assertNotIn('class: "spinner"', js)
        self.assertNotIn('class: "working"', js)

    def test_findings_can_be_archived_without_forwarding(self):
        got = self.run_js("""
          Object.defineProperty(Node.prototype, "childElementCount", { get() { return this.kids.length; } });
          const calls = [];
          api = async (m, path) => { calls.push(m + " " + path); return {}; };
          loadState = async () => {}; pollAgent = () => {}; pollInbox = () => {};
          const r = { id: "r1", name: "researcher", profile: "research" }, c = { id: "c1", name: "coder", profile: "coding", research_agent: "r1",
            requests: [{ id: "q1", name: "recipes", text: "How?", state: "delivered", delivery: "d1", research_agent: "r1", created: "" }] };
          STATE = { role: "owner", agents_list: [r, c] };
          const d = (id, extra) => Object.assign({ id, request_name: id, instructions: "", files: ["a.md"], forwarded_to: [], created: "", for_agent: "c1" }, extra);
          EXTRA.r1 = { deliveries: [d("d1"), d("d2", { forwarded_to: ["c1"] })] };
          const buttons = (n) => n.tag === "button" ? [n] : (n.kids || []).flatMap(buttons);
          const labels = (n) => buttons(n).map((b) => b.textContent);
          AV = { pane: new Node("div") };
          renderFindings(r);
          const fresh = labels(AV.pane);
          AV.findView = "archive"; SIGS = {}; renderFindings(r);
          const old = labels(AV.pane);
          AV.findView = "new"; SIGS = {}; renderFindings(r);
          buttons(AV.pane).find((b) => b.textContent === "Archive").fire("click");
          AV.pane = new Node("div"); SIGS = {}; renderResearch(c);
          const coder = labels(AV.pane).filter((l) => ["Review", "Dismiss", "Forward"].includes(l));
          buttons(AV.pane).find((b) => b.textContent === "Dismiss").fire("click");
          await new Promise((res) => setTimeout(res));
          console.log(JSON.stringify([fresh.filter((l) => ["Archive", "Forward"].includes(l)), old.includes("Archive"), coder, calls]));
        """)
        self.assertEqual(got, [["Archive", "Forward"], False, ["Review", "Dismiss", "Forward"],
                               ["POST /api/agents/r1/deliveries/d1/dismiss", "POST /api/agents/r1/deliveries/d1/dismiss"]])

    def test_logs_take_the_whole_width_and_wrap_at_spaces(self):
        css = read(os.path.join(STATIC, "style.css"))
        wrap = re.search(r"\.logs-wrap \{([^}]*)\}", css).group(1)
        self.assertNotIn("max-width", wrap)
        text = re.search(r"\.log-text \{([^}]*)\}", css).group(1)
        self.assertIn("overflow-wrap: anywhere", text)
        self.assertNotIn("break-all", text)

    def test_policy_modes_are_a_list_under_a_full_width_header(self):
        got = self.run_js("""
          STATE = { role: "owner", policy_version: 3 };
          api = async () => ({ policy: { permission_mode: "dontAsk", claude_md: "", managed_settings: {} }, mcp_servers: {} });
          const main = new Node("main");
          VIEWS.policy.mount(main);
          await Promise.resolve(); await Promise.resolve();
          const P = VIEWS.policy.p, head = main.kids[0], inner = main.kids[1].kids[0];
          console.log(JSON.stringify([P.modes.className, P.modes.kids.map((k) => [k.kids[1].kids[0].textContent, k.className.includes(" on")]),
            head.className, find(head, "page-title").textContent, find(head, "tip").textContent]));
        """)
        self.assertEqual(got, ["mode-list", [["bypassPermissions", False], ["dontAsk", True], ["acceptEdits", False]], "set-head bare", "Claude policy",
                               "Enforced in every agent VM. Installed root-owned at /etc/claude-code/, so agents can't change it. Saving applies live."])
        # the title in a full-width header, like an agent's, and what the policy is behind its (i)
        css = read(os.path.join(STATIC, "style.css"))
        self.assertIn(".mode-cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));", css)
        self.assertIn("@media " + PHONE_MQ + " { .mode-cards { grid-template-columns: minmax(0, 1fr); } }", css)

    def test_text_in_a_nowrap_row_still_wraps(self):
        css = read(os.path.join(STATIC, "style.css"))
        self.assertIn(".nowrap:not(.row) { white-space: nowrap; }", css)
        self.assertNotRegex(css, r"(^|\n)\.nowrap \{")

    def test_phone_layout_fixes(self):
        css = read(os.path.join(STATIC, "style.css"))
        phone = "".join(re.findall(r"@media " + re.escape(PHONE_MQ) + r" \{(.*?)\n\}", css, re.S))
        for rule in ("  .save-bar { padding: 12px 16px; }",
                     ".blocked-row > .grow.stack { flex-basis: 100%; }", ".fetch-row > .input, .fetch-row > .select { flex: 1 1 100%; }",
                     ".forward-card.row.nowrap { flex-wrap: wrap; }"):
            self.assertIn(rule, phone)
        self.assertIn(".seg.wrap button { flex: 1 1 auto; }", css)
        self.assertRegex(css, r"@media \(min-width: 641px\) and \(not \(\(max-height: 500px\) and \(pointer: coarse\)\)\) \{[^@]*\.m-page \{ width: 100%; max-width: 760px;")
        got = self.run_js("""
          STATE = { role: "owner", repos: ["me/a"], agents_list: [{ id: "c1", name: "coder", profile: "coding" }] };
          api = async () => ({ prs: [], errors: [], files: [] });
          VIEWS.prs.mount(new Node("main"));
          const fetchRow = find(VIEWS.prs.p.repo.parent, "fetch-row");
          const parts = [];
          reviewFindings({ agent: "r1", id: "d1", for_agent: "c1", question: "" }, parts);
          console.log(JSON.stringify([!!fetchRow, parts.some((n) => n.className && n.className.includes("forward-card"))]));
        """)
        self.assertEqual(got, [True, True])

    def test_settings_back_link_lines_up_with_a_projects(self):
        got = self.run_js("""
          window.matchMedia = () => ({ matches: true });
          STATE = { role: "owner", agents_list: [] };
          UI.sec = "vm";
          VIEWS.settings.p = { phone: true, body: Object.assign(new Node("div"), { parentElement: {} }), panels: { vm: setPanel("VM limits", "") } };
          VIEWS.settings.showPhone();
          console.log(JSON.stringify(VIEWS.settings.p.body.kids[0].className));
        """)
        self.assertEqual(got, "row nowrap m-proj-top")  # like the project's, so both sit at the same height

    def test_counts_say_one_file(self):
        got = self.run_js("""
          const it = (n) => ({ kind: "findings", files: Array(n).fill("a.md"), name: "q", agent: "r1" });
          console.log(JSON.stringify([itemSummary(it(1)).split(" answering")[0], itemSummary(it(2)).split(" answering")[0]]));
        """)
        self.assertEqual(got, ["1 file", "2 files"])
        for f in FILES:
            self.assertNotRegex(read(os.path.join(STATIC, f)), r" [a-z]+\(s\)(?! \{| =>)[ .`]", f)  # "file(s)", not a function's (s)

    def test_a_log_without_times_has_no_time_column(self):
        got = self.run_js("""
          document.createDocumentFragment = () => new Node("frag");
          const out = [];
          for (const text of ["===== start\\nboots on this disk: 1\\n", "===== start\\n12:00:01Z task 1\\n"]) {
            const log = new Node("div"), cls = new Set(["log-pane", "no-time"]);
            log.classList = { add: (c) => cls.add(c), remove: (c) => cls.delete(c), toggle() {}, contains: (c) => cls.has(c) };
            log.childNodes = [];
            AV = { id: "a1", logWhich: "agent", log, logOffset: 0, logCarry: "", follow: false };
            api = async () => ({ text, offset: text.length });
            await pollLog();
            out.push(cls.has("no-time"));
          }
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [True, False])

    def test_a_text_file_counts_its_lines(self):
        got = self.run_js("""
          const out = [];
          for (const lines of [1, 3]) {
            fetchFile = async () => ({ type: "text", kind: "text", preview: "none", size: 12, lines, warnings: [], name: "a.txt" });
            const v = fileView({ id: "a1" }, "outbox", "a.txt");
            await new Promise((r) => setTimeout(r));
            out.push(v.sub.textContent);
          }
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, ["Text, 12 bytes, 1 line", "Text, 12 bytes, 3 lines"])

    def test_state_icon_marks_follow_the_theme(self):
        got = self.run_js("""
          const marks = (k) => stateIcon(k).kids.slice(1).map((c) => [c.attrs.class, c.attrs.fill || "", c.attrs.stroke || ""]);
          console.log(JSON.stringify([marks("waiting"), marks("failed")]));
        """)
        self.assertEqual(got, [[["st-mark", "", ""], ["st-mark", "", ""]], [["st-mark line", "", ""]]])
        css = read(os.path.join(STATIC, "style.css"))
        self.assertIn(".st-mark { fill: var(--bg); }", css)
        self.assertIn(".st-mark.line { fill: none; stroke: var(--bg); }", css)

    def test_backgrounds_come_from_the_theme(self):
        css = read(os.path.join(STATIC, "style.css"))
        root, rest = css.split("color-scheme: dark;\n}", 1)
        self.assertIn("--surface-soft: #222;", root)
        self.assertIn("--warn-soft: #211e18;", root)
        self.assertNotRegex(rest, r"#222\b|#211e18")
        self.assertRegex(rest, r"\.running-strip \{[^}]*background: var\(--surface-soft\)")
        self.assertRegex(rest, r"\.ask-picker \{[^}]*background: var\(--warn-soft\)")

    def test_the_whisper_url_takes_a_whole_row_on_a_phone(self):
        got = self.run_js("""
          globalThis.setTimeout = () => 0;
          window.matchMedia = () => ({ matches: true });
          globalThis.Notification = { permission: "default" };
          STATE = { role: "owner", agents_list: [], images: [], presets: {}, repos: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, build: {} };
          const config = { tokens: {}, egress: { allow: [], never_reach: [], ports: [443] }, research: { yolo_rounds: 3 }, agents: {},
            vm: { cpus: 2, memory_mb: 4096, max_cpus: 8, max_memory_mb: 16384, idle_stop_minutes: 30 },
            speech: { enabled: true, whisper_url: "http://gpu-box.local:8080", max_seconds: 120 }, owner: { share_timezone: false } };
          api = async () => ({ config, secrets: {}, devices: [], pending: [] });
          VIEWS.settings.mount(new Node("main"));
          await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
          const P = VIEWS.settings.p, fieldOf = (input) => input.parent.className;
          console.log(JSON.stringify([fieldOf(P.spUrl), fieldOf(P.spMax)]));
        """)
        self.assertEqual(got, ["field wide", "field"])
        css = read(os.path.join(STATIC, "style.css"))
        phone = css[css.index("/* ---- phones: one screen at a time"):]
        self.assertIn(".set-grid > .field.wide { grid-column: 1 / -1; }", phone)

    def test_a_paired_device_gets_the_same_way_back_from_a_project(self):
        got = self.run_js("""
          window.matchMedia = () => ({ matches: true });
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], pending: [], defaults: { mcp: [] } }, members = [];
          const back = (role) => { STATE = { role }; const nodes = projectPageReadOnly(p, members, []);
            return [find(nodes[0], "m-back-link")?.textContent, find(nodes[0], "icon-btn")?.textContent ?? null]; };  // not a bare ←
          console.log(JSON.stringify(back("device")));
        """)
        self.assertEqual(got, ["← Agents", None])

    def test_settings_follow_the_phone_width_and_keep_your_changes(self):
        got = self.run_js("""
          let phone = false;
          window.matchMedia = () => ({ matches: phone });
          STATE = { role: "owner", agents_list: [], images: [], presets: {}, policy_version: 1, tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, build: {} };
          api = async () => ({ devices: [] });
          const main = new Node("main"), panel = (k) => setPanel(k, "", new Node("div"));
          VIEWS.settings.p = { main, panels: { speech: panel("speech"), devices: panel("devices"), notifications: panel("notifications") },
            c: { tokens: {}, egress: { allow: [] }, vm: { max_cpus: 8, max_memory_mb: 16384 }, speech: { enabled: false } }, secrets: {} };
          UI.settingsTab = "speech";
          VIEWS.settings.layout();
          const P = VIEWS.settings.p, speech = P.panels.speech, out = [[P.phone, P.body.kids.includes(speech)]];
          phone = true;
          const field = new Node("input"); field.tagName = "INPUT"; field.type = "text"; speech.append(field);
          document.activeElement = field;
          VIEWS.settings.update();  // you're typing in it: nothing moves
          out.push([P.phone, P.body.kids.includes(speech)]);
          document.activeElement = null;
          VIEWS.settings.update();
          out.push([P.phone, UI.sec, P.body.kids.includes(speech), P.panels.speech === speech]);
          UI.sec = "notifications";
          phone = false;
          VIEWS.settings.update();
          out.push([P.phone, UI.settingsTab, P.panels.devices.hidden, P.panels.notifications.hidden, P.panels.speech.hidden]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [[False, True], [False, True], [True, "speech", True, True], [False, "devices", False, False, True]])

    def test_a_project_follows_the_phone_width(self):
        got = self.run_js("""
          let phone = false;
          window.matchMedia = () => ({ matches: phone });
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], pending: [], research_agent: null, research_auto: false,
            defaults: { mcp: [], auto_stop: null, mode: null, image: null, model: null, effort: null } };
          STATE = { role: "owner", repos: [], mcp_servers: {}, images: [], projects: [p], agents_list: [] };
          UI.projectId = "p1";
          VIEWS.project.mount(new Node("main"));
          VIEWS.project.update();
          const P = VIEWS.project.p, out = [P.inner.redraws];
          VIEWS.project.update();
          out.push(P.inner.redraws);  // nothing changed
          phone = true;
          VIEWS.project.update();
          out.push(P.inner.redraws, P.inner.kids.at(-1).className);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, [1, 1, 2, "m-set-list"])  # the phone's list of screens

    def test_crossing_the_phone_width_waits_while_you_type(self):
        got = self.run_js("""
          let phone = false;
          window.matchMedia = () => ({ matches: phone });
          const calls = [];
          go = (view) => calls.push("go " + view);
          VIEWS.settings.update = () => calls.push("settings in place");
          renderSidebar = () => {}; renderMobileNav = () => {}; syncBack = () => {};
          const main = $("main"), field = new Node("textarea"); field.tagName = "TEXTAREA"; main.append(field);
          UI.view = "settings";
          phoneResize();
          phone = true;
          document.activeElement = field;
          phoneResize(); phoneResize();  // while you type: only one wait for you to leave the field
          out = [calls.length, (document.ls.focusout || []).length];
          document.activeElement = null;
          globalThis.setTimeout = (f) => f();
          document.ls.focusout.forEach((f) => f());
          UI.view = "agent"; phone = false; phoneResize();
          console.log(JSON.stringify([...out, calls]));
        """)
        self.assertEqual(got, [0, 1, ["settings in place", "go agent"]])

    def test_pairing_is_one_sentence_and_the_lists_everywhere(self):
        js = "".join(read(os.path.join(STATIC, f)) for f in FILES)
        self.assertEqual(js.count("${PAIRED_SHORT}") + js.count("PAIRED_SHORT), pairedLists()") + js.count("infoTip(PAIRED_SHORT)]"), 4)  # sign-in, Settings (behind its (i)), review, More
        self.assertEqual(js.count(", pairedLists()"), 4)  # each with the short sentence
        got = self.run_js("""
          const d = pairedLists(), text = (n) => n.tag === "#text" ? n.text : n.kids.map(text).join("|");
          console.log(JSON.stringify([d.tag, d.kids[0].textContent, d.kids[1].kids.map((c) => c.kids[0].textContent),
            d.kids[1].kids.map((c) => c.kids[1].kids.length)]));
        """)
        self.assertEqual(got, ["details", "What a paired device can do", ["Can", "Can't"], [16, 10]])  # can, and can't (adding MCP servers, and plugins from other sites, among them)

    def test_on_the_pc_the_sign_in_page_leads_with_the_startup_link(self):
        got = self.run_js("""
          const texts = (n) => n.tag === "#text" ? [n.text] : (n.kids || []).flatMap((k) => k instanceof Node ? texts(k) : []);
          const page = (host) => {
            location.hostname = host;
            const app = new Node("div"); IDS.app = app;
            mountNoToken();
            const box = app.kids[0].kids[0], main = box.kids[2], other = box.kids[3];
            return [texts(main)[0], other.tag, texts(other.kids[0])[0], texts(box).includes(host === "cilly.home" ? "cilly open --print" : "cilly open"), !texts(box).some((t) => t.includes("journalctl")),
              texts(other).includes("A paired device can't open Settings, Claude policy or secrets.")];
          };
          console.log(JSON.stringify([page("127.0.0.1"), page("localhost"), page("cilly.home")]));
        """)
        self.assertEqual(got, [["Open the startup link", "details", "Pair this device", True, True, True],
                               ["Open the startup link", "details", "Pair this device", True, True, True],
                               ["Pair this device", "details", "Or use the startup link", True, True, False]])
        from cilly.__main__ import parser
        self.assertTrue(parser().parse_args(["open", "--print"]).print_link)  # the command the page names
    def test_a_paired_device_sees_a_projects_settings_without_controls(self):
        got = self.run_js("""
          const p = { id: "p1", name: "Lantern", instructions: "Use Gradle", notes: [{ id: "n", text: "Run tests" }], files: [{ name: "spec.pdf", size: 2048 }],
            allow: ["crates.io"], repos: ["me/app"], pending: [], research_agent: "r1", research_auto: true, route: null,
            defaults: { mcp: ["linear"], plugins: [], mode: "persistent", auto_stop: false, keep_outbox: "/home/me/outboxes", model: null, effort: "high", image: null } };
          STATE = { role: "device", routes: { standard: "tor" }, agents_list: [{ id: "r1", name: "researcher", profile: "research" }], projects: [p] };
          const nodes = projectPageReadOnly(p, [], []);
          const tags = new Set(), walk = (n) => { tags.add(n.tag); n.kids?.forEach(walk); };
          nodes.slice(2).forEach(walk);
          const text = nodes.slice(2).map((n) => n.textContent).join("|");
          console.log(JSON.stringify([[...tags].filter((t) => ["input", "textarea", "select", "button"].includes(t)), text.includes("spec.pdf"), text.includes("me/app"),
            text.includes("Persistent"), text.includes("High"), text.includes("researcher"), text.includes("crates.io"), text.includes("Tor"), text.includes("/home/me")]));
        """)
        self.assertEqual(got, [[], True, True, True, True, True, True, True, False])  # all of it to read, no control, no host path

    def test_an_owner_on_a_phone_renames_a_project_from_its_menu(self):
        got = self.run_js("""
          let pop = null;
          openPop = (anchor, node) => { pop = node; };
          const p = { id: "p1", name: "Lantern", instructions: "", notes: [], files: [], allow: [], repos: [], pending: [], defaults: { mcp: [] } };
          STATE = { role: "owner", repos: [], mcp_servers: {}, images: [], projects: [p], agents_list: [] };
          window.matchMedia = () => ({ matches: true });
          const card = projectPhone(p, [], {}, [])[0].kids[1];
          find(card, "icon-btn").fire("click");
          console.log(JSON.stringify([find(card, "title-field") ? "field" : "", pop.kids.map((k) => k.textContent)]));
        """)
        self.assertEqual(got, ["field", ["Rename", "Delete project"]])  # the name is a field too

    def test_a_policy_that_did_not_load_cannot_be_saved(self):
        got = self.run_js("""
          STATE = { role: "owner", policy_version: 3, plugins: {}, agents_list: [] };
          let fail = true;
          api = async () => { if (fail) throw new Error("offline"); return { policy: { permission_mode: "dontAsk", claude_md: "x", managed_settings: {} }, mcp_servers: {} }; };
          const main = new Node("main");
          VIEWS.policy.mount(main);
          await Promise.resolve(); await Promise.resolve();
          const P = VIEWS.policy.p, state = () => [P.loaded, P.failed.hidden, P.md.disabled, P.bar.kids[0].textContent, !!P.bar.kids[1].disabled];
          const bad = state(), retry = find(P.failed, "btn");
          fail = false;
          retry.fire("click");
          await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
          P.dirty = true; P.renderBar();
          console.log(JSON.stringify([bad, P.failed.textContent.includes("offline"), retry.textContent, state()]));
        """)
        self.assertEqual(got[0], [False, False, True, "Not loaded", True])
        self.assertTrue(got[1])
        self.assertEqual(got[2], "Retry")
        self.assertEqual(got[3], [True, True, False, "Unsaved changes", False])

    def test_settings_and_pull_requests_offer_a_retry_when_they_do_not_load(self):
        got = self.run_js("""
          STATE = { role: "owner", repos: [], agents_list: [], tools: { qemu: 1, "qemu-img": 1, kvm: 1, bwrap: 1 }, build: {} };
          let calls = 0;
          api = async () => { calls++; throw new Error("no answer"); };
          const main = new Node("main");
          VIEWS.settings.mount(main);
          await Promise.resolve(); await Promise.resolve();
          const P = VIEWS.settings.p, retry = find(P.body, "btn");
          retry.fire("click");
          await Promise.resolve(); await Promise.resolve();
          const settings = [retry.textContent, calls, P.body.textContent.includes("no answer"), P.body.textContent.includes("loading")];
          const page = new Node("main");
          VIEWS.prs.mount(page);
          await Promise.resolve(); await Promise.resolve();
          console.log(JSON.stringify([settings, find(VIEWS.prs.p.list, "btn")?.textContent, VIEWS.prs.p.list.textContent.includes("no answer")]));
        """)
        self.assertEqual(got, [["Retry", 2, True, False], "Retry", True])

    def test_a_paired_phone_is_not_sent_to_settings_for_the_pull_request_token(self):
        got = self.run_js("""
          const text = "No GitHub token for the panel is set, so private repositories can't be listed. Paste a token that can read them under Settings \u2192 Secrets \u2192 panel_token.";
          STATE = { role: "device" }; const paired = prError(text);
          STATE = { role: "owner" };
          console.log(JSON.stringify([paired, prError(text) === text]));
        """)
        self.assertEqual(got, ["No GitHub token for the panel is set, so private repositories can't be listed. Add one on your PC.", True])

    def test_settings_mark_what_you_edited_and_have_not_saved(self):
        got = self.run_js("""
          const field = (value) => ({ value, classList: { contains: () => false } });
          const P = VIEWS.settings.p = { phone: false, dirtyTabs: new Set(), saveNote: { hidden: true }, github: { chosen: { bot: new Set(["me/a"]) } },
            network: { allow: field("a.io"), never: [], routes: { routes: {}, route: "", own: false, doh: "", keep: true, pushOwn: true } },
            cpus: field("4"), mem: field("4096"), maxc: field("8"), maxm: field("16384"), idle: field("30"), yolo: field("3"), yoloAll: field(""),
            spOn: field(""), spUrl: field(""), spMax: field("120"), shareTz: field(""), json: field("{}"), branches: { mode: "kind", prefix: field("cilly/") } };
          P.github.idents = { bot: { name: "agent-bot", email: "00000000+agent-bot@users.noreply.github.com" } };
          P.base = VIEWS.settings.signatures();
          VIEWS.settings.markDirty();
          const clean = [[...P.dirtyTabs], P.saveNote.hidden];
          P.cpus.value = "8"; P.github.chosen.bot.add("me/b");
          VIEWS.settings.markDirty();
          const edited = [[...P.dirtyTabs].sort(), P.saveNote.hidden];
          P.cpus.value = "4"; P.github.chosen.bot.delete("me/b");
          VIEWS.settings.markDirty();
          const back = [[...P.dirtyTabs], P.saveNote.hidden];
          P.branches.mode = "id";  // branch names are on GitHub access too
          VIEWS.settings.markDirty();
          const branches = [...P.dirtyTabs];
          P.branches.mode = "kind"; P.github.idents.bot = { name: "cillybox", email: "123+cillybox@users.noreply.github.com" };  // and who an account's agents commit as
          VIEWS.settings.markDirty();
          console.log(JSON.stringify([clean, edited, back, branches, [...P.dirtyTabs]]));
        """)
        self.assertEqual(got, [[[], True], [["github", "vm"], False], [[], True], ["github"], ["github"]])

    def test_github_access_shows_one_account_at_a_time(self):
        got = self.run_js("""
          const work = { name: "acme-agent", email: "98765432+acme-agent@users.noreply.github.com" };
          STATE = { repos: ["me/a", "me/b"], accounts: [
            { token: "bot", name: "agent-bot", email: "00000000+agent-bot@users.noreply.github.com", repos: ["me/a", "me/b"], placeholder: true },
            Object.assign({ token: "work", repos: ["me/a"], placeholder: false }, work)] };
          const c = { identity: { name: "agent-bot", email: "00000000+agent-bot@users.noreply.github.com" },
            tokens: { bot: { repos: ["me/a", "me/b"], secret: {} }, work: { repos: ["me/a"], secret: {}, identity: work } } };
          const G = githubAccess(c);
          const cards = G.node.kids.filter((k) => k.className === "card flush");
          const out = [G.cur, cards.map((k) => !!k.hidden), G.node.kids[0].textContent, sharedRepos(G.chosen), G.idents.bot.name, G.idents.work.name];
          G.chosen.work.delete("me/a");  // untick it: nothing is shared now
          out.push(sharedRepos(G.chosen));
          out.push([accountOf("me/a", "work").token, accountOf("me/b", "work").token, accountOf("me/a", null).token, accountOf("me/c", "work"),
            accountsFor("me/a").map((a) => a.name)]);
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(got, ["bot", [False, True],
                               "me/a is under agent-bot and acme-agent. Agents get agent-bot for it, unless their project or New agent picks another account.",
                               {"me/a": ["bot", "work"]}, "agent-bot", "acme-agent", {},
                               ["work", "bot", "bot", None, ["agent-bot", "acme-agent"]]])

    def test_branch_names_in_settings(self):
        got = self.run_js("""
          const B = branchNames({ identity: { branch_names: "prefix", branch_prefix: "team/" } });
          const cards = find(B.node, "mode-cards").kids;
          console.log(JSON.stringify([B.mode, cards.map((c) => c.textContent), branchPrefix(" team "), branchPrefix("team/"), branchPrefix(""),
            branchNames({}).mode]));
        """)
        self.assertEqual(got[0], "prefix")
        self.assertEqual([c[:30] for c in got[1]], ["Kind and a namefix/login-timeo", "Prefix and a nameteam/login-ti", "Agent IDteam/9a70b774-2The age"])
        self.assertEqual(got[2:], ["team/", "team/", "", "kind"])

    def test_help_that_was_only_a_hover_is_on_the_page(self):
        src = read(os.path.join(STATIC, "pages.js"))
        self.assertIn("New coding agents start from it", src)
        self.assertIn("Over 30 days old, rebuild for updates. ", src)
        self.assertIn("Terminal has square corners, pixel icons and pixel cursors.\"", src)
        self.assertNotIn('title: "Terminal has square corners', src)


class ShownCommandTests(unittest.TestCase):
    def test_the_build_commands_the_ui_shows_parse(self):
        from cilly.__main__ import parser
        pages = read(os.path.join(STATIC, "pages.js"))
        shown = re.search(r"copyBlock\(`(\$\{cli\(\)\} build-base [^`]+)`\)", pages).group(1)
        file_arg = "${from}"  # "--image " and the path as one shell word (shellWord), or --download
        self.assertIn(file_arg, shown)
        for cli in ("python3 -m cilly", "cilly"):
            for arg, image in (("--image ~/x.qcow2", "~/x.qcow2"), ("--download", None)):
                cmd = shown.replace("${cli()}", cli).replace(file_arg, arg).replace("${preset}", "slim")
                argv = shlex.split(cmd)
                skip = 3 if cli.startswith("python") else 1
                a = parser().parse_args(argv[skip:])
                self.assertEqual((a.cmd, a.image, a.download, a.preset), ("build-base", image, image is None, "slim"), cmd)
        custom = re.findall(r"copyBlock\(`(\$\{cli\(\)\} build-base [^`]+)`\)", pages)[1]  # New image → Custom
        a = parser().parse_args(shlex.split(custom.replace("${cli()}", "cilly").replace(file_arg, "--download")
                                            .replace("${mix}", "java,ghidra"))[1:])
        self.assertEqual((a.preset, a.toolchains, a.no_default), (None, "java,ghidra", True))
        self.assertIn('(cli() === "python3 -m cilly" ? ", from the cilly folder:" : ":")', pages)
        # messages name the command the way you started cilly, never a bare `cilly ...` that may not exist
        setup = read(os.path.join(STATIC, "setup.js"))
        # (the sign-in page can't know before you sign in, so it names both: its STARTUP_LINK_CMD line)
        app = "\n".join(ln for ln in read(os.path.join(STATIC, "app.js")).splitlines() if not ln.startswith("const STARTUP_LINK_CMD = "))
        hints = [read(os.path.join(os.path.dirname(STATIC), f)) for f in ("__main__.py", "creds.py", "vm.py", "server.py", "host.py")] + [app]
        for src in hints + [setup, pages]:
            self.assertNotRegex(src, r"(?<!-m )\bcilly (build-base|secrets|serve|doctor|open|setup|service)\b")
        # Debian and Ubuntu have no `python` command, only python3
        for f in os.listdir(STATIC):
            if f.endswith(".js"):
                self.assertNotIn("python -m cilly", read(os.path.join(STATIC, f)), f)
        self.assertIn("In the cilly folder, run python3 -m ${local ? STARTUP_LINK_CMD : STARTUP_LINK_CMD + \" --print\"} instead.", read(os.path.join(STATIC, "app.js")))

    def test_the_debian_image_is_in_vm_images_everywhere(self):
        root = os.path.dirname(os.path.dirname(STATIC))
        readme, guide = read(os.path.join(root, "README.md")), read(os.path.join(root, "docs", "guide.md"))
        setup, pages = read(os.path.join(STATIC, "setup.js")), read(os.path.join(STATIC, "pages.js"))
        for src in (readme, guide, setup, pages):
            self.assertNotIn("Downloads/debian", src)
        for src in (readme, guide):  # downloading it yourself is still how the docs explain it
            self.assertIn("~/vm-images/debian-13-genericcloud-amd64.qcow2", src)
        for src in (setup, pages):  # the panel downloads it, and says how it checks it
            self.assertIn("checks that the download wasn't damaged", src)
            self.assertNotIn("SHA-512 sums", src)  # it checks for damage, not who made it
        section = re.search(r"^#{3,4} \d+\. Build a VM image.*?(?=^#{3,4} )", readme, re.S | re.M).group(0)
        self.assertIn("build-base --download", section)
        self.assertIn("curl -LO https://cloud.debian.org/", section)

class SentenceCaseTests(unittest.TestCase):
    OLD_LABELS = ("This Device", "Stop When Idle", "Stop After Each Task", "Keep Running", "New Agent",
                  "Pair This Device", "Never Reach", "Show More", "Send Now", "Save Settings", "Add to Notes")

    def test_no_title_case_labels_are_left(self):
        for f in sorted(os.listdir(STATIC)):
            if f.endswith(".js"):
                src = read(os.path.join(STATIC, f))
                for label in self.OLD_LABELS:
                    self.assertFalse(label in src, f"{f}: {label}")
        prints = re.findall(r"print\(.*", read(os.path.join(os.path.dirname(STATIC), "server.py")))
        for label in self.OLD_LABELS:
            self.assertFalse([p for p in prints if label in p], label)


class ReadmeContentsTests(unittest.TestCase):
    def test_every_link_into_the_readme_works(self):
        readme = read(os.path.join(os.path.dirname(os.path.dirname(STATIC)), "README.md"))
        # GitHub's anchors: lower case, punctuation dropped, spaces become hyphens. A folded section has <a name>.
        slug = lambda h: re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", h.strip().lower()))  # noqa: E731
        targets = {slug(m.group(1)) for m in re.finditer(r"^#{1,4} (.+)$", readme, re.M)} | set(re.findall(r'<a name="([^"]+)"></a>', readme))
        links = re.findall(r"\]\(#([^)]+)\)", readme) + re.findall(r'href="#([^"]+)"', readme)
        self.assertTrue(links)
        self.assertEqual([x for x in links if x not in targets], [])
        for name in re.findall(r'<a name="([^"]+)"></a>', readme):  # each sits right above its fold
            self.assertIn(f'<a name="{name}"></a>\n<details', readme)


class DeviceDocsTests(unittest.TestCase):
    def test_the_readme_says_a_paired_device_can_open_vm_files(self):
        from cilly.server import device_may
        self.assertTrue(device_may("GET", "/api/agents/0123abcd/file"))
        readme = read(os.path.join(os.path.dirname(os.path.dirname(STATIC)), "README.md"))
        for claim in ("not your settings or files", "can't open your files", "can't reach your files"):
            self.assertNotIn(claim, readme)
        self.assertIn("open the files in an agent's VM", readme)

    def test_the_guide_says_only_the_pc_changes_the_mcp_library(self):
        from cilly.server import device_may
        guide = read(os.path.join(os.path.dirname(os.path.dirname(STATIC)), "docs", "guide.md"))
        add = next(line for line in guide.splitlines() if "adds a server to the MCP library" in line)
        self.assertIn("Only the panel on your PC can add a server.", add)
        self.assertIn("Only the panel on your PC can change the library.", guide)
        for method, path in (("PUT", "/api/policy"), ("PUT", "/api/settings"), ("POST", "/api/mcp"),
                             ("POST", "/api/mcp/linear/delete"), ("POST", "/api/mcp/linear/duplicate")):
            self.assertFalse(device_may(method, path), path)

    def test_paired_can_says_all_that_device_routes_allow_and_no_more(self):
        from cilly.server import DEVICE_ROUTES, device_body_ok, device_may
        app = read(os.path.join(STATIC, "app.js"))
        src = app.split("const PAIRED_CAN = ")[1].split(";\n")[0]
        lists = {k: " | ".join(re.findall(r'"([^"]*)"', v)).lower() for k, v in re.findall(r"(can|cant): \[(.*?)\]", src, re.S)}
        self.assertEqual(sorted(lists), ["can", "cant"])
        self.assertIn('const PAIRED_SHORT = "Approve it once on your PC and it stays signed in. It can use your agents and the inbox, '
                      'but not your PC\'s folders, settings or secrets.";', app)
        self.assertNotIn("not settings or files", app)
        a, x = "/api/agents/0123abcd", "0123abcd"
        can = {"create agents": [("POST", "/api/agents")],
               "chat with them": [("GET", "/api/state"), ("GET", f"{a}/chat"), ("GET", f"{a}/log"), ("GET", f"{a}/memory"),
                                  ("POST", f"{a}/message"), ("POST", f"{a}/interrupt"), ("GET", f"{a}/tasks/{x}/message")],
               "reorder, change or remove its queued messages": [("POST", f"{a}/tasks/{x}/move-up"), ("POST", f"{a}/tasks/{x}/cancel"),
                                                                 ("POST", f"{a}/tasks/{x}/send-now")],
               "send them files": [("POST", f"{a}/uploads")],
               "start and stop them": [("POST", f"{a}/start"), ("POST", f"{a}/stop")],
               "turn MCP servers, plugins and skills on and off for them": [("POST", f"{a}/mcp"), ("POST", f"{a}/plugins"), ("POST", f"{a}/skills")],
               "change an agent's model, route, VM image and when it stops": [("POST", f"{a}/model"), ("GET", "/api/models"),
                   ("POST", f"{a}/route"), ("POST", f"{a}/image"),
                   ("POST", f"{a}/auto-stop"), ("POST", f"{a}/idle-stop"), ("POST", f"{a}/when-idle"), ("POST", f"{a}/keep-running")],
               "change its Bash command and task time limits": [("POST", f"{a}/limits")],
               "rename, pin or archive it, give it a role, move it into a project": [("POST", f"{a}/organize")],
               "link it to a research agent, with YOLO on or off": [("POST", f"{a}/link")],
               "attach a repository": [("POST", f"{a}/attach-repo")],
               "allow a site for one agent on the ports every site gets": [("POST", f"{a}/allow"), ("POST", f"{a}/disallow"),
                                                                          ("POST", f"{a}/egress")],
               "leave sites of the global allowlist out for one agent": [("POST", f"{a}/global-sites")],
               "open the files in an agent's VM": [("GET", f"{a}/files"), ("GET", f"{a}/file")],
               "answer agents in the inbox": [("GET", "/api/inbox"), ("GET", f"{a}/deliveries"), ("GET", f"{a}/deliveries/{x}"),
                   ("GET", f"{a}/denials"), ("POST", f"{a}/denials/dismiss"),
                   *[("POST", f"{a}/{k}/{x}/{v}") for k, vs in (("requests", ("approve", "dismiss")), ("asks", ("answer", "dismiss")),
                                                                 ("deliveries", ("forward", "dismiss")), ("handoffs", ("approve", "dismiss"))) for v in vs],
                   ("GET", f"{a}/handoffs/{x}")],
               "use voice input": [("POST", "/api/transcribe")],
               "see pull requests and image builds": [("GET", "/api/prs"), ("GET", "/api/images/build")],
               "see your themes and fonts": [("GET", f"/api/fonts/{x}")],
               "see schedules": [("GET", "/api/schedules")]}
        said = {r for routes in can.values() for r in routes} | {("POST", "/api/devices/me/forget")}  # unpairing itself
        for claim, routes in can.items():
            self.assertIn(claim.lower(), lists["can"])
            for m, p in routes:
                self.assertTrue(device_may(m, p), (claim, m, p))
        for m, rx in DEVICE_ROUTES:  # every route a device has is in the text
            pat = rx.pattern.replace("[0-9a-f]{8}", x)
            alts = re.search(r"\(([a-z|-]+)\)", pat)
            for p in ([pat.replace(alts.group(0), v) for v in alts.group(1).split("|")] if alts else [pat]):
                self.assertIn((m, p), said)
        cant = {"use folders on your PC": not device_body_ok("/api/agents", {"inject": "/home"}) and not device_may("GET", "/api/fs"),
                "add MCP servers or skills": not device_may("POST", "/api/mcp") and not device_may("POST", "/api/skills")
                and not device_may("POST", "/api/skills/x/delete"),
                "allow a site for all agents": not device_body_ok(f"{a}/allow", {"scope": "global"}),
                "delete or reset an agent": not device_may("POST", f"{a}/delete") and not device_may("POST", f"{a}/reset"),
                "add project notes": not device_may("POST", f"/api/projects/{x}/notes/{x}/approve"),
                "change an agent's backlog or send it an item": not device_may("POST", f"{a}/backlog")
                and not any(device_may("POST", f"{a}/backlog/{x}/{v}") for v in ("approve", "dismiss", "remove", "done", "reopen", "do-now")),
                "add, change or run schedules, or approve an agent's follow-up": not device_may("POST", "/api/schedules")
                and not any(device_may("POST", f"/api/schedules/{x}{v}") for v in ("", "/delete", "/run-now", "/enable", "/disable"))
                and not any(device_may("POST", f"{a}/schedule-proposals/{x}/{v}") for v in ("approve", "dismiss")),
                "create a new agent another agent asks for": not any(device_may("POST", f"{a}/new-agents/{x}/{v}") for v in ("create", "dismiss")),
                "approve another device": not device_may("POST", f"/api/devices/pending/{x}/approve"),
                "open Settings, Claude policy or secrets": not any(device_may("GET", p) for p in ("/api/settings", "/api/policy", "/api/secrets"))}
        self.assertTrue(device_body_ok(f"{a}/link", {"research_agent": x, "auto": True}))  # YOLO from a phone, by your choice
        for claim, true in cant.items():
            self.assertIn(claim.lower(), lists["cant"])
            self.assertTrue(true, claim)



class StyleTokenTests(unittest.TestCase):
    """Colors and fonts live in :root tokens, so a theme can change them all in one place."""

    def setUp(self):
        self.css = read(os.path.join(STATIC, "style.css"))
        start = self.css.index(":root {")
        self.root, self.rest = self.css[start:self.css.index("}", start)], self.css[self.css.index("}", start):]

    def test_the_touch_block_covers_the_agent_views_small_controls(self):
        block = self.css[self.css.index("/* ---- touch:"):]
        block = block[:block.index("\n}\n")]
        for sel in [".st-btn", ".sb-chip", ".br-chip", ".meta-btn", ".pr-chip", ".send-pill", ".q-act", ".tool-line.clickable", ".running-row", ".file-chip .x",
                    ".inert-note", ".ask-opt", ".sbx-add input"]:
            self.assertIn(sel, block, sel)
        for small in ["min-height: 36px", "min-height: 40px"]:  # a phone rule later in the file would beat the shared 44 px
            self.assertNotIn(".q-act, .queued-card .btn.small { " + small, self.css)

    def test_the_touch_block_covers_the_pages_small_controls(self):
        block = self.css[self.css.index("/* ---- touch:"):]
        block = block[:block.index("\n}\n")]
        for sel in [".add-row", "details.adv > summary", ".step-exit", '.color-row input[type="color"]', ".sec-card .ellipsis"]:
            self.assertIn(sel, block, sel)

    def test_page_rows_keep_to_the_4_px_grid_and_one_save_look(self):
        for rule in [".note-row {", ".opt-sec {", ".check-row {", ".image-pick {", ".repo-row {"]:
            line = self.css[self.css.index(rule):].split("\n")[0] + self.css[self.css.index(rule):].split("\n")[1]
            self.assertNotRegex(line.split("}")[0], r"padding: (9|10|11|13|14)px", rule)
        self.assertIn(".toast, .look-bar, .conn-bar { box-shadow", self.css)  # one shadow for the floating bars
        self.assertNotRegex(self.css[self.css.index(".save-bar { flex: none"):].split("\n")[0], "box-shadow")  # the save bar is pinned, not floating
        self.assertIn(".setup-nav { flex-direction: column-reverse;", self.css)  # Continue on top, nothing runs off a phone

    def test_text_sizes_keep_to_whole_pixels(self):
        terminal = read(os.path.join(STATIC, "theme", "terminal.css"))
        sizes = re.findall(r"calc\(([\d.]+)px \* var\(--[a-z]+-scale\)\)", self.css + terminal)
        self.assertGreater(len(sizes), 100)
        self.assertEqual([s for s in sizes if "." in s], [])  # one scale, no 12.5 beside 12 and 13

    def test_a_long_toolchain_name_keeps_clear_of_its_note(self):
        # the name's box shows its (i) outside it, so the name itself mustn't shrink under the note ("Reverse engineering")
        self.assertIn(".image-pick > .grow.ellipsis { flex: 1 0 auto; }", self.css)
        self.assertIn(".image-pick > .dim.nowrap { white-space: normal;", self.css)

    def test_long_explanations_wait_behind_an_i(self):
        js = "".join(read(os.path.join(STATIC, f)) for f in ("pages.js", "projects.js"))
        for text in ("Enforced in every agent VM", "Secrets from a command, like pass", "The list comes from GitHub", "cilly runs none of these",
                     "How the panel looks, here and on", "One per line. *.example.com covers subdomains. A site gets",
                     "At /attachments/project/", "Ephemeral agents here copy ~/outbox", "Coding agents here ask this research agent",
                     "On top of the global allowlist"):
            at = js.index(text)
            self.assertEqual(js.count(text), 1, text)
            self.assertRegex(js[max(0, at - 420):at], r"infoTip\(|tip: ", text)
        # what you need while setting things up stays in sight
        for text in ("whisper-server has no login or HTTPS", "Ollama gives models only 4,096 tokens"):
            self.assertNotRegex(js[max(0, js.index(text) - 40):js.index(text)], r"infoTip\(", text)

    def test_the_phones_go_to_button_has_a_pixel_icon_too(self):
        terminal = read(os.path.join(STATIC, "theme", "terminal.css"))
        self.assertIn('& .m-find::before { --i: image-set(url("icons/tool-search.png")', terminal)
        self.assertIn("& .m-find svg { display: none; }", terminal)

    def test_every_token_used_is_defined(self):
        terminal = read(os.path.join(STATIC, "theme", "terminal.css"))
        defined = set(re.findall(r"(--[a-z0-9-]+):", self.root + terminal))  # with the Terminal style's own
        used = set(re.findall(r"var\((--[a-z0-9-]+)", self.css + terminal))
        self.assertEqual(used - defined, set())
        self.assertEqual(defined - used, set())

    def test_pages_share_the_chat_column(self):
        for rule in (".page-inner { max-width: 780px;", ".set-body { max-width: 780px;", ".page-inner.chatw { max-width: 780px;"):
            self.assertIn(rule, self.css)
        head = self.css[self.css.index(".set-head-inner {"):].split("\n")[0]  # a page's header runs full width, like an agent's
        self.assertNotIn("max-width", head)
        self.assertIn("padding: 16px 20px 0;", head)  # its edge lines up with the agent header's 20 px
        pages = read(os.path.join(STATIC, "pages.js"))
        for title in ('"Claude policy"),', '"Pull requests"),'):
            self.assertIn(title, pages[pages.index("const pageHead"):])

    def test_every_classic_icon_is_served(self):
        from cilly.server import _STATIC_FILES as STATIC_FILES
        css = read(os.path.join(STATIC, "theme", "classic.css"))
        urls = set(re.findall(r'url\("(phosphor/[a-z-]+\.svg)"\)', css))
        self.assertGreater(len(urls), 20)
        for u in urls:
            self.assertEqual(STATIC_FILES["/theme/" + u][1], "image/svg+xml", u)
            self.assertTrue(os.path.isfile(os.path.join(STATIC, "theme", u)), u)

    def test_the_terminal_style_never_touches_classic(self):
        css = re.sub(r"/\*.*?\*/", "", read(os.path.join(STATIC, "theme", "terminal.css")), flags=re.S)
        depth, top = 0, []
        for m in re.finditer(r"([^{}]*)([{}])", css):  # every rule at the top is the Terminal scope, a keyframes or a media query
            if m.group(2) == "{":
                if depth == 0:
                    top.append(m.group(1).strip())
                depth += 1
            else:
                depth -= 1
        self.assertEqual(depth, 0)
        for sel in top:
            self.assertTrue(sel == ':root[data-style="terminal"]' or sel.startswith(("@keyframes", "@media")), sel)
        for sel in re.findall(r"@media[^{]*\{\s*([^{]+)\{", css):
            self.assertTrue(sel.strip().startswith(':root[data-style="terminal"]'), sel)
        # colors only from the tokens (black shadows aside), and every picture is served
        self.assertEqual([c for c in re.findall(r"#[0-9a-fA-F]{3,8}\b", css) if c != "#000"], [])
        from cilly.server import _STATIC_FILES as STATIC_FILES
        urls = re.findall(r'url\("([^"]+)"\)', css)
        self.assertGreater(len(urls), 30)
        for u in urls:
            self.assertIn("/theme/" + u, STATIC_FILES)

    def test_no_color_outside_the_tokens(self):
        rest = re.sub(r"@font-face[^}]*}", "", self.rest)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", rest), [])
        self.assertEqual([c for c in re.findall(r"rgba?\([^)]*\)", rest) if not c.startswith("rgba(0, 0, 0,")], [])

    def test_touch_screens_get_44_px_targets(self):
        block = re.search(r"@media \(pointer: coarse\), \(max-width: 767px\) \{(.*?)\n\}", self.css, re.S).group(1)
        grown = re.search(r":is\(([^)]*)\)::after", block).group(1)  # one list of small controls whose target grows around them
        for sel in (".chip", ".link", ".fb-sort"):
            self.assertIn(sel, grown)
        for sel in (".btn", ".tab", ".icon-btn", ".switch::before", ".seg button", ".crumb", ".agent-chip", ".agent-sub"):
            self.assertIn(sel, block)
        self.assertIn("min-height: 44px", block)

    def test_the_image_viewer_blurs_the_page_behind_it(self):
        self.assertRegex(self.css, r"\.lightbox \{[^}]*backdrop-filter: blur")
        self.assertRegex(self.css, r"\.lb-foot \{[^}]*grid-template-columns: 1fr auto 1fr")
        self.assertIn(".lb-close {", self.css)

    def test_the_switcher_button_says_go_to_where_there_is_no_keyboard(self):
        self.assertRegex(self.css, r"@media \(hover: none\) \{ \.sb-kbd \.kbd-key \{ display: none; \} \.sb-kbd \.kbd-touch \{ display: inline; \}")

    def test_a_tall_modal_or_sign_in_page_scrolls(self):
        self.assertRegex(self.css, r"\.modal-back \{[^}]*overflow-y: auto")
        self.assertRegex(self.css, r"\.center-page \{[^}]*overflow-y: auto")

    def test_toast_keeps_clear_of_the_phone_bottom_bar(self):
        self.assertRegex(self.css, r"\.toasts \{ top: calc\(12px \+ env\(safe-area-inset-top\)\); bottom: auto;")

    def test_every_font_is_served(self):
        from cilly.server import _STATIC_FILES as STATIC_FILES
        for url in re.findall(r'url\("(/fonts/[^"]+)"\)', self.css):
            self.assertIn(url, STATIC_FILES)
            self.assertTrue(os.path.isfile(os.path.join(STATIC, STATIC_FILES[url][0])), url)


if __name__ == "__main__":
    unittest.main()


class MarkdownTests(unittest.TestCase):
    """md.js, which the UI tests leave out: loaded here on its own, over the same stand-in DOM."""

    def run_md(self, body: str):
        src = FAKE_DOM + read(os.path.join(STATIC, "app.js")) + "\n" + read(os.path.join(STATIC, "md.js")) + "\n;(async () => {\n" + body + "\n})();"
        r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout)

    def test_code_fences_the_way_models_write_them(self):
        got = self.run_md(r"""
          const show = (src) => renderMarkdown(src).kids.map((k) => k.className === "md-code"
            ? ["code", k.kids[0].kids[0].textContent, k.kids[1].textContent] : [k.className, k.textContent]);
          console.log(JSON.stringify([
            show("```yaml\nkey: v\n```"),                     // plain
            show("yaml```\nkey: v\n```"),                     // the language before the backticks
            show("```yaml key: v```"),                        // open and close on one line
            show("Use this: ```yaml\nkey: v\n```\nThen go."), // a fence at the end of a sentence
            show("```yaml title=config.yml\nkey: v\n```"),    // an info string after the language
            show("Run `ls` and ```a``` now"),                 // inline spans stay inline
            show("```\nno lang\n```"),
          ]));
        """)
        self.assertEqual(got, [
            [["code", "yaml", "key: v"]],
            [["code", "yaml", "key: v"]],
            [["code", "yaml", "key: v"]],
            [["md-p", "Use this:"], ["code", "yaml", "key: v"], ["md-p", "Then go."]],
            [["code", "yaml", "key: v"]],
            [["md-p", "Run ls and a now"]],
            [["code", "code", "no lang"]]])

    def test_verdict_cells_show_as_pills(self):
        got = self.run_md(r"""
          const md = "| a |\n|---|\n" + ["Yes", "no.", "PASSED", "Failed", "ok", "Missing", "done", "Pending.",
            "No practical fit", "Yes, with 32 GB", "Nope", "**Yes**"].map((c) => `| ${c} |`).join("\n");
          const cells = find(renderMarkdown(md), "md-table").kids[1].kids.map((tr) => find(tr, "md-cell"));
          console.log(JSON.stringify(cells.map((c) => c.kids.map((k) => k.tag === "#text" ? k.text : [k.className, k.textContent]))));
        """)
        self.assertEqual(got, [
            [["md-pill ok", "Yes"]], [["md-pill err", "no."]], [["md-pill ok", "PASSED"]], [["md-pill err", "Failed"]],
            [["md-pill ok", "ok"]], [["md-pill err", "Missing"]], [["md-pill ok", "done"]], [["md-pill warn", "Pending."]],
            ["No practical fit"], ["Yes, with 32 GB"], ["Nope"], [["", "Yes"]]])  # bold stays bold, not a pill

    def test_source_lines_are_muted(self):
        got = self.run_md(r"""
          const cls = (src) => renderMarkdown(src).kids[0].className;
          console.log(JSON.stringify(["Source: [Hugging Face](https://huggingface.co/x)", "Sources: a, b", "**Source:** x",
            "source: x", "The source: x", "Resources: x"].map(cls)));
        """)
        self.assertEqual(got, ["md-p md-source"] * 4 + ["md-p", "md-p"])

    def test_code_block_is_one_box_with_the_label_and_copy_inside(self):
        got = self.run_md(r"""
          let copied = null;
          navigator.clipboard = { writeText: async (t) => { copied = t; } };
          const box = renderMarkdown("```bash\nls -la\n```").kids[0], [head, pre] = box.kids, copy = head.kids[1];
          copy.fire("click");
          await new Promise((r) => setTimeout(r, 0));
          const bare = renderMarkdown("```\nx\n```").kids[0].kids[0];
          console.log(JSON.stringify([box.className, box.kids.length, head.className, head.kids.map((k) => [k.tag, k.className, k.textContent]),
            pre.tag, copied, bare.kids[0].textContent]));
        """)
        self.assertEqual(got, ["md-code", 2, "md-code-head", [["span", "md-code-lang", "bash"], ["button", "link", "Copied"]],
                               "pre", "ls -la", "code"])
        css = read(os.path.join(STATIC, "style.css"))
        head = re.search(r"\.md-code-head \{([^}]*)\}", css).group(1)
        self.assertNotIn("background", head)  # no bar of its own: the box's background shows through

    def test_shell_highlighting_leaves_arguments_alone(self):
        got = self.run_md(r"""
          const spans = (code, lang) => highlight(code, lang).filter((k) => typeof k !== "string").map((k) => [k.className, k.textContent]);
          console.log(JSON.stringify([spans("curl -LsSf https://x.sh | sh\nollama run Qwen4-35B --port 8080 # go\nif true; then echo \"hi\"; fi", "bash"),
            spans("String s = Foo.bar(2);", "java")]));
        """)
        self.assertEqual(got[0], [["hl-n", "8080"], ["hl-c", "# go"], ["hl-k", "if"], ["hl-k", "then"], ["hl-k", "echo"],
                                  ["hl-s", '"hi"'], ["hl-k", "fi"]])
        self.assertEqual(got[1], [["hl-t", "String"], ["hl-t", "Foo"], ["hl-f", "bar"], ["hl-n", "2"]])

    def test_task_lists_get_a_checkbox_you_cant_tick(self):
        got = self.run_md(r"""
          const items = (src) => renderMarkdown(src).kids[0].kids.map((li) => [li.className, li.kids[0].tag === "input"
            ? [li.kids[0].attrs.type, li.kids[0].className, li.kids[0].disabled, !!li.kids[0].checked] : null, li.textContent]);
          console.log(JSON.stringify([items("- [ ] write it\n- [x] test it\n  more\n- plain"), items("1. [X] one\n2. [ ] two"),
            renderMarkdown("- [ ] a").kids[0].tag, renderMarkdown("1. [ ] a").kids[0].tag]));
        """)
        self.assertEqual(got, [
            [["md-task", ["checkbox", "md-check", True, False], "write it"], ["md-task", ["checkbox", "md-check", True, True], "test it more"],
             ["", None, "plain"]],
            [["md-task", ["checkbox", "md-check", True, True], "one"], ["md-task", ["checkbox", "md-check", True, False], "two"]],
            "ul", "ol"])

    def test_callouts_get_a_label_and_their_kind(self):
        got = self.run_md(r"""
          const show = (src) => { const q = renderMarkdown(src).kids[0]; return [q.tag, q.className, q.kids.map((k) => k.textContent)]; };
          console.log(JSON.stringify([show("> [!NOTE]\n> Read this."), show("> [!TIP]\n> A **tip**."), show("> [!warning] Careful."),
            show("> [!IMPORTANT]\n> Must."), show("> [!CAUTION]\n> Not one."), show("> Just a quote.")]));
        """)
        self.assertEqual(got, [
            ["blockquote", "md-callout md-callout-note", ["Note", "Read this."]], ["blockquote", "md-callout md-callout-tip", ["Tip", "A tip."]],
            ["blockquote", "md-callout md-callout-warning", ["Warning", "Careful."]], ["blockquote", "md-callout md-callout-important", ["Important", "Must."]],
            ["blockquote", "md-quote", ["[!CAUTION]\nNot one."]], ["blockquote", "md-quote", ["Just a quote."]]])

    def test_outbox_images_show_inline_only_in_their_agents_chat(self):
        got = self.run_md(r"""
          STATE = { agents_list: [{ id: "a1", name: "coder", running: true, state: "ready" }] };
          globalThis.chatThumb = (a, what, path) => el("button", { class: "chat-thumb" }, `${a.id} ${what} ${path}`);
          const show = (src, ctx) => renderMarkdown(src, ctx).kids[0].kids.map((k) => [k.className, k.textContent]);
          const ctx = { agentId: "a1" };
          console.log(JSON.stringify([show("![shot](outbox/shot.png)", ctx), show("![shot](~/outbox/ui/a.JPG)", ctx),
            show("![shot](/home/agent/outbox/b.webp)", ctx), show("![shot](outbox/shot.png)"), show("![shot](outbox/shot.png)", { agentId: "gone" }),
            show("![web](https://example.com/x.png)", ctx), show("![x](outbox/../x.png)", ctx), show("![x](scratch/x.png)", ctx),
            show("![x](outbox/notes.md)", ctx)]));
        """)
        self.assertEqual(got, [
            [["chat-thumb", "a1 outbox shot.png"]], [["chat-thumb", "a1 outbox ui/a.JPG"]], [["chat-thumb", "a1 outbox b.webp"]],
            [["md-img", "[image: shot]"]], [["md-img", "[image: shot]"]], [["md-img", "[image: web]"]],
            [["md-img", "[image: x]"]], [["md-img", "[image: x]"]], [["md-img", "[image: x]"]]])

    def test_links_to_vm_files_open_the_viewer(self):
        got = self.run_md(r"""
          STATE = { agents_list: [{ id: "r", repo: "me/app" }, { id: "s", repo: null }, { id: "q", profile: "research" }] };
          const opened = [];
          globalThis.openFile = (a, what, path) => opened.push([a.id, what, path]);
          const show = (src, id) => [renderMarkdown(src, id && { agentId: id }).kids[0].kids[0]].map((k) => {
            if (k.className === "link md-file") { k.fire("click"); return ["file", k.kids[0].textContent, k.textContent]; }
            return [k.tag, k.className, k.textContent];
          })[0];
          const out = [show("[report](~/outbox/report.md)", "s"), show("[r](outbox/r.txt)", "r"), show("[r](/home/agent/outbox/r.txt)", "q"),
            show("[shot](/attachments/ab12/shot.png)", "s"), show("[notes](~/scratch/notes.txt)", "s"), show("[main](src/main.py)", "r"),
            show("[readme](./README.md)", "r"), show("[up](~/outbox/../secret)", "s"), show("[up](src/../../etc/passwd)", "r"),
            show("[notes](~/scratch/notes.txt)", "r"), show("[notes](~/scratch/notes.txt)", "q"), show("[main](src/main.py)", "s"),
            show("[git](src/.git/config)", "r"), show("[home](~/.ssh/id_rsa)", "s"), show("[report](~/outbox/report.md)"),
            show("[dir](outbox/)", "s")];
          console.log(JSON.stringify([out, opened]));
        """)
        out, opened = got
        self.assertEqual(out[:7], [["file", "md", "mdreport"], ["file", "txt", "txtr"], ["file", "txt", "txtr"], ["file", "png", "pngshot"],
                                   ["file", "txt", "txtnotes"], ["file", "py", "pymain"], ["file", "md", "mdreadme"]])
        self.assertEqual(opened, [["s", "outbox", "report.md"], ["r", "outbox", "r.txt"], ["q", "outbox", "r.txt"], ["s", "attachments", "ab12/shot.png"],
                                  ["s", "scratch", "notes.txt"], ["r", "repo", "src/main.py"], ["r", "repo", "README.md"]])
        for k in out[7:]:  # .., a source the agent doesn't have, .git, other home folders, no agent, a folder: text as before
            self.assertEqual(k[:2], ["span", ""], k)
