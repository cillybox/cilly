// cilly UI: schedules. Settings → Schedules lists and changes them, an agent's ··· menu opens the same
// form for that agent, and a phone gets a read-only list under More. Times are the PC's local time.
"use strict";

const SCHED = { list: [], zone: "", max: 50, loaded: false, error: null };
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const SCHED_KINDS = [["daily", "Every day"], ["weekly", "Every week"], ["every", "Every few hours"], ["once", "Once"]];

function scheduleWords(s) {
  if (s.kind === "daily") return `Daily at ${s.at}`;
  if (s.kind === "weekly") return `${WEEKDAYS[s.day]}s at ${s.at}`;
  if (s.kind === "every") return s.hours === 1 ? "Every hour" : `Every ${s.hours} hours`;
  return `Once, ${s.time_text || fmtTime(s.time)}`;
}
function scheduleNext(s) {
  if (!s.enabled) return s.kind === "once" && s.last_run ? "Done" : "Off";
  return s.next_text ? `Next ${s.next_text}` : "Done";
}
const scheduleLast = (s) => (s.last_run ? `Last ran ${ago(s.last_run)}` : "Not run yet");

async function loadSchedules() {
  try {
    const r = await api("GET", "/api/schedules");
    Object.assign(SCHED, { list: r.schedules || [], zone: r.zone || "", max: r.max || 50, loaded: true, error: null });
  } catch (e) { SCHED.error = e; }
  renderSchedules();
}
function renderSchedules() {
  const P = VIEWS.settings?.p?.schedules;
  if (P) P.render();
}

// Settings → Schedules: acts right away, like Devices
function schedulesTab() {
  const box = el("div", { class: "stack" });
  const T = { node: box };
  T.render = () => {
    if (!changed("schedulesTab", [SCHED, (STATE?.agents_list || []).map((a) => [a.id, a.name])])) return;
    if (SCHED.error && !SCHED.loaded) { box.replaceChildren(loadFailed("the schedules", SCHED.error, loadSchedules)); return; }
    if (!SCHED.loaded) { box.replaceChildren(el("div", { class: "muted" }, "Loading…")); return; }
    const add = el("button", { class: "btn primary", disabled: SCHED.list.length >= SCHED.max, onclick: () => scheduleDialog(null) }, "Add schedule");
    box.replaceChildren(el("div", { class: "row" }, add, el("span", { class: "muted small grow pretty" },
      `Times are this PC's local time${SCHED.zone ? ` (${SCHED.zone})` : ""}. A message waits until the agent's turn is over, so it never interrupts it.`)),
    SCHED.list.length ? el("div", { class: "card flush" }, ...paged("schedules", SCHED.list, scheduleRow))
      : el("div", { class: "dashed-empty" }, "No schedules yet. Add one to send an agent a message every day, every week, every few hours or once."));
  };
  return T;
}
function scheduleRow(s) {
  const toggle = sw(s.enabled, (on) => scheduleAction(s, on ? "enable" : "disable"));
  toggle.setAttribute("aria-label", `${s.name} on`);
  return el("div", { class: "set-row" },
    el("div", { class: "grow stack0" }, el("strong", {}, s.name),
      el("span", { class: "muted small" }, [agentName(s.agent), scheduleWords(s), scheduleNext(s)].join(" · ")),
      el("span", { class: "dim small" }, scheduleLast(s) + (s.by !== "you" ? `. Asked for by ${s.by}.` : "")),
      s.error ? el("span", { class: "err small pretty" }, `Failed: ${s.error}`) : ""),
    el("div", { class: "row tight nowrap" },
      el("button", { class: "btn small", onclick: () => scheduleAction(s, "run-now") }, "Run now"),
      el("button", { class: "btn small ghost", onclick: () => scheduleDialog(s) }, "Edit"),
      el("button", { class: "btn small ghost", onclick: async () => {
        if (await confirmModal(`Delete ${s.name}?`, "Messages it already sent stay in the agent's chat.", "Delete", true)) scheduleAction(s, "delete");
      } }, "Delete"), toggle));
}
async function scheduleAction(s, action) {
  try {
    const r = await api("POST", `/api/schedules/${s.id}/${action}`, {});
    Object.assign(SCHED, { list: r.schedules || [], loaded: true });
    if (action === "run-now") toast(`Sent to ${agentName(s.agent)}`);
    if (action === "delete") toast("Schedule deleted");
  } catch (e) { toast(e.message, true); await loadSchedules(); return; }
  renderSchedules();
  if (action === "run-now") loadState();
}

// The Add and Edit form, in a dialog. aid preselects an agent (the agent's ··· menu).
function scheduleDialog(s, aid) {
  const agents = (STATE?.agents_list || []).filter((a) => !a.archived || a.id === s?.agent);
  if (!agents.length) { toast("Create an agent first.", true); return; }
  const field = (label, input) => el("label", { class: "field" }, el("span", { class: "label" }, label), input);
  const pick = el("select", { class: "input", "aria-label": "Agent" }, agents.map((a) => el("option", { value: a.id }, a.name)));
  pick.value = s?.agent || aid || agents[0].id;
  const name = el("input", { class: "input", maxlength: 60, value: s?.name || "", placeholder: "Daily log digest" });
  const prompt = el("textarea", { class: "editor", rows: 5, maxlength: 4000, value: s?.prompt || "", spellcheck: true,
    placeholder: "Read yesterday's logs and write a short digest to ~/outbox/digest.md." });
  const kind = el("select", { class: "input", "aria-label": "Repeat" }, SCHED_KINDS.map(([v, label]) => el("option", { value: v }, label)));
  kind.value = s?.kind || "daily";
  const at = el("input", { class: "input", type: "time", value: s?.at || "09:00" });
  const day = el("select", { class: "input", "aria-label": "Day" }, WEEKDAYS.map((d, i) => el("option", { value: String(i) }, d)));
  day.value = String(s?.day ?? 0);
  const hours = el("input", { class: "input", type: "number", min: 1, max: 168, value: String(s?.hours || 12) });
  const date = el("input", { class: "input", type: "date", value: s?.date || "" });
  let on = s ? s.enabled : true;
  const onSw = sw(on, (v, b) => { on = v; setSw(b, v); });
  const fAt = field("Time", at), fDay = field("Day", day), fHours = field("Every how many hours", hours), fDate = field("Date", date);
  const showFields = () => {
    const k = kind.value;
    fAt.hidden = k === "every"; fDay.hidden = k !== "weekly"; fHours.hidden = k !== "every"; fDate.hidden = k !== "once";
  };
  kind.addEventListener("change", showFields);
  showFields();
  const done = () => { back.remove(); document.removeEventListener("keydown", esc, true); };
  const esc = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(); } };
  const save = el("button", { class: "btn primary" }, s ? "Save" : "Add schedule");
  save.addEventListener("click", async () => {
    const body = { agent: pick.value, name: name.value.trim(), prompt: prompt.value.trim(), kind: kind.value, at: at.value,
      day: +day.value, hours: Math.round(+hours.value), date: date.value, enabled: on };
    save.disabled = true;
    try {
      const r = await api("POST", s ? `/api/schedules/${s.id}` : "/api/schedules", body);
      Object.assign(SCHED, { list: r.schedules || [], loaded: true });
      done();
      toast(s ? "Schedule saved" : `Scheduled for ${agentName(body.agent)}`);
      renderSchedules();
    } catch (e) { save.disabled = false; toast(e.message, true); }
  });
  const back = el("div", { class: "modal-back", onclick: (e) => { if (e.target === back) done(); } },
    el("div", { class: "modal wide", role: "dialog", "aria-modal": "true" },
      el("h3", {}, s ? "Edit schedule" : "Schedule a message"),
      el("div", { class: "stack tight" }, field("Agent", pick), field("Name", name), field("Message", prompt),
        el("div", { class: "set-grid" }, field("Repeat", kind), fDay, fDate, fAt, fHours),
        el("label", { class: "row nowrap" }, onSw, el("span", {}, "On")),
        el("div", { class: "muted small pretty" }, "In this PC's local time. It goes in as a normal message once the agent's turn is over, "
          + "and a stopped agent is started for it.")),
      el("div", { class: "actions" }, el("button", { class: "btn ghost", onclick: done }, "Cancel"), save)));
  document.addEventListener("keydown", esc, true);
  document.body.append(back);
  syncBack();
  (s ? prompt : name).focus();
}

// The phone's More → Schedules: a list to read. Changes are made on the PC.
async function schedulesSheet(anchor) {
  await loadSchedules();
  const rows = SCHED.list.map((s) => el("div", { class: "list-row" }, el("div", { class: "grow stack0" }, el("strong", {}, s.name),
    el("span", { class: "muted small" }, [agentName(s.agent), scheduleWords(s), scheduleNext(s)].join(" · ")),
    s.error ? el("span", { class: "err small pretty" }, `Failed: ${s.error}`) : "")));
  openPop(anchor, el("div", { class: "stack tight" }, el("h4", {}, "Schedules"),
    SCHED.error ? el("div", { class: "err" }, SCHED.error.message) : rows.length ? el("div", {}, ...rows) : el("div", { class: "muted" }, "No schedules yet."),
    el("div", { class: "muted small pretty" }, `Times are the PC's local time${SCHED.zone ? ` (${SCHED.zone})` : ""}. Add and change schedules in Settings on your PC.`)));
}
