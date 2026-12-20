// cilly UI: projects. A project is a reusable setup for agents that work on the same thing:
// instructions, allowed sites, repositories, defaults for new agents, a research agent,
// files every coding agent gets read-only, notes that agents suggest and you approve, and an overview of its agents' backlogs.
"use strict";

function projectById(pid) { return (STATE?.projects || []).find((p) => p.id === pid) || null; }
function projectName(pid) { return projectById(pid)?.name || ""; }

async function newProject(then) {
  const name = await promptModal("New project", "Letters, digits, spaces and . _ ( ) & + ' - (up to 60)", "", "Create");
  if (!name || !name.trim()) return null;
  try {
    const p = await api("POST", "/api/projects", { name });
    await loadState();
    if (then) then(p); else go("project", { projectId: p.id });
    return p;
  } catch (e) { toast(e.message, true); return null; }
}
async function updateProject(pid, body, ok) {
  try {
    const r = await api("POST", `/api/projects/${pid}`, body);
    if (ok) toast(ok);
    await loadState();
    return r;
  } catch (e) { toast(e.message, true); return null; }
}

const PROJECT_DRAFTS = {};  // project id -> what you typed and haven't saved, kept while you move between its screens
// The open pull requests from agent branches (GET /api/prs, shared by every project): list is null until they've loaded
const PROJECT_PRS = { list: null, errors: [] };
async function loadProjectPrs() {
  try { const r = await api("GET", "/api/prs"); PROJECT_PRS.list = r.prs; PROJECT_PRS.errors = r.errors; }
  catch (e) { PROJECT_PRS.errors = [e.message]; }
  if (UI.view === "project") VIEWS.project.update();
}
// A project's: on a repository one of its agents works on, or one of its agents' own
function projectPrs(members) {
  return (PROJECT_PRS.list || []).map((pr) => [pr, members.find((a) => a.pr === pr.url || (a.repo === pr.repo && a.branch === pr.branch))])
    .filter(([pr, a]) => a || members.some((m) => m.repo === pr.repo));
}

VIEWS.project = {
  mount(main) {
    const page = el("div", { class: "page" }), inner = el("div", { class: "page-inner project-page" });
    page.append(inner); main.append(page);
    VIEWS.project.p = { inner };
    loadProjectPrs();
  },
  update() {
    const P = VIEWS.project.p, p = projectById(UI.projectId);
    if (!P || !STATE) return;
    if (!p) { P.inner.replaceChildren(el("div", { class: "dashed-empty" }, "This project doesn't exist anymore.")); return; }
    const members = STATE.agents_list.filter((a) => a.project === p.id), prs = projectPrs(members);
    // a typed draft survives redraws until you save it
    if (!changed("project", [p, members.map((a) => [a.id, a.name, a.role, a.role_note, statusText(a), ownLine(a), a.repo, a.branch, a.pr, a.pr_ci, a.backlog]), UI.sec, prs, PROJECT_PRS.errors, BACKLOG_SORT,
      isOwner(), isPhone(), STATE.yolo_rounds, STATE.repos, STATE.accounts, STATE.mcp_servers, STATE.plugins, STATE.skills, STATE.images,
      STATE.agents_list.filter((a) => a.profile === "research").map((a) => [a.id, a.name])])) return;
    if (P.inner.contains(document.activeElement) && document.activeElement.matches("textarea, input:not([type=checkbox])")) { SIGS.project = null; return; }  // not while you type
    const drafts = PROJECT_DRAFTS[p.id] ||= {};
    P.inner.classList.toggle("m-proj", isPhone());
    P.inner.replaceChildren(...(!isOwner() ? projectPageReadOnly(p, members, prs) : isPhone() ? projectPhone(p, members, drafts, prs) : projectPage(p, members, drafts, prs)));
  },
};

// The name (an inline field for the owner), a line of counts, a row per agent, + New agent here and the ··· menu
function projectHeader(p, members, prs) {
  const owner = isOwner(), phone = isPhone(), title = owner ? projectTitle(p) : el("h1", { class: "page-title" }, p.name);
  const add = el("button", { class: "btn small" + (phone ? " wide-add" : ""), onclick: () => { NEW.project = p.id; NEW.applied = null; go("new"); } }, "+ New agent here");
  const card = el("div", { class: "card proj-headcard" },
    el("div", { class: "row nowrap ph-top" }, el("div", { class: "grow ph-title" }, title), phone ? "" : add, owner ? projectMenu(p, title) : ""),
    projectGoalRow(p),
    projectSummary(p, members, prs),
    members.length ? el("div", { class: "pa-list", id: "proj-agents" }, ...members.map(projectAgentRow))
      : el("span", { class: "muted small" }, "No agents yet. Move one here from its ⋮ menu, or create one here."),
    phone ? add : "");
  return phone ? el("div", { class: "stack tight" }, projectTop(() => go("agents"), "Agents"), card) : card;
}
// A phone's way up: "← Agents" on the project, "← Lantern" on one of its screens
const projectTop = (back, label) => el("div", { class: "row nowrap m-proj-top" }, el("button", { class: "link m-back-link", onclick: back }, "← " + label));
function projectMenu(p, title) {
  const rename = () => { title.focus(); title.select(); };
  const menu = el("button", { class: "icon-btn", title: "More", "aria-label": `Actions for ${p.name}`, "aria-haspopup": "menu", onclick: () => openPop(menu, el("div", { class: "menu", role: "menu" },
    el("button", { class: "menu-item", role: "menuitem", onclick: () => { closePop(); rename(); } }, "Rename"),
    el("button", { class: "menu-item danger", role: "menuitem", onclick: () => { closePop(); deleteProject(p); } }, "Delete project"))) }, "···");
  return menu;
}
const liveBacklog = (p) => projectCoders(p).reduce((sum, a) => sum + backlogLive(a).length, 0);
// "2 agents · 1 needs you · 1 open PR · 4 backlog items · 2 suggested notes": each count opens its tab or group, and a zero is left out
function projectSummary(p, members, prs) {
  const needs = members.filter(needsYou).length, backlog = liveBacklog(p);
  const counts = [[members.length, plural(members.length, "agent"), null, "proj-agents"],
    [needs, `${needs} ${needs === 1 ? "needs" : "need"} you`, null, "proj-agents", "warn"],
    [prs.length, plural(prs.length, "open PR"), "overview", "proj-prs"],
    [backlog, plural(backlog, "backlog item"), "backlog"],
    [p.pending.length, plural(p.pending.length, "suggested note"), "overview", "proj-pending", "accent-fg"]].filter(([n]) => n);
  return el("div", { class: "proj-sum" }, ...counts.flatMap(([, words, tab, id, cls = ""], i) => [i ? el("span", { class: "dot-sep", "aria-hidden": "true" }, "·") : "",
    isOwner() ? el("button", { class: "link quiet " + cls, onclick: () => openProjectPart(p, tab, id) }, words) : el("span", { class: cls }, words)]));
}
function openProjectPart(p, tab, id) {
  if (tab && tab !== (isPhone() ? UI.sec : projectTab())) showProjectTab(p, tab);
  if (id) $(id)?.scrollIntoView({ block: "start", behavior: "smooth" });
}
// On the PC a tab changes in place and the page stays where it was; on a phone each tab is its own screen.
function showProjectTab(p, tab) {
  if (isPhone() || UI.view !== "project" || UI.projectId !== p.id) { go("project", { projectId: p.id, sec: tab }); return; }
  const s = scroller(), top = s ? s.scrollTop : 0;
  UI.sec = tab;
  try { sessionStorage.setItem("cilly-view", JSON.stringify({ view: UI.view, agentId: null, tab: UI.tab, projectId: UI.projectId, sec: tab })); } catch { /* fine */ }
  SIGS.project = null;
  VIEWS.project.update();
  const after = scroller();
  if (after) after.scrollTop = top;
}
function projectAgentRow(a) {
  const n = (a.pr || "").match(/\/pull\/(\d+)$/)?.[1], line = ownLine(a);
  return el("div", { class: "pa-row" },
    el("button", { class: "pa-open", type: "button", title: `Open ${a.name}`, onclick: () => go("agent", { agentId: a.id, tab: "chat" }) },
      stateIcon(statusKey(a)),
      el("span", { class: "grow stack0" },
        el("span", { class: "row nowrap tight" }, el("strong", { class: "ellipsis" }, a.name), roleChip(a),
          el("span", { class: "dim small mono ellipsis" }, a.profile === "research" ? "Open web" : a.repo || "No repository")),
        el("span", { class: "small muted ellipsis" }, stateWords(a), line ? ` · ${line}` : ""))),
    (n && prChip(a, n, isPhone())) || (a.profile === "research" ? "" : el("span", { class: "dim small pa-pr" }, "No PR yet")));
}
// Who's who: every coding agent with its role, note, project, state and PR, the role and note editable in place
VIEWS.team = {
  mount(main) {
    const list = el("div", { class: "card flush pa-list ww-list" });
    main.append(pageHead(el("div", { class: "stack0" }, el("h1", { class: "page-title" }, "Who's who"),
      el("span", { class: "muted" }, "Your coding agents and what each one does. They read this in their notes, so they know whom to hand work to."))),
    el("div", { class: "page" }, el("div", { class: "page-inner under-head" }, list)));
    VIEWS.team.p = { list };
  },
  update() {
    const P = VIEWS.team.p;
    if (!P || !STATE) return;
    const coders = STATE.agents_list.filter((a) => a.profile !== "research" && !a.archived)
      .sort((x, y) => projectName(x.project).localeCompare(projectName(y.project)) || x.name.localeCompare(y.name));
    if (typingIn(P.list) || !changed("team", [coders.map((a) => [a.id, a.name, a.role, a.role_note, a.project, statusText(a), a.pr, a.pr_ci]), isPhone()])) return;
    P.list.replaceChildren(...(coders.length ? coders.map(whoRow) : [el("div", { class: "list-row muted" }, "No coding agents yet.")]));
  },
};
function whoRow(a) {
  const n = (a.pr || "").match(/\/pull\/(\d+)$/)?.[1];
  return el("div", { class: "pa-row ww-row" },
    el("button", { class: "pa-open", type: "button", title: `Open ${a.name}`, onclick: () => go("agent", { agentId: a.id, tab: "chat" }) },
      stateIcon(statusKey(a)),
      el("span", { class: "grow stack0" }, el("strong", { class: "ellipsis" }, a.name),
        el("span", { class: "small muted ellipsis" }, projectName(a.project) || "No project", " · ", stateWords(a)))),
    el("div", { class: "ww-role" }, ...roleInputs(a)),
    (n && prChip(a, n, isPhone())) || el("span", { class: "dim small pa-pr" }, "No PR yet"));
}
// The tabs under the header on the PC, each its own screen on a phone. Which one is open is UI.sec, so Back and a reload keep it.
const PROJECT_TABS = [["overview", "Overview"], ["notes", "Instructions and notes"], ["backlog", "Backlog"], ["files", "Files"], ["settings", "Settings"]];
const projectTab = () => (PROJECT_TABS.some(([k]) => k === UI.sec) ? UI.sec : "overview");
function projectTabs(p) {
  const counts = { backlog: liveBacklog(p), files: p.files.length };
  return el("div", { class: "tabs proj-tabs", role: "tablist" }, ...PROJECT_TABS.map(([k, label]) => el("button", { class: "tab" + (projectTab() === k ? " on" : ""), role: "tab",
    "aria-selected": String(projectTab() === k), onclick: () => showProjectTab(p, k) }, label, k in counts ? el("span", { class: "plain-n" }, String(counts[k])) : "")));
}
async function deleteProject(p) {
  if (!(await confirmModal(`Delete ${p.name}?`, "Its agents stay, with their own settings, under Other agents. The project's instructions, sites, notes and files are deleted.", "Delete project", true))) return;
  try { await api("POST", `/api/projects/${p.id}/delete`, {}); toast(`Deleted ${p.name}`); await loadState(); go("new"); } catch (e) { toast(e.message, true); }
}
const projSection = (title, sub, ...body) => el("div", { class: "stack tight proj-sec" },
  el("div", { class: "stack0" }, el("span", { class: "section-title" }, title), sub ? el("span", { class: "muted small pretty" }, sub) : ""), ...body);
// A paired device sees a project's settings without the controls: changing them is the PC's
const roRow = (label, value) => el("div", { class: "note-row ro-row" }, el("span", { class: "muted small" }, label), el("span", { class: "pretty" }, value));
const LIFECYCLES = { ephemeral: "Ephemeral", persistent: "Persistent", memory: "Ephemeral + memory" };
function projectReadParts(p) {
  const d = p.defaults, none = () => el("span", { class: "muted" }, "Not set"), list = (xs) => (xs.length ? xs.join(", ") : none());
  const on = (v) => (v === true ? "On" : v === false ? "Off" : none());
  const research = (STATE.agents_list || []).find((a) => a.id === p.research_agent);
  return {
    instructions: { title: "Instructions", sub: "", body: [p.instructions ? el("div", { class: "q-full" }, p.instructions) : el("div", { class: "muted" }, "None yet.")] },
    notes: { title: "Notes", sub: "", body: [p.notes.length ? el("div", { class: "card flush" }, ...p.notes.map((n) => el("div", { class: "note-row" }, n.text))) : el("div", { class: "muted" }, "None yet.")] },
    backlog: { title: "Backlog", sub: "", body: backlogOverview(p, false) },
    files: { title: "Files", sub: "Read-only at /attachments/project/ for every coding agent here.",
      body: [p.files.length ? el("div", { class: "card flush" }, ...p.files.map((f) => el("div", { class: "note-row row nowrap" },
        el("code", { class: "grow ellipsis small" }, f.name), el("span", { class: "dim small" }, fmtBytes(f.size))))) : el("div", { class: "muted" }, "None yet.")] },
    defaults: { title: "Defaults for new agents", card: true, body: [el("div", { class: "proj-defaults" },
      roRow("Repositories", list(p.repos)), roRow("Lifecycle", LIFECYCLES[d.mode] || none()), roRow("Stop after each task", on(d.auto_stop)),
      roRow("Keep outboxes", d.keep_outbox ? "On" : "Off"), roRow("Model", d.model ? (d.model_server ? `${d.model} · ${d.model_server}` : d.model) : none()),
      roRow("Effort", (d.effort && EFFORTS.find(([v]) => v === d.effort)?.[1]) || none()),
      roRow("VM image", d.image ? d.image.replace(/\.qcow2$/, "") : none()), roRow("MCP servers", list(d.mcp)), roRow("Plugins", list(d.plugins || [])), roRow("Skills", list(d.skills || [])),
      roRow("Left out of the global allowlist", list(d.skip_global || [])))] },
    research: { title: "Web research", card: true, yolo: !!(p.research_agent && p.research_auto),
      body: [roRow("Answered by", research ? research.name : none()), p.research_agent ? roRow("YOLO mode", on(!!p.research_auto)) : ""] },
    handoffs: { title: "Handoffs", card: true, yolo: p.handoff_auto || p.workers_auto, body: [roRow("Kept to themselves", on(!!p.agents_private)),
      roRow("Without my review", on(!!p.handoff_auto)), roRow("Worker agents without my review", on(!!p.workers_auto)), handoffPaused(p)] },
    sites: { title: "Allowed sites", card: true, body: [roRow("Route", routeLabel(p.route || STATE.routes?.standard)),
      el("div", { class: "note-row" }, p.allow.length ? el("pre", { class: "ro-sites" }, p.allow.join("\n")) : el("span", { class: "muted" }, "None yet."))] },
  };
}
function projectPageReadOnly(p, members, prs) {
  return [projectHeader(p, members, prs), el("div", { class: "muted pretty" }, "You can change a project's settings from your PC."), ...projectColumns(projectReadParts(p))];
}

// The project's name is a field: Enter or clicking away saves, Esc puts it back
function projectTitle(p) {
  const field = el("input", { class: "page-title title-field", value: p.name, maxlength: 60, spellcheck: false, title: "Click to rename", "aria-label": "Project name" });
  let cancel = false;
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); field.blur(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel = true; field.blur(); }
  });
  field.addEventListener("blur", () => {
    const name = field.value.trim();
    if (cancel || !name || name === p.name) { field.value = p.name; cancel = false; return; }
    updateProject(p.id, { name }, `Renamed to ${name}`).then((r) => { if (!r) field.value = p.name; });
  });
  return field;
}
// The goal is a field like the name, and next to it how much of the backlog is done
function projectGoalRow(p) {
  const goal = isOwner() ? projectGoal(p) : p.goal ? el("span", { class: "ph-goal-text pretty" }, "Goal: " + p.goal) : "";
  const prog = backlogProgress(projectCoders(p));
  if (!goal && !prog.total) return "";
  return el("div", { class: "row ph-goal" }, el("div", { class: "grow row nowrap ph-goal-main" }, goal), prog.total ? progressMeter(prog) : "");
}
function projectGoal(p) {
  const field = el("input", { class: "goal-field", value: p.goal || "", maxlength: 300, placeholder: "Set a goal", title: "Click to change the goal",
    "aria-label": "Project goal" });
  let cancel = false;
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); field.blur(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel = true; field.blur(); }
  });
  field.addEventListener("blur", () => {
    const goal = field.value.trim();
    if (cancel || goal === (p.goal || "")) { field.value = p.goal || ""; cancel = false; return; }
    updateProject(p.id, { goal }, goal ? "Goal saved" : "Goal removed").then((r) => { if (!r) field.value = p.goal || ""; });
  });
  return [p.goal ? el("span", { class: "muted ph-goal-label" }, "Goal:") : "", field];
}
// Done items of all, over the agents' backlogs
function backlogProgress(agents) {
  const items = agents.flatMap((a) => a.backlog || []);
  return { done: items.filter((n) => n.state === "done").length, total: items.length };
}
function progressMeter({ done, total }) {
  const fill = el("span", { class: "prog-fill" });
  fill.style.width = Math.round((100 * done) / total) + "%";
  return el("span", { class: "row nowrap prog" }, el("span", { class: "prog-bar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(total),
    "aria-valuenow": String(done), "aria-label": "Backlog done" }, fill), el("span", { class: "small muted" }, `${done} of ${total} done`));
}
// Each part of a project: a section of the page on the PC, its own screen on a phone
function projectParts(p, drafts) {
  // instructions: Save stays grey until you change something
  const instr = el("textarea", { class: "editor prose", rows: 7, spellcheck: true, "aria-label": "Instructions",
    placeholder: "For example: We target Node 22 and use pnpm. Run the tests with pnpm test.", value: drafts.instructions ?? p.instructions });
  const instrNote = el("span", { class: "grow small" });
  const saveInstr = el("button", { class: "btn small primary", onclick: async () => {
    if (await updateProject(p.id, { instructions: instr.value }, "Saved. Agents get it at their next task.")) { delete drafts.instructions; SIGS.project = null; VIEWS.project.update(); }
  } }, "Save");
  const showDirty = () => {
    const dirty = drafts.instructions !== undefined && drafts.instructions !== p.instructions;
    saveInstr.disabled = !dirty;
    instrNote.textContent = dirty ? "Unsaved changes" : "Agents get it at their next task.";
    instrNote.className = "grow small " + (dirty ? "warn" : "dim");
  };
  instr.addEventListener("input", () => { drafts.instructions = instr.value; showDirty(); });
  showDirty();

  // suggested notes, from the agents (~/outbox/project-notes.md); you can edit one before adding it
  const pending = p.pending.map((n) => suggestion(n, "Suggested note", "Add to notes",
    (action, body) => noteAction(p, n.id, action, body, action === "approve" ? "Added to the notes" : "Dismissed")));
  const noteIn = el("input", { class: "input bare grow", placeholder: "Add a note", maxlength: 500, "aria-label": "New note" });
  const addNote = async () => {
    if (!noteIn.value.trim()) return;
    try { await api("POST", `/api/projects/${p.id}/notes`, { text: noteIn.value }); toast("Note added"); noteIn.value = ""; await loadState(); } catch (e) { toast(e.message, true); }
  };
  noteIn.addEventListener("keydown", (e) => { if (e.key === "Enter") addNote(); });

  const picker = el("input", { type: "file", multiple: true, hidden: true });
  picker.addEventListener("change", () => uploadProjectFiles(p, [...picker.files]).then(() => { picker.value = ""; }));

  // allowed sites
  const sites = el("textarea", { class: "editor flat-top", rows: Math.min(12, Math.max(4, p.allow.length + 1)), spellcheck: false, "aria-label": "Allowed sites",
    placeholder: "crates.io\nstatic.crates.io\n*.example.com", value: drafts.sites ?? p.allow.join("\n") });
  const sitesOut = el("div", { class: "muted small pretty" }, drafts.skipped || "");
  const saveSites = el("button", { class: "btn small primary", disabled: drafts.sites === undefined, onclick: async () => {
    const r = await updateProject(p.id, { allow_text: sites.value }, "Saved. Running agents use them right away.");
    if (!r) return;
    delete drafts.sites;
    // kept until the next save: the page redraws after saving
    drafts.skipped = r.skipped?.length ? "Skipped " + r.skipped.map(([w, why]) => `${w} (${why})`).join(", ") + "." : "";
    SIGS.project = null; VIEWS.project.update();
  } }, "Save sites");
  sites.addEventListener("input", () => { drafts.sites = sites.value; saveSites.disabled = false; });

  // defaults for new agents
  const d = p.defaults, setD = (k, v) => updateProject(p.id, { defaults: { [k]: v } });
  const repos = (STATE.repos || []).map((r) => el("button", { class: "chip mono" + (p.repos.includes(r) ? " on" : ""), type: "button", onclick: () => {
    updateProject(p.id, { repos: p.repos.includes(r) ? p.repos.filter((x) => x !== r) : [...p.repos, r] });
  } }, r));
  const lib = Object.keys(STATE.mcp_servers || {});
  const research = (STATE.agents_list || []).filter((a) => a.profile === "research");
  const ra = el("select", { class: "input", "aria-label": "Answered by" }, el("option", { value: "" }, "None"), ...research.map((a) => el("option", { value: a.id }, a.name)));
  ra.value = p.research_agent || "";
  ra.addEventListener("change", () => updateProject(p.id, { research_agent: ra.value || null }, ra.value ? `${agentName(ra.value)} answers this project's questions` : "No research agent"));
  const keepIn = el("input", { class: "input mono", placeholder: "/home/you/agent-outboxes", value: drafts.keep ?? (d.keep_outbox || ""), spellcheck: false, "aria-label": "Keep outboxes" });
  keepIn.addEventListener("input", () => { drafts.keep = keepIn.value; });
  keepIn.addEventListener("change", async () => {
    const v = keepIn.value.trim();
    if (v !== (d.keep_outbox || "") && await updateProject(p.id, { defaults: { keep_outbox: v || null } }, v ? "New agents here keep their outbox" : "New agents here don't keep their outbox")) delete drafts.keep;
  });
  const pdRow = (...cells) => el("div", { class: "pd-row" + (cells.length > 1 ? " two" : "") }, ...cells);  // one or two settings side by side
  const optSec = (label, ...body) => el("div", { class: "opt-sec" }, el("span", { class: "muted small" }, label), ...body);
  // which GitHub account new agents here use, for a repository more than one account has ticked
  const shared = (p.repos.length ? p.repos : STATE.repos || []).filter((r) => accountsFor(r).length > 1);
  const acctChoices = (STATE.accounts || []).filter((a) => shared.some((r) => a.repos.includes(r)));
  let acctSel = "";
  if (shared.length || d.account) {
    acctSel = el("select", { class: "select", "aria-label": "GitHub account" }, el("option", { value: "" }, "The default for each repository"),
      ...acctChoices.map((a) => el("option", { value: a.token }, a.name)));
    acctSel.value = acctChoices.some((a) => a.token === d.account) ? d.account : "";
    acctSel.addEventListener("change", () => setD("account", acctSel.value || null));
  }

  return {
    pending: pending.length ? { title: "Suggested notes", sub: "Agents suggest these by writing to ~/outbox/project-notes.md. Nothing is added until you say so.", body: pending } : null,
    instructions: { title: "Instructions", sub: "What every coding agent here should know. Added to CLAUDE.md after your Claude policy.", body: [instr],
      foot: el("div", { class: "row nowrap" }, instrNote, saveInstr) },
    notes: { title: "Notes", sub: "Short facts agents learned. Running agents use them right away.",
      body: [el("div", { class: "card flush" }, ...p.notes.map((n) => el("div", { class: "note-row row nowrap" }, el("span", { class: "grow pretty" }, n.text),
        el("button", { class: "btn small ghost danger-hover", onclick: () => noteAction(p, n.id, "remove", {}, "Note removed") }, "Remove"))),
      el("div", { class: "note-row row nowrap" }, noteIn, el("button", { class: "btn small", onclick: addNote }, "Add")))] },
    backlog: { title: "Backlog", sub: "Everything on each agent's backlog, done or not. Add and change items on an agent's Backlog tab.",
      body: backlogOverview(p, true, true) },
    files: { title: "Files", sub: "Read-only for every coding agent here.", tip: "At /attachments/project/ in each coding agent's VM. Research agents don't get them. Up to 50 files, 25 MiB each.",
      body: [el("div", { class: "card flush" }, ...p.files.map((f) => el("div", { class: "note-row row nowrap" },
        el("code", { class: "grow ellipsis small" }, f.name), el("span", { class: "dim small" }, fmtBytes(f.size)),
        el("button", { class: "btn small ghost danger-hover", onclick: async () => {
          try { await api("POST", `/api/projects/${p.id}/files`, { remove: f.name }); toast(`Removed ${f.name}`); await loadState(); } catch (e) { toast(e.message, true); }
        } }, "Remove"))),
      el("button", { class: "note-row add-row", type: "button", onclick: () => picker.click() }, "+ Upload files"), picker)] },
    defaults: { title: "Defaults for new agents", card: true, body: [el("div", { class: "proj-defaults" },
      pdRow(optSec("Repositories", el("span", { class: "dim small" }, "Offered first when you create an agent here."),
        repos.length ? el("div", { class: "row tight" }, ...repos) : el("span", { class: "muted small" }, "Add repositories in Settings, GitHub access first."))),
      acctSel ? pdRow(optSec("GitHub account", el("div", { class: "stack tight" }, acctSel, el("span", { class: "dim small pretty" },
        `For ${shared.join(", ") || "repositories"} that more than one account reaches. New agents here push and commit as the one you pick, `
        + "where it has the repository ticked.")))) : "",
      pdRow(optSec("Lifecycle", seg([["", "Not set"], ["ephemeral", "Ephemeral"], ["persistent", "Persistent"], ["memory", "Ephemeral + memory"]], d.mode || "",
        (v) => setD("mode", v || null), "small wrap"))),
      pdRow(optSec("Stop after each task", seg([["", "Not set"], ["on", "On"], ["off", "Off"]], d.auto_stop === true ? "on" : d.auto_stop === false ? "off" : "",
        (v) => setD("auto_stop", v === "" ? null : v === "on"), "small")),
      optSec(["Keep outboxes", infoTip("Ephemeral agents here copy ~/outbox into a new subfolder of this folder when they stop. Leave it empty to turn it off.")], keepIn)),
      pdRow(optSec("Disk", (() => {  // GB for new agents here: their disks are thin files
        const max = STATE.vm_defaults?.max_disk_gb || 200;
        const sel = el("select", { class: "select", "aria-label": "Disk" }, el("option", { value: "" }, `Not set (${STATE.vm_defaults?.disk_gb || 20} GB)`),
          ...[...new Set([20, 30, 40, 60, 80, 100, 150, 200, 300, 400, 500, d.disk_gb].filter((g) => g && g <= max))].sort((x, y) => x - y)
            .map((g) => el("option", { value: g }, `${g} GB`)));
        sel.value = d.disk_gb || "";
        sel.addEventListener("change", () => setD("disk_gb", +sel.value || null));
        return sel;
      })(), el("span", { class: "dim small" }, "For big builds, like Rust or Android."))),
      pdRow(optSec("Model", modelSelect(d.model ? { model: d.model, server: d.model_server || undefined } : null,
        (m) => updateProject(p.id, { defaults: { model: m?.model || null, model_server: m?.server || null } }), () => { SIGS.project = null; VIEWS.project.update(); })),
      optSec("Effort", seg(EFFORTS, d.effort || "", (v) => setD("effort", v || null), "small wrap"))),
      pdRow(optSec("VM image", imageSelect(d.image || "", (v) => setD("image", v || null), "coding")),
      optSec("MCP servers", el("div", { class: "row tight" }, ...lib.map((n) => el("button", { class: "chip" + (d.mcp.includes(n) ? " on" : ""), type: "button",
        onclick: () => setD("mcp", d.mcp.includes(n) ? d.mcp.filter((x) => x !== n) : [...d.mcp, n]) }, n)),
      el("button", { class: "chip add", type: "button", onclick: () => mcpAddDialog(`Saved to your MCP library and turned on for new agents in ${p.name}.`,
        (n) => setD("mcp", [...(projectById(p.id)?.defaults.mcp || []), n])) }, "+ Add")))),
      Object.keys(STATE.plugins || {}).length ? pdRow(optSec("Plugins", el("div", { class: "row tight" }, ...Object.keys(STATE.plugins).map((n) => {
        const mine = d.plugins || [];
        return el("button", { class: "chip" + (mine.includes(n) ? " on" : ""), type: "button",
          onclick: () => setD("plugins", mine.includes(n) ? mine.filter((x) => x !== n) : [...mine, n]) }, n);
      })), el("span", { class: "dim small" }, "Coding agents here install them in their VM before their first task."))) : "",
      Object.keys(STATE.skills || {}).length ? pdRow(optSec("Skills", el("div", { class: "row tight" }, ...Object.keys(STATE.skills).map((n) => {
        const mine = d.skills || [];
        return el("button", { class: "chip" + (mine.includes(n) ? " on" : ""), type: "button", title: STATE.skills[n].description,
          onclick: () => setD("skills", mine.includes(n) ? mine.filter((x) => x !== n) : [...mine, n]) }, n);
      })), el("span", { class: "dim small" }, "Coding agents here get them in their VM before their first task."))) : "",
      pdRow(optSec("Global allowlist", el("details", { class: "adv", open: !!drafts.skipOpen, ontoggle: (e) => { drafts.skipOpen = e.target.open; } },
        el("summary", {}, (d.skip_global || []).length ? `${plural(d.skip_global.length, "site")} left out` : "All of it"),
        el("div", { class: "stack tight adv-body" }, el("span", { class: "dim small pretty" }, "New agents here start without the sites you uncheck. "
          + "Each agent can change it on its Sandbox tab."),
        ...globalSites(d.skip_global || [], (next) => setD("skip_global", next)))))))] },
    research: { title: "Web research", card: true, yolo: !!(p.research_agent && p.research_auto),
      tip: "Coding agents here ask this research agent. It stays in its own VM, without the project's files or instructions.",
      body: [
      optSec("Answered by", ra),
      p.research_agent ? el("label", { class: "opt-sec row nowrap" }, el("div", { class: "grow stack0" }, el("span", {}, "YOLO mode"),
        el("span", { class: "muted small" }, "Approve questions and forward findings without your review.")),
      sw(p.research_auto, async (on, b) => {
        if (on && !(await confirmModal("Turn on YOLO mode?", "Questions leave the sandbox and web findings reach this project's agents without you reading them first.", "Turn on"))) return;
        setSw(b, on); updateProject(p.id, { research_auto: on });
      }, "yolo")) : ""] },
    handoffs: { title: "Handoffs", card: true, yolo: p.handoff_auto || p.workers_auto, body: [
      el("label", { class: "opt-sec row nowrap" }, el("div", { class: "grow stack0" }, el("span", {}, "Keep this project's agents to themselves"),
        el("span", { class: "muted small pretty" }, "Agents here only know, and can only hand work to, the other agents in this project.")),
      sw(p.agents_private, (on, b) => { setSw(b, on); updateProject(p.id, { agents_private: on }); })),
      el("label", { class: "opt-sec row nowrap" }, el("div", { class: "grow stack0" }, el("span", {}, "Agents here may hand work to each other without my review"),
        el("span", { class: "muted small pretty" }, "Only between coding agents in this project. " + (STATE.yolo_rounds == null
          ? "Their files are still checked. There's no round limit in Settings, so they never wait for you."
          : `Their files are still checked, and after ${STATE.yolo_rounds} rounds in a row the next handoff waits for you.`))),
      sw(p.handoff_auto, async (on, b) => {
        if (on && !(await confirmModal("Let agents here hand work to each other?", "Their files and messages reach each other without you reading them first.", "Turn on"))) return;
        setSw(b, on); updateProject(p.id, { handoff_auto: on });
      }, "yolo")),
      el("label", { class: "opt-sec row nowrap" }, el("div", { class: "grow stack0" }, el("span", {}, "Agents here may start worker agents for one job"),
        el("span", { class: "muted small pretty" }, `A worker is a new agent in this project with its defaults, which reports back and is then archived. At most ${plural(STATE.workers_max ?? 3, "worker")} run at once, and each counts as a round.`)),
      sw(p.workers_auto, async (on, b) => {
        if (on && !(await confirmModal("Let agents here start worker agents?", "New agents start in this project without you approving each one.", "Turn on"))) return;
        setSw(b, on); updateProject(p.id, { workers_auto: on });
      }, "yolo")), handoffPaused(p)] },
    sites: { title: "Allowed sites", card: true,
      tip: "On top of the global allowlist. One per line. *.example.com covers subdomains, and example.com:8080 allows just that port.",
      body: [optSec("Route", routeSelect(p.route, (v) => updateProject(p.id, { route: v }, v ? `${p.name}'s agents take ${routeLabel(v)}` : `${p.name} follows Settings`),
        `Same as Settings (${routeLabel(STATE.routes?.standard)})`, "Project route"),
      el("span", { class: "dim small pretty" }, routeNote(p.route || STATE.routes?.standard) + " An agent's own route wins.")), sites, sitesOut], foot: el("div", { class: "row nowrap" }, el("span", { class: "dim small grow" }, "Running agents use them right away."), saveSites) },
  };
}
const PROJECT_MAIN = ["pending", "instructions", "notes", "backlog", "files", "defaults"], PROJECT_SIDE = ["research", "handoffs", "sites"];
// The round limit was reached: handoffs wait in the inbox until you message an agent here
const handoffPaused = (p) => (p.handoff_auto && p.handoff_paused ? el("div", { class: "opt-sec warn small pretty" },
  `Paused after ${plural(p.handoff_rounds, "round")} without review. New handoffs wait in the inbox until you message an agent here.`) : "");
// A part as a section, or as a card with its title on top
function projectBlock(x) {
  if (!x) return "";
  const title = x.tip ? [x.title, infoTip(x.tip)] : x.title;  // a longer explanation behind an (i)
  if (!x.card) return projSection(title, x.sub, ...x.body, x.foot || "");
  return el("div", { class: "card flush" + (x.yolo ? " yolo-on" : "") },
    el("div", { class: "opt-head stack0" }, el("span", { class: "title-row" }, title), x.sub ? el("span", { class: "muted small pretty" }, x.sub) : ""),
    ...x.body, x.foot ? el("div", { class: "opt-sec" }, x.foot) : "");
}
function projectColumns(parts, main = PROJECT_MAIN, side = PROJECT_SIDE) {
  return [el("div", { class: "proj-cols" }, el("div", { class: "proj-main" }, ...main.map((k) => projectBlock(parts[k]))),
    el("div", { class: "proj-side" }, ...side.map((k) => projectBlock(parts[k]))))];
}
// Suggested notes to approve, what the agents have open and their pull requests
function projectOverview(p, prs, parts) {
  const sec = (id, title, sub, more, ...body) => el("div", { class: "stack tight proj-sec", id },
    el("div", { class: "row nowrap" }, el("div", { class: "grow stack0" }, el("span", { class: "section-title" }, title), el("span", { class: "muted small pretty" }, sub)), more), ...body);
  const pending = projectBlock(parts.pending);
  if (pending) pending.setAttribute("id", "proj-pending");
  return [pending, el("div", { class: "over-cols" },
    sec("proj-open", "Backlog", "What the agents here have open.",
      el("button", { class: "link small", onclick: () => showProjectTab(p, "backlog") }, "All items"), ...backlogOverview(p, true)),
    sec("proj-prs", "Pull requests", "Open ones from the agents here.", el("button", { class: "link small", onclick: () => go("prs") }, "All PRs"), ...projectPrList(p, prs)))];
}
function projectPrList(p, prs) {
  const errors = PROJECT_PRS.errors.map((e) => el("div", { class: "warn small pretty" }, prError(e)));
  if (PROJECT_PRS.list === null) return [errors.length ? el("div", { class: "stack tight" }, ...errors) : el("div", { class: "muted" }, "Loading…")];
  if (!prs.length) return [el("div", { class: "muted" }, "No open PRs from the agents here."), ...errors];
  const more = (b) => el("div", { class: "note-row" }, b);
  return [el("div", { class: "card flush" }, ...paged(`prs:${p.id}`, prs, projectPrRow, { wrap: more })), ...errors];
}
function projectPrRow([pr, a]) {
  const [cls, words] = (a?.pr === pr.url && CI[a.pr_ci]) || ["off", ""];
  return el("div", { class: "note-row row nowrap" }, el("span", { class: "st-dot " + cls, "aria-hidden": "true" }),
    el("div", { class: "grow stack0" }, el("span", { class: "pretty" }, pr.title),
      el("span", { class: "dim small" }, [`${pr.repo} #${pr.number}`, a?.name, pr.draft ? "Draft" : "Open", words].filter(Boolean).join(" · "))),
    pr.url.startsWith("https://github.com/") ? el("a", { class: "btn small ghost", href: pr.url, target: "_blank", rel: "noopener noreferrer" }, "Review") : "");
}
function projectTabBody(p, prs, parts, tab) {
  if (tab === "overview") return projectOverview(p, prs, parts);
  if (tab === "notes") return [projectBlock(parts.instructions), projectBlock(parts.notes)];
  if (tab === "backlog") return [projectBlock(parts.backlog)];
  if (tab === "files") return [projectBlock(parts.files)];
  return projectColumns(parts, ["defaults"], PROJECT_SIDE);
}
function projectPage(p, members, drafts, prs) {
  return [projectHeader(p, members, prs), projectTabs(p), ...projectTabBody(p, prs, projectParts(p, drafts), projectTab())];
}
// A phone: the header, then a row per tab, each opening its own screen
function projectPhone(p, members, drafts, prs) {
  const tab = PROJECT_TABS.find(([k]) => k === UI.sec);
  if (tab) {
    return [projectTop(() => go("project", { projectId: p.id }), p.name), el("h1", { class: "m-h1" }, tab[1]),
      ...projectTabBody(p, prs, projectParts(p, drafts), tab[0])];
  }
  const count = { overview: p.pending.length, notes: p.notes.length, backlog: liveBacklog(p), files: p.files.length };
  const row = ([k, label]) => el("button", { class: "m-set-row", onclick: () => go("project", { projectId: p.id, sec: k }) },
    el("span", { class: "grow" }, label), el("span", { class: "muted" }, count[k] ? String(count[k]) : ""), el("span", { class: "chev", "aria-hidden": "true" }, "›"));
  return [projectHeader(p, members, prs), el("div", { class: "m-set-list" }, ...PROJECT_TABS.map(row))];
}
async function noteAction(p, nid, action, body, ok) {
  try { await api("POST", `/api/projects/${p.id}/notes/${nid}/${action}`, body); toast(ok); await Promise.all([loadState(), pollInbox()]); }
  catch (e) { toast(e.message, true); }
}
// Something an agent suggested, a note or a backlog item: you can edit it before adding it
function suggestion(n, label, addLabel, act) {
  const t = el("textarea", { class: "note-edit", rows: 2, value: n.text, "aria-label": label });
  const fit = () => { t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; };  // you read all of it before you add it
  t.addEventListener("input", fit);
  setTimeout(fit);  // once it's on the page
  return el("div", { class: "note-pending" },
    el("div", { class: "row nowrap" }, el("span", { class: "accent-fg small grow" }, `From ${n.agent ? agentName(n.agent) : "an agent"}`), priorityTag(n), el("span", { class: "dim small" }, ago(n.created))), t,
    el("div", { class: "row" }, el("span", { class: "grow" }),
      el("button", { class: "btn small ghost", onclick: () => act("dismiss", {}) }, "Dismiss"),
      el("button", { class: "btn small primary", onclick: () => act("approve", { text: t.value }) }, addLabel)));
}

// The project's backlog: each coding agent's items under its name, the open ones or all of them. Items belong to an agent, so they're added on its tab.
const projectCoders = (p) => (STATE.agents_list || []).filter((a) => a.project === p.id && a.profile !== "research");
const BACKLOG_ORDER = { doing: 0, open: 1, check: 2, done: 3 };
function backlogOverview(p, owner, all) {
  const items = (a) => (all ? backlogOrder(a.backlog || [], (n) => BACKLOG_ORDER[n.state]) : backlogLive(a));
  const groups = projectCoders(p).map((a) => [a, items(a)]).filter(([, xs]) => xs.length);
  if (!groups.length) return [el("div", { class: "muted" }, all ? "No backlog items yet." : "Nothing open.")];
  const more = (b) => el("div", { class: "note-row" }, b);
  const meta = (a, n) => ({ doing: "Being worked on", check: `${a.name} says it did this`, done: "Done" })[n.state];
  const row = (a, n) => el("div", { class: "note-row backlog-row" },
    el("div", { class: "grow stack0" }, el("span", { class: "pretty" + (n.state === "done" ? " muted" : "") }, priorityTag(n), n.text), meta(a, n) ? el("span", { class: "small muted" }, meta(a, n)) : ""),
    owner && n.state === "open" ? doNowButton(a, n) : "");
  return groups.map(([a, xs]) => el("div", { class: "stack tight" },
    el("div", { class: "row nowrap" }, el("strong", { class: all ? "ellipsis" : "grow ellipsis" }, a.name),
      all ? el("span", { class: "grow small muted" }, `${backlogProgress([a]).done} of ${xs.length} done`) : "",
      el("button", { class: "link", onclick: () => go("agent", { agentId: a.id, tab: "backlog" }) }, "Open backlog")),
    el("div", { class: "card flush" }, ...paged(`backlog:${p.id}:${a.id}${all ? ":all" : ""}`, xs, (n) => row(a, n), { wrap: more }))));
}
async function uploadProjectFiles(p, files) {
  for (const f of files) {
    if (f.size > 25 * 1024 * 1024) { toast(`${f.name} is over ${fmtBytes(25 * 1024 * 1024)}`, true); continue; }
    toast(`Uploading ${f.name}…`);
    try { await api("POST", `/api/projects/${p.id}/files`, { name: f.name, data: await fileToBase64(f) }); }
    catch (e) { toast(`${f.name}: ${e.message}`, true); return; }
  }
  toast(files.length === 1 ? `Added ${files[0].name}` : `Added ${files.length} files`);
  await loadState();
}
