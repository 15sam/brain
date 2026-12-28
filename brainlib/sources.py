"""Read-only adapters. Each one yields plain dicts describing sessions.

Nothing in this file opens a Claude, agy, Codex or note file for writing.
"""
import functools
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import common as C

MAX_PROMPT = 700
LOOK = 8000                      # how much of one message is looked at before it is shortened
KEEP_FIRST, KEEP_LAST = 60, 340
PARSER_VERSION = 18
TURNS, REPLY = 40, 1200           # recent questions kept together with how each was answered


# What a damaged or unexpected record can raise. It costs that record, never the whole index.
BAD_RECORD = (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError, OverflowError)


def parse_time(s):
    if not s or str(s).startswith("0001"):
        return 0.0
    # Python 3.10 only reads 3 or 6 digits after the dot
    s = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), str(s)).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0.0


_TEMP = ("/tmp/", "/var/tmp/", "/private/tmp/", "/private/var/tmp/", "/var/folders/", "/private/var/folders/")


def is_temp(path):
    if not path:
        return False
    path = f"{C.slashed(path)}/"
    return path.startswith(_TEMP) or C.system.WINDOWS and "/appdata/local/temp/" in path.lower()


# ---------------------------------------------------------------- Claude Code

_NOISE = re.compile(r"<(system-reminder|local-command-caveat)>.*?</\1>", re.S)
_PASTE = re.compile(r"</?pasted_content[^>]*>")


def human_text(content):
    """What the person typed, or None for tool results, notifications and the like."""
    if isinstance(content, list):
        content = "\n".join(C.whole(b.get("text")) for b in content
                            if isinstance(b, dict) and b.get("type") == "text")
    text = _NOISE.sub("", str(content or "")).strip()
    if not text or text.startswith(("<task-notification>", "<local-command-stdout>",
                                    "<local-command-stderr>", "<bash-stdout>", "<bash-stderr>", "[Request interrupted",
                                    "This session is being continued from")):
        return None
    if "<command-name>" in text:
        m = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        text = m.group(1).strip() if m else ""
    text = _PASTE.sub("", text).strip()
    return text or None


def new_claude_state():
    return {"v": PARSER_VERSION, "offset": 0, "head": "", "tail": "", "custom": "", "ai": "", "cwds": [],
            "created": 0, "updated": 0, "n": 0, "first": "", "early": [], "late": [],
            "last": "", "files": [], "entry": "", "turns": [],
            "refused": False, "owner": "", "parent": "", "replied": 0, "continues": "", "queued": []}


def scan_claude(job):
    return _scan(job, new_claude_state, _claude_wants, _claude_record)


def _claude_wants(line):
    return b'"type":"tool_result"' not in line and (
        b'"type":"user"' in line or b'"type":"assistant"' in line
        or b'"queued_command"' in line or b'-title"' in line or b'"type":"summary"' in line
        or b'"session-owner"' in line)


def _before(fh, offset):
    """Fingerprint of the bytes just before `offset`: is this still the file that was read last time?"""
    fh.seek(max(0, offset - 512))
    return hashlib.sha1(fh.read(min(offset, 512))).hexdigest() if offset else ""


def _scan(job, blank, wants, record):
    """Parse only what was appended since `state`. Returns (path, size, mtime, state)."""
    path, state = job
    st = os.stat(path)
    with open(path, "rb") as fh:
        head = hashlib.sha1(fh.read(256)).hexdigest() if st.st_size >= 256 else ""
        if (not state or state.get("v") != PARSER_VERSION or state["offset"] > st.st_size
                or (state["head"] and state["head"] != head) or state["tail"] != _before(fh, state["offset"])):
            state = blank()
        state["head"] = head
        fh.seek(state["offset"])
        for line in fh:
            if not line.endswith(b"\n"):
                break                       # half-written line: pick it up next time
            state["offset"] += len(line)
            if not wants(line):
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict):
                    record(rec, state)
            except BAD_RECORD:
                continue
        state["tail"] = _before(fh, state["offset"])
    return path, st.st_size, st.st_mtime, state


def _claude_record(rec, s):
    kind = rec.get("type")
    if kind == "custom-title":
        s["custom"] = C.redact(C.whole(rec.get("customTitle"))[:LOOK]) or s["custom"]
    elif kind == "ai-title":
        s["ai"] = C.redact(C.whole(rec.get("aiTitle"))[:LOOK]) or s["ai"]
    elif kind == "summary":
        s["ai"] = s["ai"] or C.redact(C.whole(rec.get("summary"))[:LOOK])
    elif kind == "session-owner":                   # newer versions of Claude Code say whose chat it is
        s["owner"] = _account(rec) or s["owner"]
    if kind == "attachment" and not rec.get("isSidechain") and not rec.get("isMeta"):
        # typed while Claude was still busy; other senders and automatic notices are marked as such
        a = rec.get("attachment") or {}
        who = a.get("origin")
        if a.get("type") == "queued_command" and a.get("commandMode") == "prompt" and (
                not who or isinstance(who, dict) and who.get("kind") == "human"):
            text = human_text(a.get("prompt"))
            if text:
                s["updated"] = max(s["updated"], parse_time(rec.get("timestamp")))
                _said(s, text)
                s["queued"] = (s["queued"] + [_mark(text)])[-8:]
        return
    if kind not in ("user", "assistant") or rec.get("isSidechain"):
        return
    ts = parse_time(rec.get("timestamp"))
    s["created"] = s["created"] or ts
    cwd = C.whole(rec.get("cwd"))
    if cwd and cwd not in s["cwds"] and len(s["cwds"]) < 60:
        s["cwds"].append(cwd)
    s["entry"] = s["entry"] or C.whole(rec.get("entrypoint"))
    if isinstance(rec.get("forkedFrom"), dict):
        s["parent"] = C.whole(rec["forkedFrom"].get("sessionId")) or s["parent"]
    if rec.get("isApiErrorMessage"):                # a note from Claude Code itself, not a reply
        if rec.get("apiError") == "stored_login_refused":
            s["refused"] = True                     # the chat belongs to another account
        return
    msg = rec.get("message") or {}
    if kind == "user":
        if rec.get("isMeta") or rec.get("isCompactSummary"):
            return
        text = human_text(msg.get("content"))
        if not text:
            return                                  # opening a chat only to leave it is not using it
        s["updated"] = max(s["updated"], ts)
        if _mark(text) in s["queued"]:               # the same words, now stored the usual way as well
            s["queued"].remove(_mark(text))
            return
        _said(s, text)
        return
    s["updated"] = max(s["updated"], ts)
    content = msg.get("content")
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and C.whole(b.get("text")).strip():
            _answered(s, b["text"])
            s["replied"] = max(s["replied"], ts)
        elif b.get("type") == "tool_use" and b.get("name") in ("Edit", "Write", "NotebookEdit"):
            f = C.plain((b.get("input") or {}).get("file_path"))
            if f:
                f = C.redact("/".join(C.slashed(f).split("/")[-2:]))
                if f not in s["files"]:
                    s["files"] = (s["files"] + [f])[-150:]


# The words Brain itself puts into a chat it starts (launch.fresh and launch.build_on). They say where
# the chat comes from, but are not something the person said.
_CONTINUES = re.compile(r'\s{0,9}This continues an earlier session called "(?P<title>.{0,300}?)"\. First read this summary of it: '
                        r'[^\n]{0,2000}?[\\/]handoff[\\/](?P<tool>claude|agy|codex)-(?P<id>[0-9A-Za-z_-]{1,128})\.(?P<mark>[0-9a-f]{16})\.md\b')
_THEN = "\n\nThen: "
_BUILDS = 'I worked on something similar before, in the project '


def own_words(text):
    """(what the person said, a claim to continue another chat: "tool:id mark", or "")."""
    m = _CONTINUES.match(text[:LOOK])
    if m:
        at = text.find(_THEN, m.end())
        return (text[at + len(_THEN):].strip() if at >= 0 else "") or m["title"] + " (continued)", \
            f"{m['tool']}:{m['id']} {m['mark']}"
    at = text.find(_BUILDS)
    return (text[:at].strip() if at > 0 else "") or text, ""


def own_title(title):
    """A tool may use the first message as the title: show a sensible one instead."""
    m = re.match(r'\s*This continues an earlier session called "?(.*?)(?:"|$)', title, re.S)
    if m:
        return (m[1].strip() or "earlier chat") + " (continued)"
    at = title.find(_BUILDS)
    return (title[:at].strip() if at > 0 else "") or title


def _mark(text):
    """Enough to recognise the same words again, without keeping them."""
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def _said(s, text):
    text, origin = own_words(text[:LOOK])
    if origin and not s["n"]:
        s["continues"] = origin
    text = C.redact(C.clean(text[:LOOK]))[:MAX_PROMPT]
    s["n"] += 1
    s["first"] = s["first"] or text
    if len(s["early"]) < KEEP_FIRST:
        s["early"].append(text)
    else:
        s["late"] = (s["late"] + [text])[-KEEP_LAST:]
    s["turns"] = (s["turns"] + [[text, ""]])[-TURNS:]


def _answered(s, text):
    """Remember a reply. The last one before the next question is what the work came to."""
    s["refused"] = False
    s["last"] = C.redact(C.clean(text[:LOOK]))[:1500]
    if "queued" in s:
        s["queued"] = []                    # from here on the same words are said anew
    if s["turns"]:
        s["turns"][-1][1] = s["last"][:REPLY]


def encode_cwd(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


@functools.lru_cache(maxsize=None)
def folder_of(encoded):
    """The existing folder a transcript directory name stands for, or "".

    The name only keeps letters and digits, so the disk decides: -home-ann-web-shop may be
    /home/ann/web_shop. Used when a project folder was moved together with its transcripts.
    """
    def look(base, rest, depth):
        if not rest:
            return base
        try:
            names = [e.name for e in os.scandir(base) if e.is_dir()]
        except OSError:
            return ""
        for n in sorted(names, key=len, reverse=True):
            part = "-" + encode_cwd(n)
            if rest == part or rest.startswith(part + "-"):
                got = look(os.path.join(base, n), rest[len(part):], depth + 1) if depth < 12 else ""
                if got:
                    return got
        return ""
    if C.system.WINDOWS:                                    # C:\\Users\\ann is filed under C--Users-ann
        return look(encoded[0] + ":\\", encoded[2:], 0) if re.match(r"[A-Za-z]--", encoded) else ""
    return look("/", encoded, 0) if encoded.startswith("-") else ""


def claude_files():
    """Session transcripts by id. If an id is in two folders, the newest file wins."""
    best = {}
    for p in (C.CLAUDE_DIR / "projects").glob("*/*.jsonl"):
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if not C.good_id(p.stem) or C.whole(str(p)) != str(p):
            continue
        if p.stem not in best or m > best[p.stem][0]:
            best[p.stem] = (m, p)
    return {sid: p for sid, (m, p) in best.items()}


def _account(o):
    """A fingerprint of an account. The account itself is not kept."""
    who, org = C.whole(o.get("accountUuid")), C.whole(o.get("organizationUuid"))
    return hashlib.sha256(f"{who}/{org}".encode()).hexdigest()[:16] if who else ""


def claude_account():
    """The fingerprint of the Claude account signed in now, or ""."""
    try:
        return _account(json.loads(C.CLAUDE_JSON.read_text(encoding="utf-8")).get("oauthAccount") or {})
    except (*BAD_RECORD, OSError):
        return ""


def claude_session(path, mtime, s):
    path = Path(path)
    # `claude --resume` looks in the folder the transcript is filed under.
    home = [c for c in s["cwds"] if encode_cwd(c) == path.parent.name]
    cwd = (home or s["cwds"] or [""])[0]
    if not home and cwd and not os.path.isdir(cwd):
        cwd = folder_of(path.parent.name) or cwd
    title = own_title(s["custom"] or s["ai"])
    if len(title.strip()) < 4:
        title = s["first"] or title
    hidden = ""
    if not s["n"]:
        hidden = "empty"
    elif s["entry"].startswith("sdk"):
        hidden = "automated"
    elif is_temp(cwd):
        hidden = "temporary folder"
    return {"key": "claude:" + path.stem, "tool": "claude", "id": path.stem, "kind": "live",
            "title": C.one_line(C.redact(title), 160) or "(untitled)", "cwd": cwd,
            "created": s["created"] or mtime, "updated": s["updated"] or mtime, "prompts": s["n"],
            "hidden": hidden, "first": s["first"], "body": "\n".join(s["early"] + s["late"]),
            "last": s["last"], "files": "\n".join(s["files"]), "ref": str(path),
            "ask": (s["late"] or s["early"] or [""])[-1], "turns": s["turns"],
            "account": "other" if s["refused"] else "", "parent": s["parent"],
            "replied": s["replied"], "continues": s["continues"], "owner": s["owner"]}


# ---------------------------------------------------------------- OpenAI Codex

_ROLLOUT = re.compile(r"^rollout-.{19}-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:_.+)?\.jsonl(\.zst)?$")
# Codex files its own instructions as if the person had typed them.
_CODEX_NOISE = re.compile(r"^\s*(?:<([a-z]+_[a-z_]+|skill|instructions)>.*</\1>\s*$|# AGENTS\.md instructions)", re.S)


def new_codex_state():
    return {"v": PARSER_VERSION, "offset": 0, "head": "", "tail": "", "id": "", "cwd": "", "source": "", "sub": False,
            "created": 0, "updated": 0, "n": 0, "first": "", "early": [], "late": [], "last": "", "turns": [], "continues": "", "parent": ""}


def codex_files():
    out = {}
    for folder in ("sessions", "archived_sessions"):
        for p in (C.CODEX_DIR / folder).rglob("rollout-*"):
            m = _ROLLOUT.match(p.name)
            if m and C.whole(str(p)) == str(p):
                out[str(p)] = m[1]
    # while Codex packs an old chat, it is there twice
    return {p: sid for p, sid in out.items() if not (p.endswith(".zst") and p[:-4] in out)}


def scan_codex(job):
    path, state = job
    if not path.endswith(".zst"):
        return _scan(job, new_codex_state, _codex_wants, _codex_record)
    st, state = os.stat(path), new_codex_state()
    for line in _unpacked(path):
        if _codex_wants(line):
            try:
                _codex_record(json.loads(line), state)
            except BAD_RECORD:
                continue
    return path, st.st_size, st.st_mtime, state


NO_ZSTD = "compressed Codex chat: needs Python 3.14, or the zstd program"


def _unpacked(path):
    """Lines of a .zst file, through Python 3.14 or the zstd program, whichever is there."""
    try:
        from compression import zstd
    except ImportError:
        tool = C.system.find("zstd")
        if not tool:
            raise OSError(0, NO_ZSTD) from None
        with subprocess.Popen([tool, "-dcq", "--", path], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
            yield from p.stdout
        if p.returncode:
            raise OSError(0, "unreadable Codex chat") from None
        return
    try:
        with zstd.open(path, "rb") as fh:
            yield from fh
    except (zstd.ZstdError, EOFError) as e:
        raise OSError(0, f"unreadable Codex chat ({e})") from e


def _codex_wants(line):
    return b'"session_meta"' in line or b'"role":"user"' in line or b'"role":"assistant"' in line


def _codex_record(rec, s):
    if rec.get("type") == "message" and "payload" not in rec:       # the first versions wrote bare messages
        rec = {"type": "response_item", "payload": rec, "timestamp": rec.get("timestamp")}
    p = rec.get("payload") or {}
    ts = parse_time(rec.get("timestamp"))
    if ts:
        s["created"] = s["created"] or ts
        s["updated"] = max(s["updated"], ts)
    if rec.get("type") == "session_meta":
        if not s["id"]:                             # a fork repeats its parent's header later on
            s["id"], s["cwd"] = C.whole(p.get("id")), C.whole(p.get("cwd"))
            s["parent"] = C.whole(p.get("forked_from_id"))
            src = p.get("source")
            s["source"] = src if isinstance(src, str) else "subagent"
            s["sub"] = bool(p.get("parent_thread_id")) or not isinstance(src, str)
    elif rec.get("type") == "response_item" and p.get("type") == "message":
        parts = [C.whole(b.get("text")) for b in p.get("content") or [] if isinstance(b, dict)]
        if not s["cwd"]:
            m = re.search(r"<cwd>([^<\n]+)</cwd>", parts[0][:LOOK]) if parts else None
            s["cwd"] = m[1].strip() if m else ""
        text = "\n".join(t for t in parts if t and not _CODEX_NOISE.match(t)).strip()
        if text and p.get("role") == "user":
            _said(s, text)
        elif text and p.get("role") == "assistant":
            _answered(s, text)


def codex_names():
    out = {}
    try:
        with open(C.CODEX_DIR / "session_index.jsonl", encoding="utf-8", errors="replace") as fh:
            for line in fh:                         # append-only: the last name wins
                try:
                    d = json.loads(line)
                    out[d["id"]] = C.whole(d.get("thread_name"))
                except BAD_RECORD:
                    continue
    except OSError:
        pass
    return out


def codex_sessions(files, states):
    """One session per id; a reverted chat has several files, and their messages are joined."""
    groups, names, out = defaultdict(list), codex_names(), []
    for path, sid in files.items():
        if path in states:
            groups[sid].append((states[path][1]["created"], path, *states[path]))
    for sid, parts in groups.items():
        parts.sort(key=lambda x: x[:2])
        ss = [x[3] for x in parts]
        path, mtime = parts[-1][1:3]
        cwd = next((s["cwd"] for s in ss if s["cwd"]), "")
        first = next((s["first"] for s in ss if s["first"]), "")
        n = sum(s["n"] for s in ss)
        hidden = ("empty" if not n else "sub-agent" if any(s["sub"] for s in ss)
                  else "automated" if ss[0]["source"] == "exec" else "temporary folder" if is_temp(cwd) else "")
        out.append({"key": "codex:" + sid, "tool": "codex", "id": sid, "kind": "live",
                    "title": C.one_line(C.redact(own_title(names.get(sid) or first)), 160) or "(untitled)", "cwd": cwd,
                    "continues": next((s["continues"] for s in ss if s["continues"]), ""),
                    "parent": next((s["parent"] for s in ss if s["parent"] and s["parent"] != sid), ""),
                    "created": min(s["created"] or mtime for s in ss),
                    "updated": max(s["updated"] or mtime for s in ss), "prompts": n, "hidden": hidden,
                    "first": first, "body": "\n".join(t for s in ss for t in s["early"] + s["late"]),
                    "last": next((s["last"] for s in reversed(ss) if s["last"]), ""), "files": "", "ref": path,
                    "ask": next(((s["late"] or s["early"])[-1] for s in reversed(ss) if s["early"]), ""),
                    "turns": [t for s in ss for t in s["turns"]][-TURNS:]})
    return out


# ------------------------------------------------------- notes of old sessions

def _note_turns(text):
    """Questions and answers from a note's transcript section."""
    out = []
    for block in text.split("> [!question] User\n")[1:]:
        m = re.match(r"((?:>.*\n?)+)", block)
        if m:
            reply = "\n".join(x for x in block[m.end():].splitlines() if x.strip() and not x.startswith(("- 🔧", "> [!")))
            out.append([C.redact(C.clean(re.sub(r"(?m)^> ?", "", m[1]).strip()))[:MAX_PROMPT],
                        C.redact(C.clean(reply))[-REPLY:]])
    return out[-TURNS:]


def saved_notes(skip_ids):
    """Claude sessions whose transcript is gone but which still have a Markdown note.

    Off unless "notes_dir" is set. A note starts with a header giving at least session_id.
    """
    best, folder = {}, C.notes_dir()
    for p in folder.rglob("*.md") if folder and folder.is_dir() else ():
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                text = fh.read(400_000)
        except OSError:
            continue
        meta = dict(re.findall(r'^(\w+): "?(.*?)"?$', text.split("\n---", 1)[0], re.M))
        sid = meta.get("session_id")
        if not C.good_id(sid) or sid in skip_ids:
            continue
        updated = parse_time(meta.get("ended")) or parse_time(meta.get("started"))
        if sid in best and best[sid]["updated"] >= updated:
            continue
        prompts = [C.redact(re.sub(r"(?m)^> ?", "", m).strip()[:LOOK])[:MAX_PROMPT] for m in
                   re.findall(r"> \[!question\] User\n((?:>.*\n?)+)", text)]
        prompts = prompts[:KEEP_FIRST] + prompts[KEEP_FIRST:][-KEEP_LAST:]
        out = re.search(r"## Outcome \(last reply\)\n(.*?)\n## ", text, re.S)
        n = int(meta["prompts"]) if meta.get("prompts", "").isdigit() else len(prompts)
        cwd = meta.get("cwd", "")
        only_commands = bool(prompts) and all(re.fullmatch(r"`[^`]*`", x) for x in prompts)
        best[sid] = {"key": "claude:" + sid, "tool": "claude", "id": sid, "kind": "note",
                     "title": C.one_line(C.redact(meta.get("title", "")), 160) or "(untitled)",
                     "cwd": cwd, "created": parse_time(meta.get("started")), "updated": updated,
                     "prompts": n, "hidden": "" if n and not is_temp(cwd) and not only_commands else "empty",
                     "first": C.redact(C.clean(prompts[0])) if prompts else "",
                     "body": C.redact(C.clean("\n".join(prompts))),
                     "last": C.redact(C.clean(out.group(1)))[:1500] if out else "",
                     "files": "", "ref": C.whole(str(p)), "ask": C.redact(C.clean(prompts[-1])) if prompts else "",
                     "turns": _note_turns(text)}
    return list(best.values())


# ----------------------------------------------------------- Antigravity (agy)

class SourceError(Exception):
    pass


def open_readonly(path):
    """Open another program's database without ever creating or changing a file beside it."""
    path, wal = Path(path), Path(f"{path}-wal")

    def state():
        return [(p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in (path, wal)]
    for _ in range(5):
        before = state()
        if not (before[1] and before[1][1]):            # nothing pending: read it where it is
            con = sqlite3.connect(path.as_uri() + "?immutable=1", uri=True, timeout=3)
            break
        # Reading a pending log in place touches the files beside it, so read a private copy.
        C.ensure_dirs()
        with tempfile.TemporaryDirectory(dir=C.DATA, prefix="tmp-copy-") as tmp:
            for p in (path, wal):
                shutil.copyfile(p, Path(tmp) / p.name)
            if state() != before:                       # it changed while being copied
                time.sleep(0.05)
                continue
            src, con = sqlite3.connect(Path(tmp) / path.name), sqlite3.connect(":memory:")
            try:
                src.backup(con)
            finally:
                src.close()
        break
    else:
        raise OSError(0, "it is being changed all the time")
    con.row_factory = sqlite3.Row
    con.text_factory = lambda b: b.decode("utf-8", "replace")     # one odd letter must not cost every chat
    return con


def _ending(text):
    """The last reply in agy's joined text, where replies sit on their own lines."""
    lines = [x for x in C.redact(text.strip()[-20_000:])[-1500:].splitlines() if x.strip()]
    return " ".join(lines[-4:])


def agy_stamp():
    """Changes whenever anything agy_sessions() reads has changed."""
    base, out = C.GEMINI_DIR / "antigravity-cli", [PARSER_VERSION]
    for n in ("conversation_summaries.db", "conversation_summaries.db-wal", "history.jsonl", "conversations"):
        try:
            st = os.stat(base / n)
            out.append((n, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((n, 0, 0))
    return json.dumps(out)


def agy_sessions():
    base = C.GEMINI_DIR / "antigravity-cli"
    db = base / "conversation_summaries.db"
    if not db.exists():
        if (base / "conversations").exists():
            raise SourceError("agy's conversation list is missing")
        return []
    try:
        con = open_readonly(db)
        try:
            rows = con.execute(
                "select conversation_id id, title, preview, step_count steps, last_modified_time t,"
                " workspace_uris ws, nesting_depth depth, parent_conversation_id parent,"
                " app_data_dir app from conversation_summaries").fetchall()
            users, agents = defaultdict(list), {}
            for r in con.execute("select conversation_id id, user_body u, agent_body a from"
                                 " conversations_fts order by conversation_id, chunk_index"):
                if C.whole(r["u"]):
                    users[r["id"]].append(C.whole(r["u"]))
                if C.whole(r["a"]).strip():
                    agents[r["id"]] = C.whole(r["a"])
        finally:
            con.close()
    except (sqlite3.Error, OSError) as e:
        raise SourceError(f"agy's database could not be read ({e})") from e

    typed = defaultdict(list)           # prompts typed by hand, from agy's own history
    try:
        with open(base / "history.jsonl", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                    if d.get("conversationId") and d.get("display"):
                        typed[d["conversationId"]].append(C.whole(d["display"]))
                except BAD_RECORD:
                    continue
    except FileNotFoundError:
        pass
    except OSError as e:
        raise SourceError(f"agy's history could not be read ({e.strerror})") from e

    def prefix(sid):
        text, origin = own_words("".join(users.get(sid, [])[:1]))
        return "" if origin else re.sub(r"\s+", " ", text)[:60]

    same = Counter(prefix(r["id"]) for r in rows)
    out = []
    for r in rows:
        sid = C.whole(r["id"])
        if not C.good_id(sid):
            continue
        cwd = ""
        try:
            uris = json.loads(r["ws"] or "[]")
            cwd = C.whole(unquote(urlparse(uris[0]).path)) if uris else ""
            if C.system.WINDOWS and re.match(r"/[A-Za-z]:", cwd):          # /c:/Users/ann
                cwd = cwd[1].upper() + cwd[2:].replace("/", "\\")
        except BAD_RECORD:
            pass
        text = "\n".join(users.get(sid, []))
        text, origin = own_words(text)
        hand = [own_words(x)[0] for x in typed.get(sid, [])]
        origin = origin or next((o for o in (own_words(x)[1] for x in typed.get(sid, [])[:1]) if o), "")
        if len("\n".join(hand)) > len(text):
            text = "\n".join(hand)
        first = hand[0] if hand else text[:MAX_PROMPT]
        title = C.whole(r["title"]) or C.whole(r["preview"]) or first
        hidden = ""
        if not (title or text):
            hidden = "empty"
        elif r["depth"] or r["parent"]:
            hidden = "sub-agent"
        elif is_temp(cwd):
            hidden = "temporary folder"
        elif prefix(sid) and same[prefix(sid)] >= 4 and len(hand) < 2:
            hidden = "automated"
        is_cli = (base / "conversations" / f"{sid}.db").exists()
        if is_cli and not hidden and not hand and not C.whole(r["title"]):
            hidden = "automated"        # a one-shot `agy -p` run: never typed, never titled
        t = parse_time(r["t"])
        out.append({"key": "agy:" + sid, "tool": "agy", "id": sid, "kind": "live" if is_cli else "app",
                    "title": C.one_line(C.redact(own_title(title)), 160) or "(untitled)", "cwd": cwd, "continues": origin,
                    "created": t, "updated": t, "prompts": len(hand) or (1 if text else 0),
                    "hidden": hidden, "first": C.redact(C.clean(first))[:MAX_PROMPT],
                    "body": C.redact(C.clean(text))[:60000],
                    "last": C.redact(C.clean(_ending(agents.get(sid, "")))), "files": "",
                    "ask": C.redact(C.clean(hand[-1] if hand else ""))[:MAX_PROMPT],
                    "turns": [["(its replies, joined; the questions are listed above)",
                               C.redact(C.clean(re.sub(r"\n\s*\n+", "\n", agents.get(sid, "")[-60_000:])).strip())[-12_000:]]],
                    "ref": str(base / "brain" / sid / ".system_generated/logs/transcript.jsonl")})
    # A folder that is almost all automated runs is an automation folder.
    per = defaultdict(list)
    for s in out:
        per[s["cwd"]].append(s)
    for cwd, group in per.items():
        auto = sum(s["hidden"] == "automated" for s in group)
        if len(group) >= 10 and auto / len(group) >= 0.8:
            for s in group:
                if not s["hidden"] and len(typed.get(s["id"], [])) < 2:
                    s["hidden"] = "automated"
    return out


# ------------------------------------------------------- is it already running?

def _claude_running():
    out = {}
    for f in (C.CLAUDE_DIR / "sessions").glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            pid = int(d["pid"])
            if not os.path.exists("/proc/self/stat"):             # macOS, Windows: is it still Claude?
                name = C.system.process_name(pid, f.stat().st_mtime)
                if "claude" not in name and "node" not in name:
                    continue
            else:
                start = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
                if str(d.get("procStart", start)) != start:
                    continue                                      # the pid was reused
            state = d.get("status") if d.get("status") in ("busy", "idle", "waiting") else "open"
            out["claude:" + d["sessionId"]] = {"pid": pid, "state": state, "why": C.plain(d.get("waitingFor")),
                                               "since": float(d.get("statusUpdatedAt") or 0) / 1000}
        except (*BAD_RECORD, OSError, subprocess.SubprocessError):
            continue
    return out


def _lock_holders():
    """inode -> pid for every file lock, from the kernel's own list (Linux only).

    While locks come and go the kernel may leave an entry out of one reading, so it is read a few times.
    """
    held = {}
    for _ in range(3):
        try:
            lines = Path("/proc/locks").read_text().splitlines()
        except OSError:
            break
        for line in lines:
            f = line.split()
            try:
                if "->" not in f:
                    held[int(f[5].split(":")[2])] = int(f[4])
            except (ValueError, IndexError):
                continue                            # one odd line does not hide the others
    return held


def live():
    """Sessions open right now: key -> {"pid", "state", "why", "since"}.

    State is "waiting" (needs an answer), "busy", "idle" (finished, your turn) or "open"
    (the tool does not say more; true for agy and Codex). Locks are looked up, never touched.
    """
    out, held = _claude_running(), _lock_holders()
    for tool, folder in (("agy", C.GEMINI_DIR / "antigravity-cli/presence"),
                         ("codex", C.CODEX_DIR / "thread-writer-locks")):
        for f in folder.glob("[0-9a-f]*.lock") if held else ():
            try:
                pid = held.get(f.stat().st_ino)
            except OSError:
                continue
            if pid:
                out[f"{tool}:{f.stem}"] = {"pid": pid, "state": "open", "why": "", "since": 0}
    return out


def running():
    return {k: v["pid"] for k, v in live().items()}
