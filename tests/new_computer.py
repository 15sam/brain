"""What a person does on a new computer, on any system: install, look, find, open, send, uninstall.

Uses made-up sessions, a made-up home and a stand-in for Claude that writes down what it was given.
With --installed it tests the `brain` command that pipx made, else Brain in this folder.
On Windows the window is opened in a real console (needs `pip install pywinpty`), elsewhere in a pty.
"""
import codecs
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT, WIN = Path(__file__).resolve().parents[1], sys.platform == "win32"
BASE = Path(tempfile.mkdtemp(prefix="brain-new-"))
HOME = BASE / "Zoë राम & co"                      # spaces, letters and signs that break careless programs
WORK = ROOT / "tests" / ".work-new"               # sessions in the temporary folder are hidden on purpose
OUT = BASE / "given.json"
PIPX = "--installed" in sys.argv
BRAIN = [os.path.abspath(shutil.which("brain"))] if PIPX else [sys.executable, str(ROOT / "bin/brain")]
IDS = {t: f"{n:08x}-0000-4000-8000-000000000000" for n, t in enumerate(
    ("Lighthouse lamp", "Bread oven: fix the timer", "Find duplicates and remove them", "Übergrößen Tabelle"), 1)}


def prepare():
    HOME.mkdir(parents=True)
    now = time.time()
    for n, (title, sid) in enumerate(IDS.items(), 1):
        cwd = WORK / f"project-{n}"
        cwd.mkdir(parents=True, exist_ok=True)
        folder = HOME / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
        folder.mkdir(parents=True)
        at = lambda m: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - n * 86400 + m * 60))
        rows = [{"type": "user", "sessionId": sid, "cwd": str(cwd), "timestamp": at(0), "message": {"role": "user", "content": f"start on {title}"}},
                {"type": "assistant", "sessionId": sid, "cwd": str(cwd), "timestamp": at(1), "message": {
                    "role": "assistant", "content": [{"type": "text", "text": "Done ✓"}]}},
                {"type": "custom-title", "sessionId": sid, "customTitle": title}]
        (folder / f"{sid}.jsonl").write_text("".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    bin = HOME / "npm & tools"
    script = bin / "node_modules/claude/cli.js"
    script.parent.mkdir(parents=True)
    if WIN:                                       # the way npm installs a program
        script.write_text("require('fs').writeFileSync(process.env.GIVEN, JSON.stringify({argv: process.argv.slice(2), cwd: process.cwd()}));"
                          "console.log('CLAUDE STARTED')", encoding="utf-8")
        exe = bin / "claude.cmd"
        exe.write_text('@ECHO off\nSETLOCAL\nSET "_prog=node"\n"%_prog%"  "%~dp0\\node_modules\\claude\\cli.js" %*\n', encoding="utf-8")
    else:
        exe = bin / "claude"
        exe.write_text(f"#!{sys.executable}\nimport json, os, sys\njson.dump({{'argv': sys.argv[1:], 'cwd': os.getcwd()}}, open(os.environ['GIVEN'], 'w'))\n"
                       "print('CLAUDE STARTED')\n", encoding="utf-8")
        exe.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BRAIN_", "CLAUDE", "CODEX", "XDG_"))}
    env.update({"HOME": str(HOME), "USERPROFILE": str(HOME), "APPDATA": str(HOME / "AppData/Roaming"), "LOCALAPPDATA": str(HOME / "AppData/Local"),
                "PATH": str(bin) + os.pathsep + env["PATH"], "GIVEN": str(OUT), "BRAIN_OLLAMA": "http://127.0.0.1:9", "PYTHONIOENCODING": "utf-8",
                "BRAIN_CLAUDE_DIR": str(HOME / ".claude")})
    if not WIN:                                   # the real desktop must not be touched
        (bin / "gsettings").write_text("#!/bin/sh\nexit 1\n")
        (bin / "gsettings").chmod(0o755)
        env["TERM"] = "xterm-256color"
    return env


def brain(*args, code=0):
    r = subprocess.run([*BRAIN, *args], env=ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=90, cwd=str(HOME))
    said = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    assert r.returncode == code, f"brain {args}: exit {r.returncode}\n{said}"
    return said


class Window:
    """The real window, in a real terminal."""

    last = None

    def __init__(self, *args):
        Window.last = self
        argv, self.seen = [*BRAIN, *args], ""
        self.letters = codecs.getincrementaldecoder("utf-8")("replace")       # a letter may come in two pieces
        if WIN:
            from winpty import PtyProcess
            self.p = PtyProcess.spawn(argv, cwd=str(HOME), env=ENV, dimensions=(42, 112))
            import threading
            threading.Thread(target=self._listen, daemon=True).start()
        else:
            import fcntl
            import pty
            import struct
            import termios
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                os.chdir(HOME)
                os.execve(argv[0], argv, ENV)
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 112, 0, 0))

    def _listen(self):
        try:
            while True:
                self.seen += self.p.read(65536)
        except (EOFError, OSError):
            pass

    def pump(self, secs):
        end = time.time() + secs
        if WIN:
            return time.sleep(secs)
        import select
        while time.time() < end:
            if select.select([self.fd], [], [], 0.05)[0]:
                try:
                    self.seen += self.letters.decode(os.read(self.fd, 65536))
                except OSError:
                    return

    def until(self, text, secs=25):
        end = time.time() + secs
        while time.time() < end:
            self.pump(0.1)
            if text in re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", self.seen):
                return
        raise AssertionError(f"never saw {text!r}; the last output was {self.seen[-1500:]!r}")

    def send(self, keys):
        self.seen = ""
        self.p.write(keys) if WIN else os.write(self.fd, keys.encode())

    def ended(self, secs=20):
        end = time.time() + secs
        while time.time() < end:
            self.pump(0.1)
            if (not self.p.isalive()) if WIN else os.waitpid(self.pid, os.WNOHANG)[0]:
                return
        raise AssertionError(f"it did not end; the last output was {self.seen[-1500:]!r}")


def given():
    for _ in range(200):
        try:
            got = json.loads(OUT.read_text(encoding="utf-8"))
            OUT.unlink()
            return got
        except (OSError, ValueError):
            Window.last.pump(0.1)                 # keep reading, or the window has to wait for us
    rows = {}
    for m in re.finditer(r"\x1b\[(\d+);1H(.*?)(?=\x1b\[\d+;1H|$)", Window.last.seen if Window.last else "", re.S):
        rows[int(m[1])] = re.sub(r"[\u2800-\u28ff]", "", re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", m[2])).strip()
    raise AssertionError(f"Claude was never started. The screen: { {k: v for k, v in sorted(rows.items()) if v} }")


def check(title, message, got):
    n = list(IDS).index(title) + 1
    assert got["argv"] == ["--resume", IDS[title]] + ([message] if message else []), got
    assert Path(got["cwd"]).resolve() == (WORK / f"project-{n}").resolve(), got


def t01_version_and_help():
    assert "Brain 0." in brain("--version") and "brain doctor" in brain("help")


def t02_install():
    said = brain("install", code=0)
    assert "4 sessions" in said, said
    if WIN:
        assert "Ctrl+Alt+B" in said and list((HOME / "AppData").rglob("Brain.lnk")), said


def t03_the_command_that_was_installed():
    exe = BRAIN if PIPX or WIN else [str(HOME / ".local/bin/brain")]
    r = subprocess.run([*exe, "find", "lighthouse"], env=ENV, capture_output=True, timeout=60)
    assert b"Lighthouse lamp" in r.stdout, r


def t04_doctor():
    assert "tools found: claude" in brain("doctor")


def t05_find():
    assert "Lighthouse lamp" in brain("find", "lighthose").splitlines()[0]
    assert "Übergrößen" in brain("find", "übergrößen")
    assert "project-2" in brain("find", "bread oven")


def t06_window_opens_the_chat():
    w = Window("--window")
    w.until("B R A I N")
    w.send("lighthouse")
    w.until("without sending")
    w.send("\r")
    check("Lighthouse lamp", "", given())
    w.ended()


def t07_message_with_every_sign():
    message = 'add "quotes" & 100% <tags> | pipes ^ and \\ then ünï 🧠'
    w = Window("--window")
    w.until("B R A I N")
    w.send("lighthouse lamp, " + message)
    w.pump(1.5)
    w.send("\r")
    w.pump(1.5)
    if not OUT.exists():                          # it may ask first whether this is a message
        w.send("1")
    check("Lighthouse lamp", message, given())
    w.ended()


def t08_full_title_sends_nothing():
    w = Window("--window")
    w.until("B R A I N")
    w.send("Find duplicates and remove them\r")
    check("Find duplicates and remove them", "", given())
    w.ended()


def t09_paste_and_leave():
    w = Window("--window")
    w.until("B R A I N")
    w.send("\x1b[200~lighthouse lamp, one\r\ntwo\r\nthree\x1b[201~")
    w.pump(1.5)
    assert not OUT.exists()
    w.send("\r")
    w.pump(1.5)
    if not OUT.exists():
        w.send("1")
    check("Lighthouse lamp", "one\ntwo\nthree", given())
    w.ended()


def t10_keys():
    w = Window("--window")
    w.until("B R A I N")
    w.send("\x1b[B")                              # down: where was I
    w.until("start on")
    w.send("\x1bOS")                              # F4 asks, F4 again does it
    w.until("F4 again")
    w.pump(1)
    w.send("\x1bOS")
    w.until("[ ON ]")
    w.pump(1)
    w.send("\x1bOS")
    w.until("[ OFF ]")
    w.send("qqzzxx\r")
    w.until("Nothing matches")
    w.send("\x03")
    w.ended()
    assert not OUT.exists()


def t11_from_a_terminal():
    w = Window("bread", "oven,", "add", "a", "bell")
    got = given()
    check("Bread oven: fix the timer", "add a bell", got)
    w.ended()


def t12_demo():
    w = Window("demo")
    w.until("B R A I N")
    w.pump(1)
    folder = os.environ.get("BRAIN_SCREENS")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / f"demo-{sys.platform}.txt").write_text(w.seen, encoding="utf-8")
    w.send("\x03")
    w.ended()


def t13_open_chats():
    folder = HOME / ".claude/sessions"
    folder.mkdir(exist_ok=True)
    argv = [sys.executable, "-c", "import time; time.sleep(60)"]
    if WIN:                                       # any program that is called claude
        shutil.copy(r"C:\Windows\System32\PING.EXE", BASE / "claude.exe")
        argv = [str(BASE / "claude.exe"), "-n", "60", "127.0.0.1"]
    elif sys.platform == "darwin":
        (BASE / "claude.c").write_text("#include <unistd.h>\nint main(void) { return sleep(60); }\n")
        subprocess.run(["cc", "-o", str(BASE / "claude"), str(BASE / "claude.c")], check=True)
        argv = [str(BASE / "claude")]
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL)
    f = folder / "1.json"
    try:
        f.write_text(json.dumps({"pid": p.pid, "sessionId": IDS["Lighthouse lamp"], "status": "waiting", "waitingFor": "yes or no"}))
        assert "WAITING FOR YOU" in brain("status"), brain("status")
        assert p.poll() is None, "looking ended the program"
    finally:
        p.kill()
        p.wait()
    assert "Nothing is open" in brain("status")
    f.unlink()


def t14_paste_without_marks():
    """Old Windows consoles do not say what is pasted: the first line must not be sent alone."""
    if not WIN:
        return
    w = Window("--window")
    w.until("B R A I N")
    w.pump(1)
    w.send("lighthouse lamp, add these lines\rdo not delete anything\rthree")
    w.pump(2)
    assert not OUT.exists(), OUT.read_text()
    w.send("\r")
    w.pump(1.5)
    if not OUT.exists():
        w.send("1")
    check("Lighthouse lamp", "add these lines\ndo not delete anything\nthree", given())
    w.ended()


def t15_handing_over():
    """A chat that carries another one on is known as such, and what Brain wrote is not taken for the person's words."""
    code = """
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from brainlib import index, launch, sources
def main():
    old = next(s for s in index.load()[0] if s["title"] == "Lighthouse lamp")
    said = launch.fresh(old, "add a horn", "claude").argv[-1]
    assert sources.own_words(said)[1].startswith("claude:" + old["id"]), said
    new = "0000000f-0000-4000-8000-000000000000"
    row = {"type": "user", "cwd": old["cwd"], "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": {"role": "user", "content": said}}
    f = Path(old["ref"]).with_name(new + ".jsonl")
    f.write_text(json.dumps(row, separators=(",", ":")) + "\\n", encoding="utf-8")
    index.refresh()
    got = next(s for s in index.load()[0] if s["id"] == new)
    assert got["origins"] and got["ask"] == "add a horn", got
    f.unlink()
    index.refresh()
if __name__ == "__main__":
    main()
"""
    f = BASE / "hand.py"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([sys.executable, str(f), str(ROOT)], env=ENV, capture_output=True, timeout=90)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def t16_shortcut_opens_brain():
    if WIN:
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from brainlib import system, setup; print(hex(system.link_key(setup.DESKTOP))); "
                "print(system.link_key(sys.argv[1] + '/README.md'))")
        r = subprocess.run([sys.executable, "-c", code, str(ROOT)], env=ENV, capture_output=True, timeout=60)
        assert r.stdout.split() == [b"0x642", b"0"], r
        shutil.copy(next((HOME / "AppData").rglob("Brain.lnk")), BASE / "copy.lnk")     # WScript cannot read every folder name
        show = "$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $l.Hotkey; $l.Arguments"
        said = subprocess.run(["powershell", "-NoProfile", "-Command", show], capture_output=True, timeout=60,
                              env={**ENV, "LNK": str(BASE / "copy.lnk")}).stdout.decode("utf-8", "replace")
        assert "Ctrl" in said and "Alt" in said and "--window" in said, said


def t17_uninstall():
    brain("uninstall", "--yes")
    left = [str(p.relative_to(HOME)) for p in HOME.rglob("*") if "brain" in p.name.lower() and ".claude" not in p.parts]
    assert not left, left


if __name__ == "__main__":
    ENV, bad = prepare(), 0
    for name, test in [(k, v) for k, v in list(globals().items()) if re.match(r"t\d\d_", k)]:
        try:
            test()
            print("ok   ", name, flush=True)
        except Exception:
            bad += 1
            print("FAIL ", name, "\n" + traceback.format_exc()[-3500:], flush=True)
    print(f"{bad} failed" if bad else "all fine")
    sys.exit(bool(bad))
