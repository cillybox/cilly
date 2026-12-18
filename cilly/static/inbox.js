// cilly UI: the inbox (everything waiting on you, across agents) and its review page.
// One-click actions in the popover are deliberately limited: "Allow" there means this
// agent only, findings and handoffs always go through the review page (they are untrusted text),
// and a research question is approved from the list only when you can see all of it.
"use strict";

const INBOX = { items: [], count: 0, loaded: false, filter: "" };
// A handoff the project let through: a record, nothing to decide
const DONE_TAG = ["Sent without review", "ok"];
const KIND = { questions: ["Questions", "accent"], review: ["Review", "accent"], research: ["Research request", "accent"], network: ["Network", "err"], findings: ["Findings", "warn"],
  note: ["Project note", "ok"], backlog: ["Backlog", "ok"], device: ["Device", "lavender"], schedule: ["Follow-up", "accent"],
  handoff: ["Handoff", "accent"], new_agent: ["New agent", "lavender"], stuck: ["Stuck", "warn"], worker: ["Worker", "lavender"] };
// Who an item is from, for the line above its title
function itemFrom(it) {
  if (it.kind === "device") return "A new device";
  if (it.kind === "note") return `${it.agent ? agentName(it.agent) : "An agent"} · ${it.project_name}`;
  if (it.kind === "stuck") return it.project_name;
  return agentName(it.agent);
}
// The filter: everything, or one project's items (the chips only show projects that have some)
function inboxItems() { return INBOX.filter ? INBOX.items.filter((it) => it.project === INBOX.filter) : INBOX.items; }
function inboxFilter(rerender) {
  const ids = [...new Set(INBOX.items.map((it) => it.project).filter((p) => p && projectById(p)))];
  if (INBOX.filter && !ids.includes(INBOX.filter)) INBOX.filter = "";
  if (!ids.length) return "";
  return seg([["", "All"], ...ids.map((p) => [p, projectName(p)])], INBOX.filter, (v) => { INBOX.filter = v; rerender(); }, "small wrap inbox-filter");
}
// What Allow does on a blocked-site item: this agent only, or why it isn't offered
function allowNote(it) {
  if (it.kind !== "network" || it.fixable === false) return "";
  return el("div", { class: "muted small" }, canAllow(it) ? `Allow is for ${agentName(it.agent)} only.` : PORTS_NOTE);
}
const emptyInbox = () => el("div", { class: "empty-chat" }, "Nothing waiting on you.", el("div", { class: "muted" }, "Questions, blocked sites and findings from your agents show up here."));
const SHORT_Q = 600;  // longer questions are approved from the review page, where you see all of it

async function pollInbox() {
  try {
    const r = await api("GET", "/api/inbox");
    const items = isOwner() ? r.items : r.items.filter((it) => it.kind !== "device");  // a paired device can't approve devices
    Object.assign(INBOX, { items, count: r.count - (r.items.length - items.length), loaded: true });
    noteHolds(items.filter((it) => it.kind === "network"));
  } catch (e) { return; }
  renderInboxBadge();
  checkInboxNotify();
  if (POP?.inbox) renderInboxList(POP.node.querySelector(".inbox-list"));
  if (UI.view === "review") VIEWS.review.update();
  if (UI.view === "inbox") VIEWS.inbox.update();
  if (UI.view === "agent") VIEWS.agent.update();  // the allow/deny bar above the message box
}
function renderInboxBadge() {
  const b = $("sb-inbox-count");
  if (!b) return;
  b.textContent = String(INBOX.count);
  b.hidden = !INBOX.count;
  $("sb-show-dot").hidden = !INBOX.count;
  const m = $("m-inbox-count");
  if (m) { m.textContent = String(INBOX.count); m.hidden = !INBOX.count; $("m-nav-inbox")?.setAttribute("aria-label", INBOX.count ? `Inbox, ${INBOX.count} waiting` : "Inbox"); }
}
function itemTitle(it) {
  if (it.kind === "questions") return it.questions.length === 1 ? it.questions[0].question : `${it.questions.length} questions for you`;
  if (it.kind === "review") return `${agentName(it.agent)} asks you to review: ${it.review.title}`;
  if (it.kind === "device") return `Pair ${it.name}?`;
  if (it.kind === "note") return `Add a note to ${it.project_name}?`;
  if (it.kind === "backlog") return it.check ? `${agentName(it.agent)} says it did this` : "Add to its backlog?";
  if (it.kind === "schedule") return `${agentName(it.agent)} wants to wake ${it.when_text}`;
  if (it.kind === "network" && (it.fixable === false || !canAllow(it))) return `Blocked ${it.host}:${it.port}`;  // a phone can't allow that port
  if (it.kind === "network") return `Allow ${it.host}${it.port === 443 ? "" : ":" + it.port}?`;
  if (it.kind === "findings") return it.for_agent ? `Forward findings to ${agentName(it.for_agent)}?` : `Findings from ${agentName(it.agent)}`;
  if (it.kind === "new_agent") return `${agentName(it.agent)} asks for a new agent: ${it.role || it.name}`;
  if (it.kind === "worker") return `${agentName(it.agent)} wants a worker agent: ${it.role || it.name}`;
  if (it.kind === "handoff" && it.done) return it.reply_to ? `${agentName(it.agent)} replied to ${agentName(it.to)}`
    : `${agentName(it.agent)} sent ${it.files.length ? plural(it.files.length, "file") : "a message"} to ${agentName(it.to)}`;
  if (it.kind === "handoff") return it.reply_to ? `${agentName(it.agent)} replies to ${agentName(it.to)}`
    : `${agentName(it.agent)} wants to send ${it.files.length ? plural(it.files.length, "file") : "a message"} to ${agentName(it.to)}`;
  return it.text.split("\n").find((l) => l.trim())?.slice(0, 140) || it.name;
}
// In the lists: a question short enough to read is shown in full, so its title doesn't repeat it
function shownInFull(it) { return it.kind === "research" && it.text.length <= SHORT_Q; }
function listTitle(it) {
  return shownInFull(it) ? `Send this question to ${it.research_agent ? agentName(it.research_agent) : "a research agent"}?` : itemTitle(it);
}
function itemSummary(it) {
  if (it.kind === "questions") return it.questions.map((q) => q.header).join(", ");
  if (it.kind === "review") return it.review.note.slice(0, 300) || [it.review.images.length ? plural(it.review.images.length, "image") : "",
    it.review.files.length ? plural(it.review.files.length, "file") : ""].filter(Boolean).join(" and ");
  if (it.kind === "device") return `Check that it shows the code ${pairCode(it.code)}`;
  if (it.kind === "note") return `${it.agent ? agentName(it.agent) : "An agent"} suggests it for every agent in ${it.project_name}.`;
  if (it.kind === "backlog") return it.check ? "Confirm it to mark it done, or open it again." : `${agentName(it.agent)} suggests it for its backlog.`;
  if (it.kind === "schedule") return "Nothing is scheduled until you approve it. Times are this PC's local time.";
  if (it.kind === "network") return `Blocked ${it.count} time${it.count > 1 ? "s" : ""}${it.reason ? ` (${it.reason})` : ""}`;
  if (it.kind === "findings") return `${plural(it.files.length, "file")} answering “${it.name || it.question.slice(0, 80)}”. Untrusted text from the open web.`
    + (it.left_out ? ` ${leftOut(it.left_out)}` : "");
  if (it.kind === "handoff" && it.done) return it.reply_to ? `Its answer to handoff ${it.reply_to}.` : it.why;
  if (it.kind === "handoff") return it.reply_to ? `Its answer to handoff ${it.reply_to}. Text from an agent, so check what it says.` : it.why;
  if (it.kind === "new_agent") return it.why;
  if (it.kind === "stuck") return [it.goal ? `Goal: ${it.goal}` : "", it.progress.total ? `${it.progress.done} of ${it.progress.total} done` : ""].filter(Boolean).join(" · ");
  if (it.kind === "worker") return it.wait ? `Waits because ${it.wait}. ${it.why}` : it.why;
  const ra = it.research_agent ? agentName(it.research_agent) : null;
  return `${agentName(it.agent)} wants to ask ${ra || "a research agent"} a web question${it.error ? `. The last try failed with ${it.error}` : ""}`;
}

// ---- popover ----
function openInbox() {
  if (isPhone()) { go("inbox"); return; }
  const node = el("div", { class: "inbox-pop" },
    el("div", { class: "row nowrap" }, el("strong", {}, "Inbox"), el("span", { class: "muted grow inbox-count" }), el("button", { class: "link", onclick: closePop }, "Close")),
    el("div", { class: "inbox-list" }));
  const anchor = $("sb-inbox");
  if (!openPop(anchor, node, { width: 420 })) return;
  // anchored to the right of the sidebar (or the left edge when it's hidden)
  const sb = $("sidebar"), sbVisible = sb.offsetWidth > 0;
  node.style.left = (sbVisible ? sb.getBoundingClientRect().right + 8 : window.innerWidth > 900 ? 56 : 12) + "px";
  node.style.top = "116px";  // below the page header and its tabs
  POP.inbox = true;
  renderInboxList(node.querySelector(".inbox-list"));
  pollInbox();
}
function renderInboxList(list) {
  if (!list) return;
  const cnt = list.parentElement.querySelector(".inbox-count");
  cnt.textContent = INBOX.count ? `${INBOX.count} waiting on you` : "";
  if (!INBOX.loaded) { list.replaceChildren(el("div", { class: "muted" }, "Loading…")); return; }
  if (!INBOX.items.length) { list.replaceChildren(emptyInbox()); return; }
  const filter = inboxFilter(() => renderInboxList(list));
  list.replaceChildren(filter, ...paged("inbox", inboxItems(), inboxCard));
}
// The inbox card, in the popover and on the phone's page. One-tap actions are limited: Allow means this agent only, a research
// question is approved here only when it's short enough to read in full, and findings are
// never forwarded from here (both buttons open the review page).
function inboxCard(it) {
  const [label, cls] = it.done ? DONE_TAG : KIND[it.kind];
  const btn = (text, fn, primary) => el("button", { class: "btn" + (primary ? " primary" : ""), onclick: (e) => { e.stopPropagation(); fn(); } }, text);
  const open = () => it.kind === "questions" ? answerAsk(it) : it.kind === "review" ? openReview(it) : review(it.key);
  let acts;
  if (it.kind === "questions") acts = [btn("Answer", open, true)];
  else if (it.kind === "review") acts = [btn("Review", open, true)];
  else if (it.kind === "network") acts = it.fixable === false ? [btn("Dismiss", () => dismissDenial(it))]
    : canAllow(it) ? [btn("Deny", () => dismissDenial(it)), btn(allowLabel(it), () => allowHost(it, siteFor(it), "agent"), true)]
    : [btn("Dismiss", () => dismissDenial(it))];
  else if (it.kind === "research") acts = [btn("Deny", () => dismissRequest(it)),
    it.research_agent && it.text.length <= SHORT_Q ? btn("Approve", () => approveRequest(it), true) : btn("Review", open, true)];
  else if (it.kind === "note") acts = isOwner() ? [btn("Deny", () => decideNote(it, false)), btn("Add note", () => decideNote(it, true), true)] : [btn("Review", open)];
  else if (it.kind === "backlog") acts = !isOwner() ? [btn("Review", open)] : it.check ? [btn("Reopen", () => decideBacklog(it, false)), btn("Confirm", () => decideBacklog(it, true), true)]
    : [btn("Dismiss", () => decideBacklog(it, false)), btn("Add", () => decideBacklog(it, true), true)];
  else if (it.kind === "schedule") acts = isOwner() ? [btn("Dismiss", () => decideSchedule(it, false)), btn("Approve", () => decideSchedule(it, true), true)] : [btn("Review", open)];
  else if (it.kind === "device") acts = [btn("Deny", () => decideDevice(it, false)), btn("Review", open, true)];  // pair where the whole code shows
  else if (it.kind === "handoff" && it.done) acts = [btn("Dismiss", () => decideHandoff(it, false)), btn("View", open)];
  else if (it.kind === "handoff") acts = [btn("Dismiss", () => decideHandoff(it, false)), btn("Review", open, true)];  // sent from the review page
  else if (it.kind === "new_agent") acts = isOwner() ? [btn("Dismiss", () => decideNewAgent(it, false)), btn("Review", open, true)] : [btn("Review", open)];  // created from the review page
  else if (it.kind === "stuck") acts = isOwner() ? [btn("Dismiss", () => dismissStuck(it)), btn("Review", open, true)] : [btn("Review", open)];
  // a phone has room for two: tapping the card opens the review
  else if (it.kind === "worker") acts = !isOwner() ? [btn("Review", open)] : [btn("Dismiss", () => decideWorker(it, false)), isPhone() ? "" : btn("Review", open),
    btn("Approve", () => decideWorker(it, true), true)].filter(Boolean);
  else acts = [btn("Dismiss", () => dismissFindings(it)), btn("Review", open, true)];  // forwarding is on the review page
  const card = el("div", { class: isPhone() ? "m-card" : "inbox-item", role: "button", tabindex: 0, onclick: open },
    el("div", { class: "row nowrap small" }, el("span", { class: "tag " + cls }, label), el("span", { class: "muted ellipsis grow" }, itemFrom(it)),
      it.kind === "network" ? holdTag(it.agent, it) : "", it.kind === "backlog" ? priorityTag(it) : "", el("span", { class: "dim" }, ago(it.created))),
    el("div", { class: "title" }, listTitle(it)),
    // a question you can approve from here is shown whole, like on the desktop
    shownInFull(it) || ["note", "backlog", "schedule"].includes(it.kind) ? el("div", { class: "q-full" }, it.text) : el("div", { class: "muted clamp2" }, itemSummary(it)),
    allowNote(it),
    it.kind === "research" && it.text.length > SHORT_Q ? el("div", { class: "warn" }, "This question is long, so approve it from the review page, where you can read all of it.") : "",
    it.kind === "research" && !it.research_agent ? el("div", { class: "warn" }, "No research agent is linked yet. Pick one on the review page.") : "",
    el("div", { class: "m-acts" }, acts));
  card.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === card) open(); });
  return card;
}

// ---- actions ----
async function act(fn, ok) {
  try { await fn(); toast(ok); } catch (e) { toast(e.message, true); return false; }
  await Promise.all([loadState(), pollInbox()]);
  return true;
}
const approveRequest = (it, text) => act(() => api("POST", `/api/agents/${it.agent}/requests/${it.id}/approve`, text ? { text } : {}),
  `Approved and sent to ${it.research_agent ? agentName(it.research_agent) : "the research agent"}`);
const dismissRequest = (it) => act(() => api("POST", `/api/agents/${it.agent}/requests/${it.id}/dismiss`, {}), "Denied");
const dismissDenial = (it) => act(() => api("POST", `/api/agents/${it.agent}/denials/dismiss`, { host: it.host, port: it.port }),
  it.fixable === false ? `Dismissed ${it.host}` : `Denied ${it.host}`);
const decideNote = (it, add, text) => act(() => api("POST", `/api/projects/${it.project}/notes/${it.id}/${add ? "approve" : "dismiss"}`, text ? { text } : {}),
  add ? `Added to the ${it.project_name} notes` : "Note dismissed");
// a suggested item is added or dismissed; one an agent says it did is confirmed (done) or opened again
const decideBacklog = (it, yes, text) => act(() => api("POST", `/api/agents/${it.agent}/backlog/${it.id}/${it.check ? (yes ? "done" : "reopen") : (yes ? "approve" : "dismiss")}`, text ? { text } : {}),
  it.check ? (yes ? "Marked done" : "Open again") : yes ? "Added to the backlog" : "Dismissed");
// only the owner gets device items (the server leaves them out for a paired device, and refuses its approve)
const decideDevice = (it, ok) => act(() => api("POST", `/api/devices/pending/${it.id}/${ok ? "approve" : "deny"}`, {}), ok ? `Paired ${it.name}` : "Pairing denied")
  .then((r) => { refreshPaired(); return r; });
const decideSchedule = (it, yes, prompt) => act(() => api("POST", `/api/agents/${it.agent}/schedule-proposals/${it.id}/${yes ? "approve" : "dismiss"}`, prompt ? { prompt } : {}),
  yes ? `Scheduled for ${agentName(it.agent)}` : "Follow-up dismissed");
const decideHandoff = (it, yes, to) => act(() => api("POST", `/api/agents/${it.agent}/handoffs/${it.id}/${yes ? "approve" : "dismiss"}`, to ? { to } : {}),
  yes ? `Sent to ${agentName(to || it.to)}` : it.done ? "Removed from the inbox" : it.reply_to ? "Reply dismissed" : "Handoff dismissed");
// only the owner may create or dismiss it (a paired device only reads it)
const decideNewAgent = (it, yes, body) => act(() => api("POST", `/api/agents/${it.agent}/new-agents/${it.id}/${yes ? "create" : "dismiss"}`, body || {}),
  yes ? `Created ${body?.name || it.name}` : "New agent dismissed");
// the check waits as long again before it says so
const dismissStuck = (it) => act(() => api("POST", `/api/projects/${it.project}/stuck/dismiss`, {}), "Dismissed");
const decideWorker = (it, yes) => act(() => api("POST", `/api/agents/${it.agent}/workers/${it.id}/${yes ? "approve" : "dismiss"}`, {}),
  yes ? `Started a worker for ${agentName(it.agent)}` : "Worker dismissed");
const dismissFindings = (it) => act(() => api("POST", `/api/agents/${it.agent}/deliveries/${it.id}/dismiss`, {}), "Findings dismissed");
async function allowHost(it, host, scope) {
  if (scope === "global" && !(await confirmModal(`Allow ${host} for all coding agents?`, "It's added to the global egress allowlist.", "Allow everywhere"))) return false;
  return act(() => api("POST", `/api/agents/${it.agent}/allow`, { host, scope }), scope === "global" ? `Allowed ${host} everywhere` : `Allowed ${host} for ${agentName(it.agent)}`);
}

// ---- review page ----
function review(key) { closePop(); go("review", { reviewKey: key, reviewFrom: UI.view === "review" ? UI.reviewFrom : { view: UI.view, agentId: UI.agentId, tab: UI.tab } }); }
VIEWS.review = {
  mount(main) {
    const page = el("div", { class: "page" }), inner = el("div", { class: "page-inner review" });
    page.append(inner); main.append(page);
    VIEWS.review.p = { inner, key: null };
    if (!INBOX.loaded) pollInbox();
  },
  update() {
    const P = VIEWS.review.p;
    if (!P) return;
    const it = INBOX.items.find((x) => x.key === UI.reviewKey);
    if (P.key === UI.reviewKey && (it || P.handled)) return;  // don't rebuild under your hands
    const back = isPhone() ? el("button", { class: "link", onclick: () => go("inbox") }, "← Inbox")
      : el("button", { class: "link", onclick: () => { const f = UI.reviewFrom || { view: "new" }; go(f.view, f); setTimeout(openInbox); } }, "← Back to inbox");
    if (!it) {
      if (!INBOX.loaded) return;
      P.handled = true; P.key = UI.reviewKey;
      P.inner.replaceChildren(back, el("div", { class: "empty-chat" }, "This item has been handled."));
      return;
    }
    P.key = UI.reviewKey; P.handled = false;
    const [label, cls] = it.done ? DONE_TAG : KIND[it.kind];
    const parts = [back,
      el("div", { class: "row" }, el("span", { class: "tag " + cls }, label), el("span", { class: "muted" }, `from ${it.kind === "device" ? "a new device" : itemFrom(it)}, ${ago(it.created)}`)),
      el("h1", { class: "review-title" }, itemTitle(it)), it.kind === "stuck" ? "" : el("div", { class: "muted pretty" }, itemSummary(it))];  // a stuck one shows its parts below
    let actions;
    if (it.kind === "research") actions = reviewResearch(it, parts);
    else if (it.kind === "network") actions = reviewNetwork(it, parts);
    else if (it.kind === "note") actions = reviewNote(it, parts);
    else if (it.kind === "backlog") actions = reviewBacklog(it, parts);
    else if (it.kind === "device") actions = reviewDevice(it, parts);
    else if (it.kind === "schedule") actions = reviewSchedule(it, parts);
    else if (it.kind === "handoff") actions = reviewHandoff(it, parts);
    else if (it.kind === "new_agent") actions = reviewNewAgent(it, parts);
    else if (it.kind === "stuck") actions = reviewStuck(it, parts);
    else if (it.kind === "worker") actions = reviewWorker(it, parts);
    else actions = reviewFindings(it, parts);
    const ctxAgent = it.kind === "findings" ? it.for_agent : it.agent;
    if (ctxAgent && agentById(ctxAgent)) parts.push(contextCard(ctxAgent));
    parts.push(el("div", { class: "row review-actions" }, el("span", { class: "grow" }), ...actions));
    P.inner.replaceChildren(...parts);
  },
};
function done(ok) { if (ok !== false) { VIEWS.review.p.handled = true; VIEWS.review.p.key = null; VIEWS.review.update(); } }

function reviewResearch(it, parts) {
  const ca = agentById(it.agent), researchers = (STATE.agents_list || []).filter((x) => x.profile === "research");
  const q = el("textarea", { class: "editor", rows: Math.min(14, Math.max(4, it.text.split("\n").length + 1)), spellcheck: true, value: it.text, "aria-label": "Question" });
  const sel = el("select", { class: "select" }, researchers.length ? researchers.map((r) => el("option", { value: r.id }, r.name)) : el("option", { value: "" }, "No research agents yet"));
  if (it.research_agent) sel.value = it.research_agent;
  parts.push(
    el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "title grow" }, "Question that will leave the sandbox"),
      el("span", { class: "muted" }, it.name)),
      el("div", { class: "card-body stack tight" }, q, el("div", { class: "muted" }, "This goes to an open-web agent. Remove anything that shouldn't leave the sandbox."))),
    el("div", { class: "kv-grid review-kv" }, el("span", { class: "muted" }, "Answered by"), sel,
      el("span", { class: "muted" }, "Answer delivered"), el("span", {}, `Read-only to /inbox/ on ${ca ? ca.name : "the agent"}. Findings come back here for review first, unless YOLO is on.`),
      el("span", { class: "muted" }, "Request name"), el("code", {}, it.name || "None")));
  const approve = el("button", { class: "btn accent", disabled: !researchers.length, onclick: async () => {
    approve.disabled = true;
    if (sel.value && sel.value !== ca?.research_agent) {
      try { await api("POST", `/api/agents/${it.agent}/link`, { research_agent: sel.value, auto: !!ca?.research_auto }); }
      catch (e) { toast(e.message, true); approve.disabled = false; return; }
    }
    const text = q.value.trim();
    if (!text) { toast("The question is empty.", true); approve.disabled = false; return; }
    done(await approveRequest({ ...it, research_agent: sel.value }, text !== it.text.trim() ? text : null));
  } }, isPhone() ? "Approve and send" : "Approve");  // the phone's full-width bar has room to say it
  return [el("button", { class: "btn", onclick: async () => done(await dismissRequest(it)) }, "Deny"), approve];
}
// The code is the whole check, so it's all this page shows: no context and no note
function reviewDevice(it, parts) {
  parts.splice(3, 1, el("div", { class: "muted pretty" }, "A browser wants to use your agents and inbox."));
  parts.push(el("div", { class: "card stack pair-review" }, el("span", { class: "muted" }, "Check that the device shows this code"),
    el("span", { class: "pair-code mono" }, pairCode(it.code)),
    el("span", { class: "desc pretty" }, `If it doesn't match, deny it. ${PAIRED_SHORT} You can revoke it anytime in Settings, Devices.`), pairedLists()));
  return [el("button", { class: "btn", onclick: async () => done(await decideDevice(it, false)) }, "Deny"),
    el("button", { class: "btn accent", onclick: async () => done(await decideDevice(it, true)) }, "Pair")];
}
function reviewNote(it, parts) {
  const p = projectById(it.project);
  const t = el("textarea", { class: "editor", rows: 3, value: it.text, "aria-label": "Note", maxlength: 500 });
  parts.push(
    el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "title grow" }, "The suggested note"),
      el("span", { class: "muted" }, "edit it before adding")), el("div", { class: "card-body stack tight" }, t,
      el("div", { class: "muted pretty" }, `Added notes go into CLAUDE.md for every coding agent in ${it.project_name}. Text from an agent, so check what it says.`))),
    p?.notes.length ? el("div", { class: "card stack tight" }, el("span", { class: "muted" }, "Notes the project has now"),
      ...p.notes.map((n) => el("div", { class: "note-row" }, n.text))) : "");
  if (!isOwner()) return [el("span", { class: "muted" }, "Add it from your PC.")];
  return [el("button", { class: "btn", onclick: async () => done(await decideNote(it, false)) }, "Deny"),
    el("button", { class: "btn accent", onclick: async () => done(await decideNote(it, true, t.value.trim() !== it.text.trim() ? t.value : null)) }, "Add note")];
}
function reviewBacklog(it, parts) {
  const t = el("textarea", { class: "editor", rows: 3, value: it.text, "aria-label": "Backlog item", maxlength: 500, readOnly: it.check });
  parts.push(el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "title grow" }, it.check ? "The item" : "The suggested item"),
    it.check ? "" : el("span", { class: "muted" }, "edit it before adding")), el("div", { class: "card-body stack tight" }, t,
    el("div", { class: "muted pretty" }, it.check ? "Check the agent's work in its chat before you confirm it."
      : `Items wait in the backlog of ${agentName(it.agent)} until you send one to it. Text from an agent, so check what it says.`))));
  if (!isOwner()) return [el("span", { class: "muted" }, "Decide it from your PC.")];
  if (it.check) return [el("button", { class: "btn", onclick: async () => done(await decideBacklog(it, false)) }, "Reopen"),
    el("button", { class: "btn accent", onclick: async () => done(await decideBacklog(it, true)) }, "Confirm")];
  return [el("button", { class: "btn", onclick: async () => done(await decideBacklog(it, false)) }, "Dismiss"),
    el("button", { class: "btn accent", onclick: async () => done(await decideBacklog(it, true, t.value.trim() !== it.text.trim() ? t.value : null)) }, "Add to backlog")];
}
// What the project is for, how far it is, when something last moved, and its open items to send now
function reviewStuck(it, parts) {
  const owner = isOwner();
  const row = (o) => {
    const a = agentById(o.agent);
    return el("div", { class: "note-row backlog-row" + (o.id === it.item ? " stuck-item" : "") },
      el("div", { class: "grow stack0" }, el("span", { class: "pretty" }, priorityTag(o), o.text), el("span", { class: "small muted" }, a ? a.name : "")),
      owner && a ? doNowButton(a, { id: o.id, text: o.text, state: "open" }) : "");
  };
  parts.push(
    el("div", { class: "kv-grid review-kv" },
      el("span", { class: "muted" }, "Goal"), it.goal ? el("span", { class: "pretty" }, it.goal) : el("span", { class: "muted" }, "Not set"),
      el("span", { class: "muted" }, "Progress"), it.progress.total ? progressMeter(it.progress) : el("span", { class: "muted" }, "No backlog items"),
      el("span", { class: "muted" }, "Last activity"), el("span", {}, ago(it.last))),
    el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "title grow" }, "Open items"), el("span", { class: "muted" }, String(it.open.length))),
      ...(it.open.length ? paged(`stuck:${it.project}`, it.open, row, { wrap: (b) => el("div", { class: "note-row" }, b) }) : [el("div", { class: "note-row muted" }, "Nothing open.")])));
  const openProject = el("button", { class: "btn", onclick: () => go("project", { projectId: it.project }) }, "Open project");
  if (!owner) return [openProject];
  return [openProject, el("button", { class: "btn accent", onclick: async () => done(await dismissStuck(it)) }, "Dismiss")];
}
function reviewSchedule(it, parts) {
  const t = el("textarea", { class: "editor", rows: Math.min(12, Math.max(3, it.text.split("\n").length + 1)), value: it.text, "aria-label": "Message", maxlength: 4000 });
  parts.push(el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "title grow" }, "The message it will get"),
    el("span", { class: "muted" }, "edit it before approving")), el("div", { class: "card-body stack tight" }, t,
    el("div", { class: "muted pretty" }, `Approved, it goes to ${agentName(it.agent)} ${it.when_text} as a normal message, after any turn that's running. `
      + "It's listed in Settings, under Schedules. Text from an agent, so check what it says."))));
  if (!isOwner()) return [el("span", { class: "muted" }, "Decide it from your PC.")];
  return [el("button", { class: "btn", onclick: async () => done(await decideSchedule(it, false)) }, "Dismiss"),
    el("button", { class: "btn accent", onclick: async () => done(await decideSchedule(it, true, t.value.trim() !== it.text.trim() ? t.value : null)) }, "Approve")];
}
const ROUTE_CODES = new Set(["route", "route_down"]);  // the route failed, not the allowlist
function reviewNetwork(it, parts) {
  if (it.fixable === false) {
    parts.push(el("div", { class: "card stack" },
      el("div", { class: "row" }, el("span", { class: "muted" }, `Port ${it.port}, ${it.count} attempt${it.count > 1 ? "s" : ""}, last at ${fmtTime(it.created)}`)),
      el("div", { class: "pretty" }, ROUTE_CODES.has(it.code)
        ? "The agent's route couldn't reach it, so nothing went out. With Tor, the next try goes through another exit and usually works. If it keeps failing, check the route in Settings → Network."
        : "Allowing the host wouldn't help. The address is on your own network or in Never reach, or the open web doesn't reach that port."),
      el("pre", { class: "block" }, (it.lines || []).join("\n") || "None")),
      el("div", { class: "muted pretty" }, "The agent's Logs tab shows what it was doing at the time."));
    return [el("button", { class: "btn", onclick: async () => done(await dismissDenial(it)) }, "Dismiss")];
  }
  let scope = "agent";
  const host = el("input", { class: "input mono", value: siteFor(it), spellcheck: false, title: "Edit to a wildcard like *.example.com", "aria-label": "Site" });
  const allow = el("button", { class: "btn accent", onclick: async () => done(await allowHost(it, host.value.trim(), scope)) });
  const portNote = el("div", { class: "muted" }, PORTS_NOTE);
  const follow = () => { const v = host.value.trim(); allow.textContent = siteLabel(v); allow.disabled = !mayAllow(v); portNote.hidden = mayAllow(v); };
  host.addEventListener("input", follow);
  follow();
  parts.push(
    el("div", { class: "card stack" },
      el("div", { class: "field" }, el("span", { class: "label" }, "Site (edit to a wildcard like *.example.com)"), host),
      el("div", { class: "row" }, el("span", { class: "muted" }, `Port ${it.port}, ${it.count} attempt${it.count > 1 ? "s" : ""}, last at ${fmtTime(it.created)}`),
        holdTag(it.agent, it)),
      portNote,
      isOwner() ? el("div", { class: "field" }, el("span", { class: "label" }, "Allow for"),
        seg([["agent", `Only ${agentName(it.agent)}`], ["global", "All agents (allowlist)"]], scope, (v) => { scope = v; }))
        : el("div", { class: "muted" }, `Allow is for ${agentName(it.agent)} only (all agents is on your PC).`)),
    el("div", { class: "field" }, el("span", { class: "label" }, "Denied requests (egress proxy log)"), el("pre", { class: "block" }, (it.lines || []).join("\n") || "None")),
    el("div", { class: "muted pretty" }, "The agent's Logs tab shows what it was doing at the time."));
  return [el("button", { class: "btn", onclick: async () => done(await dismissDenial(it)) }, "Deny"),
    allow];
}
function reviewFindings(it, parts) {
  const coders = (STATE.agents_list || []).filter((x) => x.profile !== "research");
  const to = el("select", { class: "select" }, coders.length ? coders.map((c) => el("option", { value: c.id }, c.name)) : el("option", { value: "" }, "No coding agents yet"));
  if (it.for_agent) to.value = it.for_agent;
  let notify = true;
  const body = el("div", {}, el("div", { class: "card-body muted" }, "loading…"));
  api("GET", `/api/agents/${it.agent}/deliveries/${it.id}`).then((r) => {
    body.replaceChildren(...r.files.map((f) => el("div", {}, el("div", { class: "card-head mono warn" }, f.path), fileBody(f))));
  }).catch((e) => body.replaceChildren(el("div", { class: "card-body err" }, e.message)));
  parts.push(
    it.question ? el("div", { class: "card stack tight" }, el("span", { class: "muted" }, "The question"), el("div", { class: "q-full" }, it.question)) : "",
    el("div", { class: "card flush warn" }, el("div", { class: "card-head" }, el("span", { class: "grow" }, "Untrusted findings from the open web. Review them before forwarding.")), body),
    el("div", { class: "card row nowrap forward-card" }, el("div", { class: "grow stack tight" }, el("span", { class: "title" }, "Forward to"),
      el("span", { class: "desc" }, "Delivered read-only to the agent's /inbox/.")),
      to, el("span", { class: "muted" }, "Tell it to continue"), sw(true, (on, b) => { notify = on; setSw(b, on); })));
  return [el("button", { class: "btn", onclick: async () => done(await dismissFindings(it)) }, "Dismiss"),
    el("button", { class: "btn accent", disabled: !coders.length, onclick: async () => {
      done(await act(() => api("POST", `/api/agents/${it.agent}/deliveries/${it.id}/forward`, { to: to.value, notify }), `Forwarded to ${agentName(to.value)}`));
    } }, "Forward")];
}
// The files go read-only to the receiver's /inbox/, with a message saying who sent them and why
function reviewHandoff(it, parts) {
  const coders = (STATE.agents_list || []).filter((x) => x.profile !== "research" && x.id !== it.agent);
  const to = el("select", { class: "select", "aria-label": "Send to" }, coders.length ? coders.map((c) => el("option", { value: c.id }, c.name)) : el("option", { value: "" }, "No other coding agents"));
  if (coders.some((c) => c.id === it.to)) to.value = it.to;
  const body = el("div", {}, el("div", { class: "card-body muted" }, "Loading..."));
  api("GET", `/api/agents/${it.agent}/handoffs/${it.id}`).then((r) => {
    body.replaceChildren(...r.files.map((f) => el("div", {}, el("div", { class: "card-head mono" }, f.path), f.kind ? blobBody(f) : fileBody(f))));
  }).catch((e) => body.replaceChildren(el("div", { class: "card-body err" }, e.message)));
  const box = it.reply_to || it.id;
  if (it.done) parts.splice(3, 1, el("div", { class: "muted pretty" }, `Sent ${ago(it.sent || it.created)} without your review, because ${projectName(it.project) || "the project"} lets its agents hand work to each other.`));
  else if (!it.reply_to) parts.splice(3, 1, el("div", { class: "muted pretty" }, "Nothing is sent until you approve it, and you can send it to another agent."));
  parts.push(
    it.reply_to ? "" : el("div", { class: "card stack tight" }, el("span", { class: "muted" }, "Why"), el("div", { class: "q-full" }, it.why),
      it.message ? el("span", { class: "muted" }, "Message") : "", it.message ? el("div", { class: "q-full" }, it.message) : ""),
    el("div", { class: "kv-grid review-kv" },
      el("span", { class: "muted" }, "From"), el("span", {}, agentName(it.agent)),
      el("span", { class: "muted" }, "To"), it.reply_to || it.done ? el("span", {}, agentName(it.to)) : to,
      el("span", { class: "muted" }, "Files"), el("span", {}, it.files.map((f) => `${f.path} (${fmtBytes(f.size)})`).join(", ")),
      el("span", { class: "muted" }, "Delivered"), el("span", {}, `Read-only to /inbox/${box}/, with a message that says who sent it and why.`),
      ...(it.reply_to ? [] : [el("span", { class: "muted" }, "Reply"),
        el("span", {}, !it.reply ? "Not asked for" : it.done ? "Asked for" : "Asked for. It comes back here for you to review first.")])),
    el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "grow" }, it.done ? "Text from an agent." : "Text from an agent, so check what it says before you send it.")), body));
  if (it.done) return [el("button", { class: "btn", onclick: async () => done(await decideHandoff(it, false)) }, "Dismiss")];
  const approve = el("button", { class: "btn accent", disabled: !it.reply_to && !coders.length, onclick: async () => {
    approve.disabled = true;
    const ok = await decideHandoff(it, true, it.reply_to ? null : to.value);
    if (ok === false) approve.disabled = false;
    done(ok);
  } }, isPhone() ? "Approve and send" : "Approve");
  return [el("button", { class: "btn", onclick: async () => done(await decideHandoff(it, false)) }, "Dismiss"), approve];
}
// A file that isn't text is never shown, only what it is: "zip, 12.4 MiB"
const blobBody = (f) => el("div", { class: "card-body muted" }, `${f.kind}, ${fmtBytes(f.size)}`);
// Every field as the agent asked, for you to change before Create. It's persistent, with the project's defaults.
function reviewNewAgent(it, parts) {
  const owner = isOwner(), field = (label, node) => el("label", { class: "field" }, el("span", { class: "label" }, label), node);
  const input = (value, max, label) => el("input", { class: "input", value: value || "", maxlength: max, disabled: !owner, "aria-label": label });
  const name = input(it.name, 48, "Name"), role = input(it.role, 40, "Role"), note = input(it.role_note, 200, "What it does");
  const repo = el("select", { class: "select", disabled: !owner, "aria-label": "Repository" }, el("option", { value: "" }, "No repository (scratch folder)"),
    ...(STATE.repos || []).map((r) => el("option", { value: r }, r)));
  repo.value = (STATE.repos || []).includes(it.repo) ? it.repo : "";
  const project = el("select", { class: "select", disabled: !owner, "aria-label": "Project" }, el("option", { value: "" }, "No project"),
    ...(STATE.projects || []).map((p) => el("option", { value: p.id }, p.name)));
  project.value = projectById(it.for_project) ? it.for_project : "";
  const instr = el("textarea", { class: "editor prose", rows: Math.min(14, Math.max(4, (it.instructions || "").split("\n").length + 1)), value: it.instructions || "",
    disabled: !owner, spellcheck: true, "aria-label": "Instructions" });
  parts.splice(3, 1, el("div", { class: "muted pretty" }, "Nothing is made until you create it, and you can change any of it first."));
  parts.push(
    el("div", { class: "card stack tight" }, el("span", { class: "muted" }, "Why"), el("div", { class: "q-full" }, it.why)),
    el("div", { class: "card stack" },
      el("div", { class: "row nowrap opt-pair" }, el("div", { class: "grow" }, field("Name", name)), el("div", { class: "grow" }, field("Role", role))),
      field("What it does", note),
      el("div", { class: "row nowrap opt-pair" }, el("div", { class: "grow" }, field("Repository", repo)), el("div", { class: "grow" }, field("Project", project))),
      field("Instructions (its own CLAUDE.md)", instr),
      el("div", { class: "muted small pretty" }, "It's a persistent coding agent with the project's defaults for its image, model and MCP servers, and it starts right away. "
        + "Text from an agent, so check what it says.")));
  if (!owner) return [el("span", { class: "muted" }, "Decide it from your PC.")];
  const create = el("button", { class: "btn accent", onclick: async () => {
    create.disabled = true;
    const ok = await decideNewAgent(it, true, { name: name.value.trim(), role: role.value.trim(), role_note: note.value.trim(), repo: repo.value || null,
      project: project.value || null, instructions: instr.value });
    if (ok === false) create.disabled = false;
    done(ok);
  } }, "Create");
  return [el("button", { class: "btn", onclick: async () => done(await decideNewAgent(it, false)) }, "Dismiss"), create];
}
// What the worker gets: the task as its first message and the files read-only, in the asker's project with its defaults
function reviewWorker(it, parts) {
  const body = el("div", {}, el("div", { class: "card-body muted" }, "Loading..."));
  if (it.files.length && isOwner()) api("GET", `/api/agents/${it.agent}/workers/${it.id}`).then((r) => {
    body.replaceChildren(...r.files.map((f) => el("div", {}, el("div", { class: "card-head mono" }, f.path), f.kind ? blobBody(f) : fileBody(f))));
  }).catch((e) => body.replaceChildren(el("div", { class: "card-body err" }, e.message)));
  parts.splice(3, 1, el("div", { class: "muted pretty" }, it.wait ? `It waits because ${it.wait}. Nothing starts until you approve it.` : "Nothing starts until you approve it."));
  parts.push(
    el("div", { class: "card stack tight" }, el("span", { class: "muted" }, "Why"), el("div", { class: "q-full" }, it.why),
      el("span", { class: "muted" }, "Task"), el("div", { class: "q-full" }, it.job)),
    el("div", { class: "kv-grid review-kv" },
      el("span", { class: "muted" }, "Name"), el("span", {}, `${it.name}, with a number added`),
      el("span", { class: "muted" }, "Project"), el("span", {}, projectName(it.for_project) || "None"),
      el("span", { class: "muted" }, "Repository"), el("span", {}, it.repo || "None (scratch folder)"),
      el("span", { class: "muted" }, "Files"), el("span", {}, it.files.length ? it.files.map((f) => `${f.path} (${fmtBytes(f.size)})`).join(", ") : "None"),
      el("span", { class: "muted" }, "Afterwards"), el("span", {}, `Its reply goes to ${agentName(it.agent)} as a handoff reply, and then it's archived.`)),
    it.files.length && isOwner() ? el("div", { class: "card flush" }, el("div", { class: "card-head" }, el("span", { class: "grow" }, "Text from an agent, so check what it says.")), body) : "",
    el("div", { class: "muted small pretty" }, "It's an ephemeral coding agent with the project's defaults, and it starts right away."));
  if (!isOwner()) return [el("span", { class: "muted" }, "Decide it from your PC.")];
  const approve = el("button", { class: "btn accent", onclick: async () => {
    approve.disabled = true;
    const ok = await decideWorker(it, true);
    if (ok === false) approve.disabled = false;
    done(ok);
  } }, "Approve");
  return [el("button", { class: "btn", onclick: async () => done(await decideWorker(it, false)) }, "Dismiss"), approve];
}
function contextCard(aid) {
  const a = agentById(aid), box = el("div", { class: "stack tight context-body" }, el("span", { class: "muted" }, "loading…"));
  api("GET", `/api/agents/${aid}/chat`).then((r) => {
    const last = a.tasks[a.tasks.length - 1];
    const texts = r.events.filter((e) => e.k === "text" && (!last || e.task === last.id)).slice(-2);
    box.replaceChildren(
      last ? el("div", { class: "msg-you" }, el("div", { class: "bubble" }, last.instructions.slice(0, 1500))) : el("span", { class: "muted" }, "No tasks yet."),
      ...texts.map((e) => el("div", { class: "msg-claude" }, renderMarkdown(e.text.slice(0, 1500)))));
  }).catch(() => box.replaceChildren(el("span", { class: "muted" }, "Couldn't load the conversation.")));
  return el("div", { class: "card stack" }, el("div", { class: "row" }, el("span", { class: "title grow" }, `Context from ${a.name}`),
    el("button", { class: "link", onclick: () => go("agent", { agentId: aid, tab: "chat" }) }, "Open chat")), box);
}
