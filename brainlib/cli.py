"""The `brain` command."""
import os
import signal
import sqlite3
import sys
import traceback

from . import __version__
from . import common as C
from . import index, launch, search

HELP = """brain                      open Brain (also Ctrl+Alt+B)
brain <anything>           find that session, open it and pass on your message
                           brain continue the web shop login, add password reset
brain find <words>         only search; add --all to include automated runs
brain recent               latest sessions from every tool
brain new [claude|agy|codex] [in <project>] <topic>   start a new chat
brain name <id> <nickname> a nickname always wins (ids are shown by find)
brain status               what is open, and what is waiting for you
brain names                list nicknames;  brain unname <nickname>  removes one
brain timelapse            watch your brain grow; --private hides project names
brain demo                 try Brain with a made-up year of work
brain meaning on|off       search by meaning with a small local model (needs Ollama)
brain permissions ask|skip should Claude and agy ask before they act? (F4 in the window)
brain accounts ask|copy    a chat of another Claude account: ask first, or just go on in a copy (normal)
brain animation on|off
brain doctor               check that everything works
brain install | uninstall"""


def row(i, s, running=()):
    from .ui import ago, fit, msgs
    tag = {"live": s["tool"], "app": "agy app", "note": "note"}[s["kind"]]
    dot = "*" if s["key"] in running else " "
    return (f"{i:>2}  {fit(tag, 7)} {fit(s['id'], 9)[:8]} {dot} {fit(s['title'], 50)} "
            f"{fit(s['project'], 18)} {fit(msgs(s), 9)} {ago(s['updated'])}")


def engine(show_all=False):
    got = index.refresh()
    for p in got["problems"]:
        print(f"note: {p}", file=sys.stderr)
    sessions, _ = index.load()
    state = index.load_state()
    for n in C.NOTICES:
        print(f"note: {n}", file=sys.stderr)
    return search.Engine(sessions, *state, show_all=show_all)


def show(sessions):
    from . import sources
    running = sources.running()
    for i, s in enumerate(sessions, 1):
        print(row(i, s, running))
    if any(s["key"] in running for s in sessions):
        print("    * open right now")


def chosen(said, most):
    return said in [str(i) for i in range(1, most + 1)]


def ask(prompt):
    """The answer: "" for a plain Enter, None when the person got out (Ctrl+C, Ctrl+D, Esc)."""
    try:
        said = C.system.answer(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return None if "\x1b" in said else said


def unasked(plan):
    return "  [no permission prompts]" if any(f in plan.argv for f in launch.SKIP_FLAG.values()) else ""


def what_to_say(q, s, nick=""):
    """The message for this session, asking when it is not certain. None: start a new chat. False: stop."""
    message, sure = search.say(q, s, nick)
    if not message or sure:
        return message
    print(f"{C.plain(s['title'])}  ({C.plain(s['project'])})\nSay “{C.one_line(message, 100)}” to it?")
    print(f"  1  yes\n  2  no, just open it\n  3  start a new chat with “{C.one_line(q.text, 60)}” instead")
    return {"1": message, "2": "", "3": None}.get(ask("Choice (Enter cancels): "), False)


def open_session(s, q, text, sessions, nick="", picked=True):
    message = what_to_say(q, s, nick)
    if message is False:
        return 1
    if message is None:
        return start_new("", text, sessions)
    c = launch.check(s)
    action = "resume"
    if c.go:
        action = c.go
        print("This chat belongs to another Claude account, so it goes on in a copy, on the account you use now.")
    elif c.problem:
        print(f"{C.plain(s['title'])}\n{C.plain(c.text)}")
        if not c.options:
            return 1
        for k, _, label in c.options:
            print(f"  {k}  {label}")
        said = ask("Choice (Enter cancels): ")
        action = next((a for k, a, _ in c.options if k == said), "")
        if not action:
            return 1
        if action == "always":
            try:
                C.save_setting("copy_on_switch", True)
            except (OSError, ValueError) as e:
                print(f"Could not save that, so nothing was opened: {C.plain(e)}")
                return 1
            print("From now on it goes on in a copy without asking. To be asked again: brain accounts ask")
            action = "fork"
    plan = launch.act(s, action, message)
    if picked and action == "resume":                                      # only what the person chose teaches Brain something
        index.learn(search.learnable(q), s["key"])
    if action == "app":
        launch.go_app(plan)
        return 0
    print(f"→ {C.plain(plan.label)}  ({launch.tilde(plan.cwd)})" + unasked(plan) + (
        f"\n  “{C.one_line(message, 100)}”" if message else "" if action == "fresh" else "\n  without saying anything"))
    launch.replace_process(plan)


def near(text):
    """Sessions close in meaning, or None when that is off or unavailable."""
    if not C.settings()["meaning"]:
        return None
    from . import meaning
    try:
        return meaning.Memory().near(text, timeout=6)
    except (OSError, sqlite3.Error) as e:
        print(f"(search by meaning: {C.plain(e)})", file=sys.stderr)
        return None


def start_new(tool, topic, sessions):
    cwd, topic = search.new_folder(topic, sessions)
    cwd = cwd or C.here()
    eng = search.Engine(sessions)
    old = eng.before(topic, near(topic), index.project_of(cwd), 3) if topic else []
    plan = None
    if old:
        print("You've worked on something like this before:")
        show(old)
        numbers = "1" if len(old) == 1 else f"1-{len(old)}"
        said = ask(f"{numbers} to learn from it first, Enter to just start, Ctrl+C to stop: ")
        if chosen(said, len(old)):
            plan = launch.build_on(old[int(said) - 1], topic, tool, cwd)
        elif said != "":                            # anything but a plain Enter: do not start anything
            print("Nothing was started.")
            return 1
    plan = plan or launch.new(tool, topic, cwd)
    print(f"→ {plan.label}  ({launch.tilde(plan.cwd)})" + unasked(plan))
    launch.replace_process(plan)


def talk(text, fresh=None):
    eng = engine()
    sessions = list(eng.by_key.values())
    tty = C.at_keyboard()
    fresh = fresh or eng.new_chat(text)
    if fresh:
        if not tty:
            print("Starting a chat needs a terminal.", file=sys.stderr)
            return 1
        return start_new(*fresh, sessions)
    r = eng.search(text)
    r = eng.blend(r, near(r.q.where) if r.verdict != "clear" else None)
    if not tty:                                   # in a script or pipe: never open anything
        show([h.s for h in r.hits])
        return 0 if r.hits else 1
    if r.verdict == "clear":
        return open_session(r.hits[0].s, r.q, text, sessions, r.hits[0].nick, picked=False)
    top = [h.s for h in r.hits[:3]]
    if r.verdict == "none":
        print("Nothing matches. Recent sessions:")
        top = eng.recent(3)
    elif r.verdict == "weak":
        print("No good match. The nearest are:")
    if not top:
        print("No sessions found on this computer yet. Use Claude Code, agy or Codex first, or: brain new <topic>")
        return 1
    show(top)
    said = ask(f"{'1' if len(top) == 1 else f'1-{len(top)}'} to open, 0 for a new chat, Enter to cancel: ")
    if said in ("0", "n"):
        return start_new(*(search.parse_new(text) or ("", text)), sessions)
    if chosen(said, len(top)):
        s = top[int(said) - 1]
        return open_session(s, r.q, text, sessions, next((n for n, k in eng.nicks.items() if k == s["key"]), ""))
    return 1


def by_id(eng, prefix):
    if prefix in eng.nicks:
        return eng.by_key[eng.nicks[prefix]]
    got = [s for s in eng.by_key.values() if s["id"].startswith(prefix.lower())] if len(prefix) >= 4 else []
    return got[0] if len(got) == 1 else None


def doctor():
    from . import setup, sources
    ok = True

    def line(good, text):
        nonlocal ok
        ok &= bool(good)
        print(("ok    " if good else "FAIL  ") + text)

    have = [t for t in C.TOOLS if C.tool_bin(t)]
    line(have, "tools found: " + (", ".join(have) or "none of " + ", ".join(C.TOOLS)))
    got = index.refresh()
    line(not got["problems"], f"index: {got['sessions']} sessions, refreshed in {got['seconds']:.1f}s")
    for p in got["problems"]:
        print("      " + p)
    print(f"      open right now: {len(sources.running())}")
    for n in C.NOTICES:
        line(False, n)
    line(setup.LINK.exists(), f"brain command: {setup.command()}")
    if C.system.WINDOWS:
        line(setup.DESKTOP.exists(), "shortcut Ctrl+Alt+B" + ("" if setup.DESKTOP.exists() else " is not set; run: brain install"))
        return 0 if ok else 1
    if not setup.has_gnome():
        print("      no GNOME here: bind a key to `brain` in your terminal or desktop yourself")
        return 0 if ok else 1
    try:
        line(setup.window_command(), f"window opens in: {setup.terminal() or 'no known terminal found'}")
        line(setup.ours(), "shortcut Ctrl+Alt+B" + ("" if setup.ours() else " is not set; run: brain install"))
        clash = setup.conflict()
        line(not clash, f"no other shortcut uses it{': ' + clash if clash else ''}")
    except Exception as e:
        line(False, f"shortcut check failed: {e}")
    return 0 if ok else 1


USAGE = {
    "permissions": "brain permissions ask|skip", "accounts": "brain accounts ask|copy", "animation": "brain animation on|off", "meaning": "brain meaning on|off",
    "timelapse": "brain timelapse [--private]", "uninstall": "brain uninstall [--yes]", "index": "brain index",
    "recent": "brain recent", "status": "brain status", "names": "brain names", "doctor": "brain doctor",
    "install": "brain install", "help": "brain help", "version": "brain version",
    "name": "brain name <id> <nickname>", "unname": "brain unname <nickname>", "find": "brain find [--all] <words>",
}


def usage(cmd, rest):
    """A mistyped command must not turn into a search that opens something."""
    if cmd in USAGE and (len(rest) <= 1 or rest[0].startswith("-")):
        return "Use: " + USAGE[cmd]
    if cmd.startswith("-"):
        return f"Unknown option {cmd}. See: brain help"
    return ""


def main(argv=None):
    argv = [C.whole(a) for a in (sys.argv[1:] if argv is None else argv)]
    window = argv[:1] == ["--window"]
    if C.system.WINDOWS:                            # its old default cannot write most names
        for out in (sys.stdout, sys.stderr):
            if hasattr(out, "reconfigure"):
                out.reconfigure(encoding="utf-8", errors="replace")
    if C.at_keyboard() and signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)     # started by something that ignores Ctrl+C
    try:
        code = run(argv)
        sys.stdout.flush()
        return code
    except (launch.LaunchError, ValueError) as e:
        said = str(e)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:                         # `brain recent | head -1`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except sqlite3.Error as e:
        said = f"its own files could not be used: {e}. They are in {launch.tilde(str(C.DATA))}"
    except Exception as e:                          # a mistake in Brain: say so briefly, with what helps to fix it
        if not isinstance(e, OSError):
            where = traceback.extract_tb(e.__traceback__)[-1]
            said = (f"something unexpected went wrong, and nothing was changed or sent. Please report this: "
                    f"{type(e).__name__}: {C.one_line(str(e), 200)} ({os.path.basename(where.filename)}:{where.lineno})")
        else:
            said = f"{e.strerror or e}" + (f": {e.filename}" if e.filename else "")
    print(f"brain: {C.plain(said)}", file=sys.stderr)
    if window:                                      # the window would close before this could be read
        try:
            C.system.answer("Press Enter to close.")
        except (EOFError, KeyboardInterrupt):
            pass
    return 1


def run(argv):
    cmd, rest = (argv[0] if argv else ""), argv[1:]
    if not argv or cmd == "--window":
        if not C.at_keyboard():
            print(HELP)
            if C.system.WINDOWS and os.environ.get("MSYSTEM"):
                print("\nThe window does not work in this Git Bash. Use Windows Terminal or PowerShell.")
            return 1
        if os.environ.get("TERM", "" if C.system.WINDOWS else "dumb") == "dumb":
            print("This terminal is too simple for the window. `brain find <words>` works here.")
            return 1
        from . import ui
        return ui.main(" ".join(rest), window=cmd == "--window")
    if argv == ["demo"] or (cmd == "timelapse" and rest in ([], ["--private"])):
        if not C.at_keyboard():
            print("This needs a terminal.", file=sys.stderr)
            return 1
        if cmd == "demo":
            from . import demo
            return demo.main()
        from . import ui
        return ui.main(lapse=True, private=bool(rest))
    if argv in (["--version"], ["version"]):
        print(f"Brain {__version__}")
        return 0
    if cmd in ("-h", "--help") or argv == ["help"]:
        print(HELP)
        return 0
    if cmd == "index" and rest in ([], ["--quiet"], ["--fast"], ["--meaning"]):
        got = index.refresh(wait=rest != ["--quiet"]) if rest != ["--meaning"] else None
        if C.settings()["meaning"] and rest != ["--fast"]:
            try:
                index.learn_meaning()
            except (OSError, sqlite3.Error) as e:
                print(f"search by meaning: {C.plain(e)}", file=sys.stderr)
        if got and not rest:
            print(f"{got['sessions']} sessions, {got['seconds']:.1f}s", *got["problems"], sep="\n")
        return 0
    if cmd == "find" and rest:
        words = [a for a in rest if a != "--all"]
        eng = engine("--all" in rest)
        r = eng.search(" ".join(words), limit=12)
        r = eng.blend(r, near(r.q.where) if r.verdict != "clear" else None, 12)
        show([h.s for h in r.hits])
        if not r.hits:
            print("Nothing matches.")
        return 0 if r.hits else 1
    if argv == ["recent"]:
        latest = engine().recent(15)
        show(latest)
        if not latest:
            print("No sessions found on this computer yet.")
        return 0
    if argv == ["status"]:
        from . import sources
        from .ui import lasted
        sessions = {s["key"]: s for s in engine(True).docs}
        order = {"waiting": 0, "busy": 1, "idle": 2, "open": 3}
        said = {"waiting": "WAITING FOR YOU", "busy": "working", "idle": "finished", "open": "open"}
        got = sorted(sources.live().items(), key=lambda kv: (order[kv[1]["state"]], -kv[1]["since"]))
        for k, v in got:
            if k not in sessions:
                print(f"{said[v['state']]:16}{'':>8}  {k.split(':')[0]:7} {'?':21}(just started, not in the index yet)")
            else:
                s, since = sessions[k], f"{lasted(v['since'])}" if v["since"] else ""
                print(f"{said[v['state']]:16}{since:>8}  {s['tool']:7} {s['project'][:20]:21}{s['title'][:44]}")
        if not got:
            print("Nothing is open.")
        return 0
    if argv == ["names"]:
        eng = engine()
        for n, k in sorted(eng.nicks.items()):
            print(f"{n:24} {eng.by_key[k]['title']}")
        for n in sorted(eng.lost):
            print(f"{n:24} (its chat no longer exists; brain unname {n})")
        if not eng.nicks and not eng.lost:
            print("No nicknames yet. In Brain, press Ctrl+N on a session.")
        return 0
    if cmd == "name" and len(rest) >= 2:
        eng = engine()
        s = by_id(eng, rest[0])
        if s:
            name = index.set_nick(" ".join(rest[1:]), s["key"])
            old = eng.by_key.get(eng.nicks.get(name))
            print(f"“{name}” now opens: {s['title']}" + (f" (before: {old['title']})" if old and old["key"] != s["key"] else ""))
            return 0
        print(f"No single session has the id “{rest[0]}”. `brain find <words>` shows ids.")
        return 1
    if cmd == "unname" and rest:
        done = index.drop_nick(" ".join(rest))
        print("Removed." if done else "No such nickname.")
        return 0 if done else 1
    if cmd == "meaning" and rest in (["on"], ["off"]):
        if rest == ["on"]:
            from . import meaning
            lacks = meaning.ready()
            if lacks:
                print(f"Not turned on: {lacks}")
                return 1
            index.refresh()
            print("Learning your sessions. The first time takes a little while...")
            print(f"Learned {index.learn_meaning()} new pieces.")
        C.save_setting("meaning", rest == ["on"])
        print(f"Search by meaning is {rest[0]}.")
        return 0
    if cmd == "permissions" and rest in ([], ["ask"], ["skip"]):
        if rest:
            C.save_setting("skip_permissions", rest == ["skip"])
        skip = C.settings()["skip_permissions"]
        print("Claude and agy are opened " + ("WITHOUT permission prompts." if skip else "with normal permission prompts."))
        return 0
    if cmd == "accounts" and rest in ([], ["ask"], ["copy"]):
        if rest:
            C.save_setting("copy_on_switch", rest == ["copy"])
        print("A chat of another Claude account " + ("goes on in a copy, without asking." if C.settings()["copy_on_switch"]
                                                     else "asks before it goes on in a copy."))
        return 0
    if cmd == "animation" and rest in (["on"], ["off"]):
        C.save_setting("animation", rest == ["on"])
        print(f"Animation {rest[0]}.")
        return 0
    if argv == ["doctor"]:
        return doctor()
    if argv == ["install"]:
        from . import setup
        return setup.install()
    if cmd == "uninstall" and rest in ([], ["--yes"]):
        from . import setup
        return setup.uninstall(bool(rest))
    if cmd == "new":                            # an explicit command: never a search
        return talk("", search.parse_new(" ".join(argv)) or ("", " ".join(rest)))
    wrong = usage(cmd, rest)
    if wrong:
        print(wrong, file=sys.stderr)
        return 2
    return talk(" ".join(argv))
