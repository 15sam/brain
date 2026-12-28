"""Install and uninstall: the `brain` command, the window settings and the shortcut."""
import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import common as C

CODE = Path(__file__).resolve().parents[1]
WINDOWS = C.system.WINDOWS
LINK = C._p("BRAIN_LINK", C.HOME / ".local/bin/brain")
if not (CODE / "bin/brain").exists():            # pipx made its own `brain` command: use that one
    LINK = Path(C.system.find("brain") or os.path.abspath(sys.argv[0]))
elif WINDOWS:                                    # no command of its own: a .cmd file would run parts of a message
    LINK = CODE / "bin/brain"
APPS = C._p("BRAIN_APPS", Path(os.environ.get("APPDATA") or C.HOME) / "Microsoft/Windows/Start Menu/Programs" if WINDOWS
            else C.HOME / ".local/share/applications")
DESKTOP = APPS / ("Brain.lnk" if WINDOWS else "brain.desktop")
KITTY_CONF = C.CONFIG / "kitty.conf"
SOURCE = CODE / "bin/brain"                      # missing when installed with pipx or pip
SHORTCUT = "<Control><Alt>b"
SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"


KITTY = """# Written by `brain install`. Only the Brain window uses this file.
font_size 11.5
background #0d0c18
foreground #e2e2ee
cursor #82e1ff
cursor_shape beam
cursor_blink_interval 0.5
background_opacity 0.96
window_padding_width 6 10
remember_window_size no
initial_window_width 112c
initial_window_height 42c
scrollback_lines 10000
enable_audio_bell no
confirm_os_window_close 0
update_check_interval 0
shell_integration disabled
wayland_titlebar_color #0d0c18
strip_trailing_spaces smart
# Your own additions go in this file, which Brain never overwrites:
include kitty-extra.conf
"""
KITTY_EXTRA = "# Extra kitty settings for the Brain window, for example:\n# font_family Fira Code\n"
# How each terminal opens a window running one command. First one found wins.
TERMINALS = (
    ("kitty", ["--class", "brain", "--name", "brain", "--title", "Brain", "--config", str(KITTY_CONF)]),
    ("ghostty", ["--title=Brain", "-e"]),
    ("wezterm", ["start", "--class", "brain", "--"]),
    ("alacritty", ["--class", "brain", "--title", "Brain", "-e"]),
    ("foot", ["--app-id=brain", "--title=Brain"]),
    ("konsole", ["-e"]),
    ("gnome-terminal", ["--title=Brain", "--geometry=112x42", "--"]),
    ("ptyxis", ["--new-window", "--"]),
    ("xterm", ["-geometry", "112x42", "-e"]),
)


def terminal():
    return next((name for name, _ in TERMINALS if shutil.which(name)), "")


def window_command():
    name = terminal()
    return shlex.join([shutil.which(name), *dict(TERMINALS)[name], str(LINK), "--window"]) if name else ""


def desktop_exec():
    """The same command, quoted the way .desktop files want it."""
    def quote(a):
        a = a.replace("%", "%%")
        if not re.search(r"[^\w@%+=:,./-]", a):
            return a
        quoted = '"' + re.sub(r'(["`$\\])', r"\\\1", a) + '"'
        return quoted.replace("\\", "\\\\")          # and once more: every value in such a file is unescaped first
    return " ".join(map(quote, shlex.split(window_command())))


def has_gnome():
    if not shutil.which("gsettings"):
        return False
    try:
        custom_paths()
        return True
    except (RuntimeError, OSError, ValueError, SyntaxError, subprocess.SubprocessError):
        return False


def gs(*args):
    r = subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=10)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "gsettings failed")
    return r.stdout.strip()


def _value(text):
    return ast.literal_eval(re.sub(r"^@\w+\s+", "", text))


def accel(text):
    """'<Primary><Alt>B' -> ({'ctrl','alt'}, 'b')"""
    names = {"control": "ctrl", "ctrl": "ctrl", "primary": "ctrl", "ctl": "ctrl", "alt": "alt", "mod1": "alt"}
    mods = frozenset(names.get(m.lower(), m.lower()) for m in re.findall(r"<([^>]+)>", text))
    return mods, re.sub(r"<[^>]+>", "", text).lower()


def custom_paths():
    return _value(gs("get", SCHEMA, "custom-keybindings"))


def custom(path, key):
    return _value(gs("get", f"{SCHEMA}.custom-keybinding:{path}", key))


def ours():
    def mine(command):
        try:
            return shlex.split(command)[-2:] == [str(LINK), "--window"]
        except ValueError:
            return False
    return [p for p in custom_paths() if mine(custom(p, "command"))]


def conflict():
    """Name of anything else already using the shortcut, or ''."""
    mine, want = ours(), accel(SHORTCUT)
    for p in custom_paths():
        if p not in mine and accel(custom(p, "binding")) == want:
            return custom(p, "name")
    for line in gs("list-recursively").splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and "<" in parts[2] and not parts[2].startswith("{"):
            if any(accel(v) == want for v in re.findall(r"'([^']+)'", parts[2])):
                return f"{parts[0]} {parts[1]}"
    return ""


def add_shortcut():
    taken = conflict()
    if taken:
        raise RuntimeError(f"Ctrl+Alt+B is already used by: {taken}. Nothing was changed.")
    paths, mine = custom_paths(), ours()
    path = mine[0] if mine else None
    n = 0
    while path is None:
        p = f"{BASE}custom{n}/"
        if p not in paths and not custom(p, "command"):
            path = p
        n += 1
    where = f"{SCHEMA}.custom-keybinding:{path}"
    gs("set", where, "name", "Brain")
    gs("set", where, "command", window_command())
    gs("set", where, "binding", SHORTCUT)
    if path not in paths:
        gs("set", SCHEMA, "custom-keybindings", str(paths + [path]))
    return path


def remove_shortcut():
    mine = ours()
    if not mine:
        return False
    gs("set", SCHEMA, "custom-keybindings", str([p for p in custom_paths() if p not in mine]))
    for p in mine:
        for k in ("name", "command", "binding"):
            gs("reset", f"{SCHEMA}.custom-keybinding:{p}", k)
    return True


# ---------------------------------------------------------------------- Windows

def windows_shortcut(key=True):
    """A Start menu entry. Windows itself opens it on Ctrl+Alt+B."""
    if key:
        for base in {APPS, *(Path(os.environ[v]) / "Microsoft/Windows/Start Menu/Programs" for v in ("APPDATA", "ProgramData") if v in os.environ),
                     *(Path(os.environ[v]) / "Desktop" for v in ("USERPROFILE", "OneDrive", "PUBLIC") if v in os.environ)}:
            for f in base.rglob("*.lnk") if base.is_dir() else ():
                if f.name != DESKTOP.name and C.system.link_key(f) == C.system.CTRL_ALT_B:
                    raise RuntimeError(f"Ctrl+Alt+B is already used by: {f.stem}. Nothing was changed.")
    APPS.mkdir(parents=True, exist_ok=True)
    run, inside = [*C.system.SELF, "--window"], C.system.find("wt")
    alias = Path(os.environ.get("LOCALAPPDATA") or C.HOME) / "Microsoft/WindowsApps/wt.exe"     # from the Store: a special file
    inside = inside or (str(alias) if os.path.lexists(alias) else None)
    if inside and not any(";" in a for a in run):                # Windows Terminal reads ; as "next command"
        run = [inside, "-w", "new", "new-tab", "--title", "Brain", *run]
    C.system.make_link(DESKTOP, run, str(C.HOME), "Find and resume any AI session", C.system.CTRL_ALT_B if key else 0)


def command():
    """How to start Brain by hand."""
    return f"py {LINK}" if WINDOWS and SOURCE.exists() else str(LINK)


LINKED = SOURCE.exists() and not WINDOWS         # run from its folder: `brain` is a link to it


def ours_link():
    """Is the command there one of ours: this Brain, or one whose folder was moved or deleted?"""
    if not LINK.is_symlink():
        return False
    target = LINK.parent / os.readlink(LINK)
    return target.parts[-2:] == ("bin", "brain") and (not target.exists() or (target.parents[1] / "brainlib/cli.py").exists())


def install(shortcut=True):
    from . import index
    if LINKED and (LINK.exists() or LINK.is_symlink()) and not ours_link():
        print(f"{LINK} already exists and is not Brain's. Nothing was changed.")
        return 1
    C.ensure_dirs()
    if LINKED and not (LINK.is_symlink() and LINK.resolve() == SOURCE):
        LINK.parent.mkdir(parents=True, exist_ok=True)
        LINK.unlink(missing_ok=True)
        LINK.symlink_to(SOURCE)
    print(f"command   {command()}")
    if not WINDOWS and terminal() == "kitty":
        KITTY_CONF.write_text(KITTY)
        extra = C.CONFIG / "kitty-extra.conf"
        if not extra.exists():
            extra.write_text(KITTY_EXTRA)
        print(f"window    {KITTY_CONF}")
    if sys.platform.startswith("linux") and terminal():
        APPS.mkdir(parents=True, exist_ok=True)
        DESKTOP.write_text("[Desktop Entry]\nType=Application\nName=Brain\nComment=Find and resume any AI session\n"
                           f"Exec={desktop_exec()}\nIcon=utilities-terminal\nTerminal=false\n"
                           "StartupWMClass=brain\nCategories=Development;\n")
        print(f"app entry {DESKTOP}")
    got = index.refresh()
    print(f"index     {got['sessions']} sessions in {got['seconds']:.1f}s")
    for p in got["problems"]:
        print(f"  note: {p}")
    if WINDOWS and SOURCE.exists():
        print(f"note      for a `brain` command, run: pipx install {CODE}")
    elif str(LINK.parent) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"note      {LINK.parent} is not in your PATH, so add it to use `brain`")
    if WINDOWS:
        try:
            windows_shortcut(shortcut)
            print("shortcut  Ctrl+Alt+B, and Brain in the Start menu")
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(f"shortcut  not set: {e}")
            return 1
    elif shortcut and not (has_gnome() and terminal()):
        print("shortcut  not set: automatic setup needs GNOME. Bind a key to `brain` yourself.")
    elif shortcut:
        try:
            add_shortcut()
            print("shortcut  Ctrl+Alt+B")
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(f"shortcut  not set: {e}")
            return 1
    return 0


def uninstall(yes=False):
    print("This removes the Ctrl+Alt+B shortcut, the brain command, and Brain's index, settings,")
    print("nicknames and learned picks. Your Claude, agy and Codex sessions are not touched.")
    try:
        sure = yes or C.system.answer("Remove? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        sure = False
    if not sure:
        print("Nothing removed.")
        return 1
    try:
        if not WINDOWS and has_gnome():
            remove_shortcut()
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"Could not remove the shortcut: {e}")
        return 1
    extra = C.CONFIG / "kitty-extra.conf"
    if extra.exists() and extra.read_text(errors="replace") != KITTY_EXTRA:
        print(f"Kept {extra}, because you changed it.")
    else:
        extra.unlink(missing_ok=True)
    for f in C.DATA.glob("*.damaged*"):
        f.unlink()
    for d in C.DATA.glob("tmp-copy-*"):
        shutil.rmtree(d, ignore_errors=True)
    for folder, names in ((C.DATA, ("index.db", "index.db-journal", "state.db", "state.db-journal", "index.lock", "mend.lock", "teach.lock",
                                   "meaning.db", "meaning.db-journal")),
                          (C.CONFIG, ("config.json", "config.tmp", "kitty.conf"))):
        for n in names:
            C.system.remove(folder / n)
        for f in (folder / "handoff").glob("*.md"):
            f.unlink()
        if (folder / "handoff").is_dir() and not any((folder / "handoff").iterdir()):
            (folder / "handoff").rmdir()
        try:
            folder.rmdir()
        except OSError:
            pass                                # not empty: something there is not ours
    DESKTOP.unlink(missing_ok=True)
    if LINKED and ours_link():
        LINK.unlink()
    print(f"Removed. The code is still in {CODE}." if SOURCE.exists() else
          "Removed. Last step: pipx uninstall brain4sess")
    return 0
