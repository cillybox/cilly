"""Questions an agent asks the user: ~/ask/<name>.json in the VM, version 1.

    {"version": 1, "questions": [{"header": "Database", "question": "Which database should the plugin use?",
      "options": [{"label": "SQLite", "description": "One file, no server."}, {"label": "MySQL"}], "multi": false}]}

Or work to review, with images and files from ~/outbox, answered with Approve or Redo:

    {"version": 1, "review": {"title": "Sprites, second draft", "note": "Markdown", "images": ["idle.png"], "files": ["sheet.json"]}}

The file comes from the VM, so it's untrusted: everything is checked here, cleaned to plain text, and
anything that doesn't fit is refused with a reason the chat shows.  Unknown keys are ignored."""

from __future__ import annotations

import json
import re

from .projects import clean_text, size_text

FILE_MAX = 16 * 1024   # bytes per file
FILES_MAX = 4          # files per task (more are refused)
QUESTIONS = (1, 4)
OPTIONS = (2, 4)
HEADER_MAX, QUESTION_MAX, LABEL_MAX, DESCRIPTION_MAX, OTHER_MAX = 12, 600, 80, 200, 2000
TITLE_MAX, NOTE_MAX, PATHS_MAX, PATH_MAX = 80, 1000, 6, 300
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json")
# the same names the chat takes for outbox images; the runner reads them without following links
OUTBOX_PATH = re.compile(r"[A-Za-z0-9._ @+=,()-][A-Za-z0-9._ @+=,()/-]*")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


class AskError(ValueError):
    pass


def _line(v, what: str, limit: int, required: bool = True) -> str:
    """One line of plain text: control and invisible characters out, whitespace collapsed."""
    if v is None and not required:
        return ""
    if not isinstance(v, str):
        raise AskError(f"{what} must be text")
    s = " ".join(clean_text(v, 10 * limit).split())
    if required and not s:
        raise AskError(f"{what} is empty")
    if len(s) > limit:
        raise AskError(f"{what} is longer than {limit} characters")
    return s


def _load(name, text) -> dict:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise AskError("the file name must be letters, digits, dots, dashes or underscores, ending in .json")
    if not isinstance(text, str) or len(text.encode("utf-8", "surrogatepass")) > FILE_MAX:
        raise AskError(f"the file is larger than {size_text(FILE_MAX)}")
    try:
        doc = json.loads(text)
    except ValueError:
        raise AskError("the file isn't valid JSON") from None
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise AskError('the file needs "version": 1')
    return doc


def parse_ask(name, text) -> dict:
    """One ~/ask file, cleaned: {"questions": [...]} or {"review": {...}}, or AskError with the reason."""
    doc = _load(name, text)
    if "review" in doc:
        if "questions" in doc:
            raise AskError("a file has questions or a review, not both")
        return {"review": _review(doc["review"])}
    return {"questions": _questions(doc)}


def parse(name, text) -> list:
    """The questions in one ~/ask file, cleaned, or AskError with the reason."""
    return _questions(_load(name, text))


def _questions(doc: dict) -> list:
    qs = doc.get("questions")
    if not isinstance(qs, list) or not QUESTIONS[0] <= len(qs) <= QUESTIONS[1]:
        raise AskError(f"it needs {QUESTIONS[0]} to {QUESTIONS[1]} questions")
    out = []
    for i, q in enumerate(qs, 1):
        if not isinstance(q, dict):
            raise AskError(f"question {i} isn't an object")
        opts = q.get("options")
        if not isinstance(opts, list) or not OPTIONS[0] <= len(opts) <= OPTIONS[1]:
            raise AskError(f"question {i} needs {OPTIONS[0]} to {OPTIONS[1]} options")
        if not isinstance(q.get("multi", False), bool):
            raise AskError(f'question {i}: "multi" must be true or false')
        options = []
        for j, o in enumerate(opts, 1):
            if not isinstance(o, dict):
                raise AskError(f"question {i}, option {j} isn't an object")
            options.append({"label": _line(o.get("label"), f"question {i}, option {j}: the label", LABEL_MAX),
                            "description": _line(o.get("description"), f"question {i}, option {j}: the description",
                                                 DESCRIPTION_MAX, required=False)})
        if len({o["label"].lower() for o in options}) < len(options):
            raise AskError(f"question {i} has two options with the same label")
        out.append({"header": _line(q.get("header"), f"question {i}: the header", HEADER_MAX),
                    "question": _line(q.get("question"), f"question {i}: the question", QUESTION_MAX),
                    "options": options, "multi": q.get("multi", False)})
    return out


def _paths(v, what: str, images: bool) -> list:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > PATHS_MAX:
        raise AskError(f'"{what}" must be a list of at most {PATHS_MAX} paths under ~/outbox')
    for i, p in enumerate(v, 1):
        if (not isinstance(p, str) or len(p) > PATH_MAX or not OUTBOX_PATH.fullmatch(p)
                or any(part in ("", ".", "..") for part in p.split("/"))):
            raise AskError(f"{what} {i} must be a path under ~/outbox, like shots/home.png")
        if images and not p.lower().endswith(IMAGE_EXT):
            raise AskError(f"images {i} must be a PNG, JPEG, GIF or WebP file")
    return list(v)


def _review(r) -> dict:
    if not isinstance(r, dict):
        raise AskError("\"review\" isn't an object")
    note = r.get("note")
    if note is not None and not isinstance(note, str):
        raise AskError("the note must be text")
    note = clean_text(note, 10 * NOTE_MAX)
    if len(note) > NOTE_MAX:
        raise AskError(f"the note is longer than {NOTE_MAX} characters")
    return {"title": _line(r.get("title"), "the title", TITLE_MAX), "note": note,
            "images": _paths(r.get("images"), "images", True), "files": _paths(r.get("files"), "files", False)}


def review_answer(name: str, review: dict, given) -> str:
    """Approve or Redo, checked, as the message the agent gets.  It names the file and the image, so
    the agent knows which draft is meant."""
    if not isinstance(given, dict) or given.get("verdict") not in ("approve", "redo"):
        raise AskError("pick Approve or Redo")
    note = given.get("note") or ""
    if not isinstance(note, str):
        raise AskError("the note must be text")
    note = clean_text(note, 10 * OTHER_MAX)
    if len(note) > OTHER_MAX:
        raise AskError(f"the note is longer than {OTHER_MAX} characters")
    images, image = review["images"], given.get("image")
    if image is None and len(images) == 1:
        image = 1
    if image is not None and (not isinstance(image, int) or isinstance(image, bool) or not 1 <= image <= len(images)):
        raise AskError("the note is about an image that isn't there")
    head = f'Review of "{review["title"]}" (ask {name}): {given["verdict"]}'
    if given["verdict"] == "approve":
        return f"{head}. {note}" if note else head
    if not note:
        raise AskError("say what should change")
    about = f"About image {image} ({images[image - 1]}): " if image else "About all images: " if images else ""
    return f"{head}. {about}{note}"


def answers(questions: list, given) -> list:
    """Your answers, checked against the questions: for each, the labels you picked and your own words."""
    if not isinstance(given, list) or len(given) != len(questions):
        raise AskError("answer every question")
    out = []
    for i, (q, a) in enumerate(zip(questions, given), 1):
        if not isinstance(a, dict):
            raise AskError(f"answer {i} isn't an object")
        picked, other = a.get("picked", []), a.get("other") or ""
        if (not isinstance(picked, list) or not all(isinstance(p, int) and not isinstance(p, bool) for p in picked)
                or len(set(picked)) != len(picked) or any(not 0 <= p < len(q["options"]) for p in picked)):
            raise AskError(f"answer {i} picks an option that isn't there")
        other = _line(other, f"answer {i}", OTHER_MAX, required=False)
        if not picked and not other:
            raise AskError(f"question {i} has no answer yet")
        if not q["multi"] and len(picked) + bool(other) > 1:
            raise AskError(f"question {i} takes one answer")
        out.append({"picked": [q["options"][p]["label"] for p in sorted(picked)], "other": other})
    return out


def refused_note(recs: list) -> str:
    """Added to your next message: which question files weren't shown, and why.  Without it the agent
    waits for answers that never come.  The reasons are the panel's own words, never text from the VM."""
    lines = [f"- ~/ask/{r['name']}: {r['error']}" if r["name"] != "?" else f"- {r['error']}" for r in recs]
    return ("A note from cilly. The user never saw your questions, because these files were refused:\n" + "\n".join(lines)
            + f"\nIf you still need answers, write them again with {QUESTIONS[0]} to {QUESTIONS[1]} questions per file "
            f"and {OPTIONS[0]} to {OPTIONS[1]} options per question.")


def answer_message(name: str, questions: list, picked: list) -> str:
    """The message the agent gets: each question quoted, with the answer under it."""
    parts = [f"My answers to your questions in ~/ask/{name}:"]
    for q, a in zip(questions, picked):
        said = ", ".join(a["picked"] + ([f"in my own words: {a['other']}"] if a["other"] else []))
        parts.append(f"> {q['header']}: {q['question']}\n{said}")
    return "\n\n".join(parts)
