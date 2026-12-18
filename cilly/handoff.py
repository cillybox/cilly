"""Research deliveries: text files a research agent wrote to ~/outbox/.

They arrive over the control port and may later be forwarded into a coding
agent's /inbox.  The content is untrusted (it came from the open web), so:
* only UTF-8 text files, with safe relative names, limited size and count,
* no git repositories (exports.git_left_out): those files are left out,
* stored as plain data under the research agent's directory,
* shown in the panel as text, never rendered as HTML,
* forwarded to a coding agent only when you approve it (or when you turned
  on auto-forwarding for that coding agent).

A coding agent's handoff to another coding agent (~/outbox/handoff/<name>.json)
goes the same way: its files are checked and stored like findings, and they
reach the other agent's /inbox only when you approve it.  A handoff may also
carry files that aren't text (a Blob, which only the panel makes from what it
read itself): stored as they are, never shown, never executable.
"""

from __future__ import annotations

import codecs
import json
import os
import re
import secrets
import shutil
import time
from typing import NamedTuple

MAX_FILES = 200
MAX_FILE = 1024 * 1024
_SAFE = re.compile(r"^[A-Za-z0-9._@+=,-][A-Za-z0-9._@+=, -]{0,120}$")
_O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


HANDOFF_FILES = 10
WHY_MAX = 500
MESSAGE_MAX = 4000
REQUEST_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")
REPLY_NAME = re.compile(r"^reply-([0-9a-f]{8})\.(md|json)$")
_MAGIC = ((b"PK\x03\x04", 0, "zip"), (b"\x89PNG\r\n\x1a\n", 0, "png"), (b"\xff\xd8\xff", 0, "jpg"), (b"%PDF-", 0, "pdf"),
          (b"\x1f\x8b", 0, "gz"), (b"ustar", 257, "tar"))


class HandoffError(Exception):
    pass


class Blob(NamedTuple):
    """A file that isn't text, read from a VM into `tmp` on the host."""
    tmp: str
    size: int
    kind: str


def size_text(n: int) -> str:
    """ "64 MB", "1.5 MB", "300 KB", "20 bytes" (1 MB is 1024 KB)."""
    for unit, size in (("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= size:
            return f"{n / size:.1f}".removesuffix(".0") + " " + unit
    return f"{n} bytes"


def kind_of(head: bytes) -> str:
    """A short name for what a file that isn't text is, from its first 512 bytes."""
    for magic, at, name in _MAGIC:
        if head[at:at + len(magic)] == magic:
            return "jar" if name == "zip" and head[30:39] == b"META-INF/" else name
    return "binary"


def is_text(path: str) -> bool:
    """UTF-8 throughout, with no NUL."""
    dec = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                if b"\x00" in chunk:
                    return False
                dec.decode(chunk)
        dec.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return True


def spool(agent_dir: str) -> str:
    """A new empty file (0600) under the agent's deliveries, for a file read from its VM."""
    p = os.path.join(deliveries_dir(agent_dir), "tmp-" + secrets.token_hex(8))
    os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
    return p


def discard(files) -> None:
    """The temporary files of Blobs that weren't stored."""
    for _, c in files:
        if isinstance(c, Blob):
            try:
                os.unlink(c.tmp)
            except FileNotFoundError:
                pass


def parse_reply(text: str) -> dict:
    """A receiver's ~/outbox/handoff/reply-<id>.json: a message, files in ~/outbox, or both."""
    try:
        d = json.loads(text)
    except ValueError:
        raise HandoffError("it isn't valid JSON") from None
    if not isinstance(d, dict):
        raise HandoffError("it isn't a JSON object")
    message, files = d.get("message", ""), d.get("files", [])
    if not isinstance(message, str):
        raise HandoffError('"message" must be text')
    if len(message) > MESSAGE_MAX:
        raise HandoffError(f'"message" is longer than {MESSAGE_MAX} characters')
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise HandoffError('"files" must list files in ~/outbox')
    if not message.strip() and not files:
        raise HandoffError('it needs a "message" or "files"')
    if len(files) > HANDOFF_FILES:
        raise HandoffError(f"it lists more than {HANDOFF_FILES} files")
    paths = [f.removeprefix("~/outbox/").strip("/") for f in files]
    if not all(safe_path(p) for p in paths):
        raise HandoffError("a file name has characters the panel doesn't take, or isn't under ~/outbox")
    if len(set(paths)) != len(paths):
        raise HandoffError("a file is listed twice")
    if message.strip() and "reply.md" in paths:
        raise HandoffError("reply.md is where the message goes, so give that file another name")
    return {"message": message.strip(), "files": paths}


def check_handoff(files: list) -> list:
    """A handoff's files (path, text or Blob), as the panel read them: none inside a Git folder,
    none under a file of the same name."""
    from .exports import HEAD_PEEK, git_left_out, is_head_name, left_out_by
    seen = {p for p, _ in files}
    for path, _ in files:
        if any("/".join(path.split("/")[:i]) in seen for i in range(1, path.count("/") + 1)):
            raise HandoffError(f"{path[:80]} is inside a file of the same name")

    def head(path, c):
        if not is_head_name(path.split("/")[-1]):
            return None
        if isinstance(c, Blob):
            with open(c.tmp, "rb") as f:
                return f.read(HEAD_PEEK)
        return c.encode()[:HEAD_PEEK]
    left = git_left_out((p.split("/"), head(p, c)) for p, c in files)
    keep = [(p, c) for p, c in files if left_out_by(p.split("/"), left) is None]
    if files and not keep:
        raise HandoffError("every file is in a Git folder, which the panel leaves out")
    discard([f for f in files if f not in keep])
    return keep


def safe_path(path: str) -> bool:
    parts = path.split("/")
    return len(parts) <= 4 and not any(p in ("", ".", "..") or not _SAFE.fullmatch(p) for p in parts)


def parse_request(text: str) -> dict:
    """An agent's ~/outbox/handoff/<name>.json: who it's for, why, which ~/outbox files, and what to do.
    The reasons it gives are the panel's own words, never text from the file."""
    try:
        d = json.loads(text)
    except ValueError:
        raise HandoffError("it isn't valid JSON") from None
    if not isinstance(d, dict):
        raise HandoffError("it isn't a JSON object")
    to, why, files = d.get("to"), d.get("why"), d.get("files")
    message, reply = d.get("message", ""), d.get("reply", False)
    if not isinstance(to, str) or not to.strip() or len(to) > 80:
        raise HandoffError('"to" must name an agent')
    if not isinstance(why, str) or not why.strip():
        raise HandoffError('"why" is missing')
    if len(why) > WHY_MAX:
        raise HandoffError(f'"why" is longer than {WHY_MAX} characters')
    if not isinstance(message, str):
        raise HandoffError('"message" must be text')
    if len(message) > MESSAGE_MAX:
        raise HandoffError(f'"message" is longer than {MESSAGE_MAX} characters')
    if not isinstance(reply, bool):
        raise HandoffError('"reply" must be true or false')
    paths = outbox_paths(files)
    if not paths and not message.strip():
        raise HandoffError('it needs "files", a "message", or both')
    return {"to": to.strip(), "why": " ".join(why.split()), "files": paths, "message": message.strip(), "reply": reply}


def outbox_paths(files) -> list[str]:
    """A request's "files": paths under ~/outbox, as the panel takes them.  None is no files."""
    if files is None:
        files = []
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise HandoffError('"files" must be a list of files in ~/outbox')
    if len(files) > HANDOFF_FILES:
        raise HandoffError(f"it lists more than {HANDOFF_FILES} files")
    paths = [f.removeprefix("~/outbox/").strip("/") for f in files]
    if not all(safe_path(p) for p in paths):
        raise HandoffError("a file name has characters the panel doesn't take, or isn't under ~/outbox")
    if len(set(paths)) != len(paths):
        raise HandoffError("a file is listed twice")
    return paths


def validate_files(files, max_total: int) -> tuple[list[tuple[str, str]], int]:
    """The files to store, and how many git folders were left out of them."""
    from .exports import HEAD_PEEK, git_left_out, is_head_name, left_out_by
    if not isinstance(files, list) or not files:
        raise HandoffError("no files")
    if len(files) > MAX_FILES:
        raise HandoffError("too many files")
    out, total, seen = [], 0, set()
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("content"), str):
            raise HandoffError("malformed file entry")
        parts = f["path"].split("/")
        if not safe_path(f["path"]):
            raise HandoffError(f"unsafe file name {f['path'][:80]!r}")
        data = f["content"].encode("utf-8", "strict")
        if "\x00" in f["content"]:
            raise HandoffError("binary content")
        total += len(data)
        if len(data) > MAX_FILE or total > max_total:
            raise HandoffError("delivery too large")
        path = "/".join(parts)
        if path in seen:
            raise HandoffError("duplicate file")
        seen.add(path)
        out.append((path, f["content"]))
    for path, _ in out:
        if any("/".join(path.split("/")[:i]) in seen for i in range(1, path.count("/") + 1)):
            raise HandoffError(f"{path[:80]!r} is inside a file of the same name")
    left = git_left_out((p.split("/"), c.encode()[:HEAD_PEEK] if is_head_name(p.split("/")[-1]) else None) for p, c in out)
    keep = [(p, c) for p, c in out if left_out_by(p.split("/"), left) is None]
    if not keep:
        raise HandoffError("no files")
    return keep, len({left_out_by(p.split("/"), left) for p, _ in out} - {None})


def deliveries_dir(agent_dir: str) -> str:
    d = os.path.join(agent_dir, "deliveries")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def store(agent_dir: str, files: list[tuple[str, str]], info: dict) -> dict:
    did = secrets.token_hex(4)
    root = os.path.join(deliveries_dir(agent_dir), did)
    os.mkdir(root, 0o700)
    os.mkdir(os.path.join(root, "files"), 0o700)
    rfd = os.open(os.path.join(root, "files"), _O_DIR)
    try:
        _write_files(rfd, files)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)  # nothing half-written stays behind
        raise
    finally:
        os.close(rfd)
    meta = dict(info, id=did, created=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                files=[{"path": p, "size": c.size, "kind": c.kind} if isinstance(c, Blob) else {"path": p, "size": len(c.encode())}
                       for p, c in files], forwarded_to=[])
    save_meta(agent_dir, meta)
    return meta


def _write_files(rfd: int, files: list) -> None:
    for path, content in files:
        *dirs, name = path.split("/")
        fd = os.dup(rfd)
        try:
            for d in dirs:
                try:
                    os.mkdir(d, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                nfd = os.open(d, _O_DIR, dir_fd=fd)
                os.close(fd)
                fd = nfd
            if isinstance(content, Blob):  # moved in, never overwriting; spool made it 0600
                os.link(content.tmp, name, dst_dir_fd=fd, follow_symlinks=False)
                os.unlink(content.tmp)
                continue
            ffd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                          0o600, dir_fd=fd)
        finally:
            os.close(fd)
        with os.fdopen(ffd, "w", encoding="utf-8") as fh:
            fh.write(content)


def save_meta(agent_dir: str, meta: dict) -> None:
    p = os.path.join(deliveries_dir(agent_dir), meta["id"], "delivery.json")
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(meta, f, indent=2)
    os.replace(tmp, p)


def list_all(agent_dir: str) -> list[dict]:
    out = []
    d = os.path.join(agent_dir, "deliveries")
    if not os.path.isdir(d):
        return out
    for did in os.listdir(d):
        p = os.path.join(d, did, "delivery.json")
        if re.fullmatch(r"[0-9a-f]{8}", did) and os.path.isfile(p):
            with open(p) as f:
                out.append(json.load(f))
    return sorted(out, key=lambda m: m["created"], reverse=True)


def get(agent_dir: str, did: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{8}", did):
        raise HandoffError("bad delivery id")
    p = os.path.join(agent_dir, "deliveries", did, "delivery.json")
    try:
        with open(p) as f:
            return json.load(f)
    except FileNotFoundError:
        raise HandoffError("no such delivery") from None


def read_files(agent_dir: str, did: str, local: bool = False) -> list[dict]:
    """Text files with their content.  A file that isn't text by its size and kind, and with local,
    where it is on the host, to send it on."""
    meta = get(agent_dir, did)
    root = os.path.join(agent_dir, "deliveries", did, "files")
    out = []
    for f in meta["files"]:
        if "kind" in f:
            out.append({"path": f["path"], "size": f["size"], "kind": f["kind"]}
                       | ({"local": os.path.join(root, f["path"])} if local else {}))
            continue
        fd = os.open(os.path.join(root, f["path"]), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, encoding="utf-8") as fh:
            out.append({"path": f["path"], "content": fh.read(MAX_FILE)})
    return out
