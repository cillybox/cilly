"""An agent's backlog: work you plan for it.  Items you add, or the agent suggests and you approve,
wait until you send one to the agent (Do now).  The agent can only suggest items and say it did one.

Everything here works on the agent's meta dict.  The caller holds the agent's lock and saves.
"""

from __future__ import annotations

import hashlib
import re
import secrets

from .projects import _now, clean_text

MAX_ITEMS = 200
MAX_PENDING = 50
MAX_TEXT = 500
MAX_SEEN = 2000
STATES = ("open", "doing", "done", "check")  # check: the agent says it did it, you haven't confirmed
PRIORITIES = ("high", "normal", "low")
PRIORITY_RANK = {p: i for i, p in enumerate(PRIORITIES)}
FILE, DONE_FILE, DOING_FILE = "backlog.md", "backlog-done.md", "backlog-doing.md"  # in the agent's ~/outbox/
LISTED = 30  # open items named in CLAUDE.md


class BacklogError(Exception):
    pass


def _hex8(v) -> str | None:
    return v if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{8}", v) else None


def _priority(v) -> str:
    return v if v in PRIORITIES else "normal"


def parse_priority(line: str) -> tuple[str, str]:
    """A suggested line may start with "high:", "low:" or "[high]": the priority and the text after it."""
    m = re.match(r"\s*(?:\[(high|normal|low)\]|(high|normal|low):)\s*(.*)", line, re.I | re.S)
    return ((m.group(1) or m.group(2)).lower(), m.group(3)) if m else ("normal", line)


def _state(n: dict) -> dict:
    """An item's state, the task and agent it was sent to, when its state last changed, and how often
    it went from doing back to open."""
    b = n.get("bounces")
    return {"state": n.get("state") if n.get("state") in STATES else "open", "task": _hex8(n.get("task")), "agent_id": _hex8(n.get("agent_id")),
            "changed": str(n.get("changed") or n.get("created") or "")[:40], "bounces": b if type(b) is int and 0 <= b <= 1000 else 0}


def _items(raw, limit: int, with_state: bool) -> list:
    out = []
    for n in raw if isinstance(raw, list) else []:
        if not isinstance(n, dict) or not _hex8(n.get("id")) or not clean_text(n.get("text"), MAX_TEXT):
            continue
        item = {"id": n["id"], "text": clean_text(n.get("text"), MAX_TEXT), "created": str(n.get("created") or "")[:40],
                "agent": n.get("agent") if isinstance(n.get("agent"), str) else None, "priority": _priority(n.get("priority"))}
        out.append(dict(item, **_state(n)) if with_state else item)
    return out[-limit:]


def clean(meta: dict) -> None:
    """Checks the backlog in a meta.json read from disk, which can be edited by hand."""
    meta["backlog"] = _items(meta.get("backlog"), MAX_ITEMS, True)
    meta["backlog_pending"] = _items(meta.get("backlog_pending"), MAX_PENDING, False)
    seen = meta.get("backlog_seen")
    meta["backlog_seen"] = [h for h in seen if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{16}", h)][-MAX_SEEN:] if isinstance(seen, list) else []


def _new(text: str, agent: str | None, priority: str = "normal") -> dict:
    return {"id": secrets.token_hex(4), "text": text, "created": _now(), "agent": agent, "priority": priority}


def _checked_priority(v) -> str:
    if v not in PRIORITIES:
        raise BacklogError("bad priority")
    return v


def _item(meta: dict, iid: str) -> dict:
    n = next((n for n in meta.get("backlog", []) if n["id"] == iid), None)
    if not n:
        raise BacklogError("no such backlog item")
    return n


def _full(meta: dict) -> None:
    if len(meta.setdefault("backlog", [])) >= MAX_ITEMS:
        raise BacklogError(f"An agent keeps at most {MAX_ITEMS} backlog items. Remove some first.")


def propose(meta: dict, texts: list[str]) -> list[dict]:
    """Items the agent suggested.  Each wording is only ever proposed once, so a file the agent
    keeps adding to doesn't bring back what you already approved or dismissed."""
    pending, seen = meta.setdefault("backlog_pending", []), meta.setdefault("backlog_seen", [])
    new = []
    for t in texts[:20]:
        priority, t = parse_priority(t)
        t = clean_text(t, MAX_TEXT)
        h = hashlib.sha256(" ".join(t.lower().split()).encode()).hexdigest()[:16]
        if not t or h in seen or len(pending) >= MAX_PENDING:
            continue
        seen.append(h)
        n = _new(t, meta.get("id"), priority)
        pending.append(n)
        new.append(n)
    meta["backlog_seen"] = seen[-MAX_SEEN:]
    return new


def decide(meta: dict, iid: str, approve: bool, text: str | None = None, priority: str | None = None) -> None:
    """Approving keeps the suggested priority unless you pick one."""
    priority = _checked_priority(priority) if priority is not None else None
    pending = meta.setdefault("backlog_pending", [])
    n = next((n for n in pending if n["id"] == iid), None)
    if not n:
        raise BacklogError("That backlog item was already handled.")
    if approve:
        _full(meta)  # before it leaves the pending list: it stays there
    meta["backlog_pending"] = [x for x in pending if x["id"] != iid]
    if approve:
        # cleaned first: an edit of nothing but invisible characters keeps the suggestion's text
        created = _now()
        meta["backlog"].append(dict(n, text=clean_text(text, MAX_TEXT) or n["text"], created=created, priority=priority or _priority(n.get("priority")),
                                    **_state({"created": created})))


def add(meta: dict, text: str, priority: str | None = None) -> dict:
    text = clean_text(text, MAX_TEXT)
    if not text:
        raise BacklogError("Write the item first.")
    priority = _checked_priority(priority) if priority is not None else "normal"
    _full(meta)
    n = _new(text, None, priority)
    n.update(_state(n))
    meta["backlog"].append(n)
    return n


def set_state(meta: dict, iid: str, state: str, task: str | None = None, agent_id: str | None = None) -> dict:
    if state not in STATES:
        raise BacklogError("bad state")
    n = _item(meta, iid)
    if n["state"] != state:
        n["changed"] = _now()
        if (n["state"], state) == ("doing", "open"):
            n["bounces"] = n.get("bounces", 0) + 1
    n.update(state=state, task=_hex8(task), agent_id=_hex8(agent_id))
    return n


def set_priority(meta: dict, iid: str, priority) -> dict:
    n = _item(meta, iid)
    n["priority"] = _checked_priority(priority)
    return n


def remove(meta: dict, iid: str) -> None:
    _item(meta, iid)
    meta["backlog"] = [n for n in meta["backlog"] if n["id"] != iid]


def done_reports(meta: dict, ids: list) -> list[dict]:
    """Items the agent says it did: they wait for you to confirm.  Anything but a known open or
    doing item's id is ignored."""
    ids = {i for i in ids[:200] if _hex8(i)}
    hit = [n for n in meta.get("backlog", []) if n["id"] in ids and n["state"] in ("open", "doing")]
    for n in hit:
        n.update(state="check", agent_id=_hex8(meta.get("id")) or n["agent_id"], changed=_now())
    return [dict(n) for n in hit]


def doing_reports(meta: dict, ids: list, task: str | None) -> list[dict]:
    """Items the agent says it started on its own, in the task that just ended.  Anything but a known
    open item's id is ignored."""
    ids = {i for i in ids[:200] if _hex8(i)}
    hit = [n for n in meta.get("backlog", []) if n["id"] in ids and n["state"] == "open"]
    for n in hit:
        set_state(meta, n["id"], "doing", task, meta.get("id"))
    return [dict(n) for n in hit]


def live(meta: dict) -> list[dict]:
    return [n for n in meta.get("backlog", []) if n["state"] in ("open", "doing")]


def progress(metas: list[dict]) -> dict:
    """Done items of all the agents' backlogs, and all of them.  Dismissed suggestions never got in."""
    items = [n for m in metas for n in m.get("backlog", [])]
    return {"done": sum(n["state"] == "done" for n in items), "total": len(items)}


def notes(meta: dict) -> str:
    """The backlog's part of the agent's CLAUDE.md: its open items, and how to suggest one or say it's done."""
    items = sorted(live(meta), key=lambda n: (PRIORITY_RANK[_priority(n.get("priority"))], n["created"]))
    out = ["# Your backlog (added by cilly)", ""]
    if items:
        out += ["Work the user plans for you. The user sends you an item when it's time for it. When the user asks you to pick "
                "what to do next, take the open item with the highest priority, oldest first, and say which id you're on.", ""]
        out += [f"- {n['id']} ({_priority(n.get('priority'))}): {' '.join(n['text'].split())}" + (" (being worked on)" if n["state"] == "doing" else "")
                for n in items[:LISTED]]
        out += ([f"- and {len(items) - LISTED} more"] if len(items) > LISTED else []) + [""]
    out += [f"To suggest an item, add it as one line to ~/outbox/{FILE}. Start the line with \"high:\" or \"low:\" to suggest its priority "
            f"(normal otherwise). The user reviews each suggestion first. When you start an item, write its id as one line to "
            f"~/outbox/{DOING_FILE}. When you finished one, write its id as one line to ~/outbox/{DONE_FILE}, and the user confirms it.", ""]
    return "\n".join(out)
