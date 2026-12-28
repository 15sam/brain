"""Everything that differs between Linux/macOS and Windows: locks, processes, the keyboard, starting a tool."""
import errno
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
# How Brain starts itself in the background, whichever way it was installed.
SELF = [sys.executable, str(Path(__file__).resolve().with_name("__main__.py"))]
# The longest text that fits in one argument: 128 KiB on Linux, the whole command line on Windows.
MAX_MESSAGE = 30_000 if WINDOWS else 100_000


def replace(src, dst):
    """os.replace, but patient: on Windows it fails while another program has the file open."""
    for tries_left in range(20 if WINDOWS else 0, -1, -1):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if not tries_left:
                raise
            time.sleep(0.05)


def remove(path):
    """Delete a file if it is there, as patiently as replace()."""
    for tries_left in range(20 if WINDOWS else 0, -1, -1):
        try:
            return Path(path).unlink(missing_ok=True)
        except PermissionError:
            if not tries_left:
                raise
            time.sleep(0.05)


def answer(prompt=""):
    """input(), but Ctrl+C counts at any moment. Pressed just before input() starts to listen, Python would
    notice it only at the next key."""
    if not WINDOWS and sys.stdin.isatty():
        print(prompt, end="", flush=True)
        prompt = ""
        while not select.select([sys.stdin], [], [], 0.3)[0]:       # ready when a whole line was typed
            pass
    return input(prompt)


def usual_signals():
    """Python ignores these; the tool being started must not inherit that."""
    for name in ("SIGPIPE", "SIGXFSZ"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_DFL)


if not WINDOWS:
    import fcntl
    import select
    import termios
    import tty

    def lock(handle, wait):
        """Lock a file, or raise BlockingIOError. Some network homes cannot; then go on without, which is
        no worse than one Brain at a time."""
        try:
            fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise
        except OSError as e:
            if e.errno not in (errno.ENOLCK, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOSYS):
                raise

    def find(tool):
        import shutil
        return shutil.which(tool)

    def command(exe):
        return [exe]

    def process_name(pid, by):
        """The program behind a pid that was already there at the time `by`, in lower case, or "".
        (A number is used again after its program ended.)"""
        try:
            os.kill(pid, 0)                                       # only asks: does it exist?
            ran, name = subprocess.run(["ps", "-o", "etime=,comm=", "-p", str(pid)], capture_output=True, text=True,
                                       timeout=5).stdout.strip().split(None, 1)
            days, _, clock = ran.rpartition("-")                  # 2-03:04:05, or 04:05
            secs = 0
            for part in clock.split(":"):
                secs = secs * 60 + int(part)
            return name.lower() if time.time() - secs - int(days or 0) * 86400 < by + 3 else ""
        except (OSError, subprocess.SubprocessError, OverflowError, ValueError):
            return ""

    class Keyboard:
        """The keys as they are pressed, one by one and not shown."""

        def __init__(self):
            self.fd = sys.stdin.fileno()
            self.saved = termios.tcgetattr(self.fd)

        def raw(self):
            tty.setraw(self.fd, termios.TCSANOW)      # not the default, which throws away what was typed already

        def restore(self):
            try:
                termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
            except (OSError, termios.error):
                pass

        def read(self, wait):
            """What was typed within `wait` seconds: bytes, None for nothing, b"" when the terminal is gone."""
            ready, _, _ = select.select([self.fd], [], [], wait)
            return os.read(self.fd, 65536) if ready else None

    def become(argv, cwd, env):
        """From a terminal: become the chosen tool, so job control works as usual."""
        os.chdir(cwd)
        usual_signals()
        os.execve(argv[0], argv, env)

    def run_in_window(argv, cwd, env):
        """Run the tool, but stay around. Returns (exit code, seconds it ran)."""
        t0 = time.time()
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        old = {sig: signal.signal(sig, signal.SIG_IGN) for sig in
               (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGTTOU, signal.SIGTTIN)}
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(w)
                os.setpgid(0, 0)
                os.read(r, 1)                              # wait until we own the terminal
                for sig in old:
                    signal.signal(sig, signal.SIG_DFL)
                usual_signals()
                os.chdir(cwd)
                os.execve(argv[0], argv, env)
            except BaseException as e:
                os.write(2, f"{e}\n".encode())
            finally:
                os._exit(127)
        os.close(r)
        try:
            os.setpgid(pid, pid)
        except OSError:
            pass
        try:
            os.tcsetpgrp(fd, pid)
        finally:
            os.write(w, b"x")
            os.close(w)
        while True:
            _, status = os.waitpid(pid, os.WUNTRACED)
            if os.WIFSTOPPED(status):                      # no shell to return to: carry on
                os.tcsetpgrp(fd, pid)
                os.killpg(pid, signal.SIGCONT)
                continue
            break
        os.tcsetpgrp(fd, os.getpgrp())
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        for sig, h in old.items():
            signal.signal(sig, h)
        return os.waitstatus_to_exitcode(status), time.time() - t0

else:
    import ctypes
    import msvcrt
    from ctypes import wintypes as W

    K = ctypes.WinDLL("kernel32", use_last_error=True)
    K.GetStdHandle.restype = K.OpenProcess.restype = W.HANDLE
    K.GetStdHandle.argtypes = [W.DWORD]
    K.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    K.CloseHandle.argtypes = [W.HANDLE]
    K.GetConsoleMode.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    K.SetConsoleMode.argtypes = [W.HANDLE, W.DWORD]
    K.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    K.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    K.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
    K.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    INPUT, OUTPUT = W.DWORD(-10 & 0xFFFFFFFF), W.DWORD(-11 & 0xFFFFFFFF)

    class _Key(ctypes.Structure):
        _fields_ = [("down", W.BOOL), ("repeat", W.WORD), ("vk", W.WORD), ("scan", W.WORD), ("char", W.WORD), ("state", W.DWORD)]

    class _Event(ctypes.Union):
        _fields_ = [("key", _Key), ("room", ctypes.c_byte * 16)]

    class _Record(ctypes.Structure):
        _fields_ = [("kind", W.WORD), ("event", _Event)]

    K.ReadConsoleInputW.argtypes = [W.HANDLE, ctypes.POINTER(_Record), W.DWORD, ctypes.POINTER(W.DWORD)]
    K.GetNumberOfConsoleInputEvents.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]

    def lock(handle, wait):
        """Lock a file, or raise BlockingIOError."""
        while True:
            try:
                handle.seek(0)
                return msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as e:
                if e.errno not in (errno.EACCES, errno.EDEADLK):
                    raise
                if not wait:
                    raise BlockingIOError(errno.EAGAIN, "locked by another Brain") from None
            time.sleep(0.05)

    def find(tool):
        """Like shutil.which, but never from the current folder: a project could hold its own claude.cmd."""
        for folder in os.environ.get("PATH", "").split(os.pathsep):
            folder = folder.strip('"')
            for ext in (".exe", ".cmd", ".bat") if os.path.isabs(folder) else ():
                if os.path.isfile(os.path.join(folder, tool + ext)):
                    return os.path.join(folder, tool + ext)
        return None

    _SHIM = re.compile(r'"%(?:~dp0|dp0%)\\?([^"]+\.(?:exe|js|cjs|mjs))"\s+%\*', re.I)

    def command(exe):
        """The program behind a .cmd file made by npm. Windows would read a message sent through a .cmd file
        as commands (& | > %), so messages go straight to the program."""
        if not exe.lower().endswith((".cmd", ".bat")):
            return [exe]
        try:
            m = _SHIM.search(Path(exe).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            m = None
        real = os.path.normpath(os.path.join(os.path.dirname(exe), m[1])) if m else ""
        if not os.path.isfile(real):
            return [exe]
        if real.lower().endswith(".exe"):
            return [real]
        beside = os.path.join(os.path.dirname(exe), "node.exe")
        node = beside if os.path.isfile(beside) else find("node")
        return [node, real] if node and node.lower().endswith(".exe") else [exe]

    def process_name(pid, by):
        """The program behind a pid that was already there at the time `by`, in lower case, or "".
        (A number is used again after its program ended. And os.kill(pid, 0) would end it here.)"""
        h = K.OpenProcess(0x1000, False, pid) if 0 < pid < 1 << 32 else None
        if not h:
            return ""
        try:
            code, size, name = W.DWORD(), W.DWORD(1024), ctypes.create_unicode_buffer(1024)
            if not K.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:       # 259: still running
                return ""
            born, *rest = (W.FILETIME() for _ in range(4))
            if K.GetProcessTimes(h, ctypes.byref(born), *map(ctypes.byref, rest)):
                since_1601 = (born.dwHighDateTime << 32 | born.dwLowDateTime) / 1e7
                if since_1601 - 11644473600 > by + 3:
                    return ""
            K.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
            return os.path.basename(name.value).lower()
        finally:
            K.CloseHandle(h)

    def _mode(handle, value=None):
        m = W.DWORD()
        if value is None:
            return m.value if K.GetConsoleMode(handle, ctypes.byref(m)) else None
        return K.SetConsoleMode(handle, value)

    def colours():
        """Let this console understand colours and cursor moves, which old ones do not do by themselves."""
        out = K.GetStdHandle(OUTPUT)
        now = _mode(out)
        if now is not None:
            _mode(out, now | 0x1 | 0x4)

    class Keyboard:
        """The keys as they are pressed, one by one and not shown."""

        def __init__(self):
            self.handle = K.GetStdHandle(INPUT)
            self.saved = _mode(self.handle)
            self.half = b""                                  # the first half of a character like an emoji

        def raw(self):
            colours()
            # Keys arrive as the same sequences other systems use; no line editing, echo or quick-edit.
            if not _mode(self.handle, 0x0200 | 0x0080):
                raise OSError(0, "This console is too old for the Brain window. Use Windows Terminal, or `brain find <words>`")

        def restore(self):
            if self.saved is not None:
                _mode(self.handle, self.saved)

        def _keys(self, wait):
            """The characters typed within `wait` seconds, "" for none, None when the console is gone."""
            end = time.monotonic() + wait
            while True:
                left = max(0, end - time.monotonic())
                if K.WaitForSingleObject(self.handle, int(left * 1000) + 1) == 0x102:
                    return ""
                n, got = W.DWORD(), (_Record * 4096)()
                if not K.ReadConsoleInputW(self.handle, got, len(got), ctypes.byref(n)):
                    return None
                units = self.half
                for r in got[:n.value]:
                    k = r.event.key
                    # Typed with Alt and digits, or pasted into an old console: the character comes with Alt going up.
                    if r.kind == 1 and k.char and (k.down or k.vk == 0x12):
                        units += k.char.to_bytes(2, "little") * max(1, k.repeat)
                cut = len(units) - 2 if len(units) > 1 and 0xD8 <= units[-1] < 0xDC else len(units)
                units, self.half = units[:cut], units[cut:]
                if units:                                    # else only a key going up, or the window changing
                    return units.decode("utf-16-le", "replace").replace("\x08", "\x17")      # Ctrl+Backspace: a word

        def read(self, wait):
            """What was typed within `wait` seconds: bytes, None for nothing, b"" when the console is gone."""
            text = self._keys(wait)
            if len(text or "") > 1 and "\r" in text and "\x1b" not in text:
                # Several characters at once, with Enter: an old console that does not mark what is pasted.
                # Without this, the first line would be sent and the rest lost.
                while len(text) < 1_000_000:
                    more = self._keys(0.03)
                    if not more:
                        break
                    text += more
                if text.rstrip("\r").count("\r"):
                    text = "\x1b[200~" + text + "\x1b[201~"
            return None if text == "" else (text or "").encode()

    def run_in_window(argv, cwd, env):
        """Run the tool, but stay around. Returns (exit code, seconds it ran)."""
        t0 = time.time()
        sys.stdout.flush()
        keep = _mode(K.GetStdHandle(INPUT))
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is for the tool
        try:
            p = subprocess.Popen(argv, cwd=cwd, env=env)
            while True:
                try:
                    code = p.wait()
                    break
                except KeyboardInterrupt:
                    pass
        except OSError as e:
            print(e, file=sys.stderr)
            code = 127
        finally:
            signal.signal(signal.SIGINT, old)
            if keep is not None:
                _mode(K.GetStdHandle(INPUT), keep)
            colours()
        return code, time.time() - t0

    def become(argv, cwd, env):
        """Windows cannot turn one program into another, so wait for it and pass on how it ended."""
        sys.exit(run_in_window(argv, cwd, env)[0])

    # ---- Start menu entries, through Windows' own interface: it takes every letter, and nothing in it is ever run

    CTRL_ALT_B = 0x0642

    class _Link:
        """A .lnk file."""

        def __init__(self, path=None):
            O = self.O = ctypes.OleDLL("ole32")
            O.CoInitialize(None)
            self.link, self.file = ctypes.c_void_p(), ctypes.c_void_p()
            O.CoCreateInstance(self._id("00021401"), None, 1, self._id("000214F9"), ctypes.byref(self.link))
            self._do(self.link, 0, self._id("0000010B"), ctypes.byref(self.file))
            if path:
                self._do(self.file, 5, ctypes.c_wchar_p(str(path)), W.DWORD(0))

        @staticmethod
        def _id(first):
            import uuid
            return (ctypes.c_char * 16).from_buffer_copy(uuid.UUID(first + "-0000-0000-C000-000000000046").bytes_le)

        @staticmethod
        def _do(thing, place, *args):
            """Call the method at this place in the thing's table; raises OSError if it fails."""
            table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_void_p for a in args]
            ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(table[place])(
                thing, *(a if isinstance(a, ctypes._SimpleCData) else ctypes.cast(a, ctypes.c_void_p) if isinstance(a, ctypes.Array)
                         else ctypes.c_void_p(ctypes.addressof(a._obj)) for a in args))

        def key(self):
            got = W.WORD()
            self._do(self.link, 12, ctypes.byref(got))
            return got.value

        def close(self):
            for thing in (self.file, self.link):
                if thing:
                    table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                    ctypes.WINFUNCTYPE(W.ULONG, ctypes.c_void_p)(table[2])(thing)
            self.O.CoUninitialize()

    def link_key(path):
        """The keys that open this .lnk file, 0 for none."""
        link = None
        try:
            link = _Link(path)
            return link.key()
        except OSError:
            return 0
        finally:
            if link:
                link.close()

    def make_link(path, argv, folder, about, key):
        link = _Link()
        try:
            text = ctypes.c_wchar_p
            link._do(link.link, 20, text(argv[0]))
            link._do(link.link, 11, text(subprocess.list2cmdline(argv[1:])))
            link._do(link.link, 9, text(folder))
            link._do(link.link, 7, text(about))
            link._do(link.link, 13, W.WORD(key))
            link._do(link.file, 6, text(str(path)), W.BOOL(True))
        finally:
            link.close()
