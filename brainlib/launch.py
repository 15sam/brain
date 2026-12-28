"""Decide exactly what to run for a session, check it is safe, and hand the terminal over."""
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import common as C
from . import sources as S

NAMES = {"claude": "Claude", "agy": "agy", "codex": "Codex"}
MAX_MESSAGE = C.system.MAX_MESSAGE


class LaunchError(Exception):
    pass


@dataclass
class Plan:
    argv: list
    cwd: str
    label: str
    env: dict = field(default_factory=dict)


@dataclass
class Check:
    """problem: "" (safe), "running", "moved", "note", "app", "account" or "no-tool"."""
    problem: str = ""
    text: str = ""
    options: list = field(default_factory=list)      # (key, action, label)
    go: str = ""                                     # the action the person chose to always take here


def check(s, running=None):
    running = S.running() if running is None else running
    if s["kind"] != "app" and not C.tool_bin(s["tool"]):
        return Check("no-tool", f"The {s['tool']} command was not found.", [])
    if s["kind"] == "app":
        opts = [("n", "fresh", "new agy chat about it")]
        if s["cwd"] and os.path.isdir(s["cwd"]) and C.tool_bin("antigravity"):
            opts.insert(0, ("o", "app", "open its folder in the Antigravity app (it can't be given a message)"))
        return Check("app", "This chat lives in the Antigravity app, so a terminal can't resume it.", opts)
    if s["kind"] == "note":
        return Check("note", "Its transcript has been deleted. Only a note about it is left.",
                     [("n", "fresh", "new Claude chat that reads the note first")])
    if s["cwd"] and not os.path.isdir(s["cwd"]):
        opts = [("n", "fresh", "new chat that reads the old one first")]
        return Check("moved", f"Its folder is gone or was moved: {tilde(s['cwd'])}", opts)
    if s.get("account") == "other":
        twice = " The original is also open in another window." if s["key"] in running else ""
        return Check("account", "This belongs to another Claude account. A copy sends its earlier messages with the account you are "
                     "signed in to now, and goes on there." + twice,
                     [("c", "fork", "continue in a copy, on this account"),
                      ("a", "always", "always do that, and don't ask again"),
                      ("o", "resume", "open the original (after you switch back with /login)")],
                     "fork" if C.settings()["copy_on_switch"] and not twice else "")
    if s["tool"] == "codex" and "/archived_sessions/" in C.slashed(s["ref"]):
        return Check("archived", "Codex has moved this chat to its archive, so it may refuse to go on with it.", [
            ("o", "resume", "try it anyway"), ("n", "fresh", "new chat that reads the old one first")])
    if s["key"] in running:
        # `running` maps to a pid, or to the fuller record from sources.live()
        pid = running[s["key"]]
        pid = pid["pid"] if isinstance(pid, dict) else pid
        opts = [("o", "resume", "open it here anyway")]
        if s["tool"] != "agy":
            opts.insert(0, ("c", "fork", "open a separate copy (safe)"))
        return Check("running", f"Already open elsewhere ({where_is(pid)}). "
                     "Two windows on one session can mix up its history.", opts)
    return Check()


def where_is(pid):
    try:
        fds = os.readlink(f"/proc/{pid}/fd/0")
        if fds.startswith("/dev/pts/"):
            return f"terminal {fds[5:]}, process {pid}"
        if ".vscode" in Path(f"/proc/{pid}/cmdline").read_text():
            return f"VS Code, process {pid}"
    except OSError:
        pass
    return f"process {pid}"


def tilde(path):
    """A folder for showing on screen."""
    path = C.plain(path)
    below = C.below_home(path)
    return C.slashed(path) if below is None else "~" + below


def _message(text):
    text = C.whole(text).replace("\0", "").strip()
    if len(text.encode()) > MAX_MESSAGE or C.system.WINDOWS and len(subprocess.list2cmdline([text])) > MAX_MESSAGE:
        raise LaunchError("That message is too long to pass on. Save it to a file and mention the file.")
    # Never let it look like an option, or like one of the tool's own commands ("update", "review").
    return " " + text if text.startswith("-") or re.fullmatch(r"[\w-]+", text) else text


SKIP_FLAG = {"claude": "--dangerously-skip-permissions", "agy": "--dangerously-skip-permissions"}
# What the Brain window shows at the bottom, so that what is shown is what is launched.
# None (outside the window): use the saved setting.
SHOWN_SKIP = None


def skipping(tool):
    """Will this tool be opened without permission prompts?"""
    on = C.settings()["skip_permissions"] if SHOWN_SKIP is None else SHOWN_SKIP
    return bool(on) and tool in SKIP_FLAG


def own_bypass():
    """Do the person's own Claude settings already skip permission prompts?"""
    try:
        got = json.loads((C.CLAUDE_DIR / "settings.json").read_text(encoding="utf-8"))
        if got["permissions"]["defaultMode"] == "bypassPermissions":
            return True
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return any(re.search(r"bypassPermissions|acceptEdits|dontAsk|skip-permissions", a) for a in _own_args("claude"))


def _own_args(tool):
    """The person's extra arguments, without permission flags: the switch alone decides those."""
    out, args = [], [str(a) for a in C.settings()[f"{tool}_args"]]
    if tool not in SKIP_FLAG:
        return args
    while args:
        a = args.pop(0)
        if a.split("=")[0] == SKIP_FLAG[tool]:
            continue
        if a == "--permission-mode=bypassPermissions":
            continue
        if a == "--permission-mode" and args and args[0] == "bypassPermissions":
            args.pop(0)
            continue
        out.append(a)
    return out


def _safe(argv):
    """Windows reads what goes through a .cmd file as commands, so such signs may not go there."""
    if argv[0].lower().endswith((".cmd", ".bat")) and any(re.search(r'["%&|<>^!\r\n]', a) for a in argv[1:]):
        raise LaunchError(f"{os.path.basename(argv[0])} can't be given this message safely. Open the chat without it and paste it there.")
    return argv


def _argv(tool, args):
    exe = C.tool_bin(tool)
    if not exe:
        raise LaunchError(f"The {tool} command was not found.")
    return _safe([*C.system.command(exe), *([SKIP_FLAG[tool]] if skipping(tool) else []), *_own_args(tool), *args])


def resume(s, message="", fork=False):
    if not C.good_id(s["id"]):
        raise LaunchError("That session has an unusable name, so it is not opened.")
    if fork and s["tool"] == "agy":
        raise LaunchError("agy has no way to continue in a copy.")
    msg = _message(message)
    if s["tool"] == "claude":
        args = ["--resume", s["id"]] + (["--fork-session"] if fork else []) + ([msg] if msg else [])
    elif s["tool"] == "codex":
        args = ["fork" if fork else "resume", s["id"]] + ([msg] if msg else [])
    else:
        args = ["--conversation", s["id"]] + (["-i", msg] if msg else [])
    return Plan(_argv(s["tool"], args), s["cwd"] or str(C.HOME),
                f"{NAMES[s['tool']]} · {s['title']}")


def default_tool():
    """The tool for a new chat when none is named: the chosen one, or whichever is installed."""
    first = C.settings()["default_tool"]
    return next((t for t in (first, *C.TOOLS) if t in NAMES and C.tool_bin(t)), first)


def new(tool, topic="", cwd="", name=""):
    tool = tool or default_tool()
    if tool not in NAMES:
        raise LaunchError(f"Unknown tool: {tool}")
    msg = _message(topic)
    if tool == "claude":
        args = (["--name", C.one_line(name or topic, 60).lstrip("- ") or "chat", msg] if msg else [])
    elif tool == "codex":
        args = [msg] if msg else []
    else:
        args = ["-i", msg] if msg else []
    return Plan(_argv(tool, args), cwd or str(C.HOME), f"New {NAMES[tool]} chat")


def brief(s, mark=""):
    """Write a short, readable summary file of a session for another chat to read. Returns its path.

    It goes in Brain's own folder, and holds what the person asked, the last reply and the files.
    """
    from . import index
    folder = C.DATA / "handoff"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    body = index.body_of(s["key"]).split("\n")
    if sum(map(len, body)) > 12_000:                     # long chat: the start and the recent part
        head, tail = [], []
        for part, lines, room in ((head, body, 4_000), (tail, body[::-1], 8_000)):
            for x in lines:
                room -= len(x)
                if room < 0:
                    break
                part.append(x)
        body = head + ["", "[... messages left out ...]", ""] + tail[::-1]
    recent, room = [], 24_000                            # newest answers first, until it is full
    for asked, answer in reversed(index.turns_of(s["key"])):
        if not answer.strip():
            continue
        room -= len(asked[:400]) + len(answer)
        if room < 0:
            break
        recent = [f"**Asked:** {C.one_line(asked, 400)}", "", f"**Answer:** {answer.strip()}", ""] + recent
    lines = [f"# {s['title']}", "", f"An earlier {NAMES[s['tool']]} session in the project {s['project']}.",
             f"Folder: {s['cwd'] or 'unknown'}", "", "## What the person asked, in order", "", *body, "",
             "## How the recent requests were answered", "", *(recent or [s["last"] or "(not recorded)", ""])]
    if s["files"]:
        lines += ["## Files changed most recently", "", *s["files"].split("\n"), ""]
    if s["ref"] and os.path.exists(s["ref"]):
        lines += ["## Full record", "", f"{s['ref']}", "Read only. It can be very long, so search it instead of reading it all.", ""]
    safe = re.sub(r"[^\w.-]", "_", s["id"])[:80].lstrip(".") or "chat"
    path = folder / f"{s['tool']}-{safe}{'.' * bool(mark)}{mark}.md"
    try:
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
            fh.write(C.whole("\n".join(lines)))
    except OSError as e:
        raise LaunchError(f"The summary of that chat could not be written: {e.strerror}") from e
    return path


def build_on(s, topic, tool="", cwd=""):
    """A new chat about `topic` that first learns from an earlier session."""
    text = (f"{topic}\n\nI worked on something similar before, in the project {s['project']} (\"{s['title']}\"). "
            f"Before you start, read {brief(s)} and reuse what fits. That summary is enough to begin; only open the "
            "old project if you need its code. Tell me briefly what you took from it.")
    return new(tool, text, cwd, name=topic)


def fresh(s, message="", tool=""):
    """A new chat that starts by reading what is left of the old one."""
    from . import index
    cwd = s["cwd"] if s["cwd"] and os.path.isdir(s["cwd"]) else str(C.HOME)
    text = f"This continues an earlier session called \"{s['title']}\". First read this summary of it: {brief(s, index.note_handoff(s['key']))}\n"
    text += "It is enough to carry on from; only search the full record if something you need is missing."
    text += ("\n\nThen: " + message) if message else "\n\nThen summarise where it stopped, and wait for me."
    return new(tool or s["tool"], text, cwd, name=C.one_line(s["title"], 46) + " (continued)")


def act(s, action, message=""):
    if action.startswith("to:"):
        return fresh(s, message, action[3:])
    if action == "app":
        return Plan(_safe([C.tool_bin("antigravity"), s["cwd"]]), s["cwd"], "Antigravity app")
    if action == "fresh":
        return fresh(s, message)
    return resume(s, message, fork=action == "fork")


def _env(plan):
    env = {**os.environ, **plan.env}
    local = str(C.HOME / ".local/bin")
    if local not in env.get("PATH", "").split(os.pathsep):     # shortcuts may start with a bare PATH
        env["PATH"] = local + os.pathsep + env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env["PWD"] = plan.cwd
    # When Brain is started from inside a Claude session, do not look like a nested one.
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"):
        env.pop(k, None)
    return env


def go_app(plan):
    subprocess.Popen(plan.argv, cwd=plan.cwd, env=_env(plan), start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def replace_process(plan):
    """From a terminal: hand it over to the chosen tool."""
    sys.stdout.flush()
    C.system.become(plan.argv, plan.cwd, _env(plan))


def run_in_window(plan):
    """In the Brain window: run the tool, but stay around to show an error if it fails to start.

    Returns (exit code, seconds it ran).
    """
    return C.system.run_in_window(plan.argv, plan.cwd, _env(plan))
