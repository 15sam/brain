"""The Brain window: animation on top, input box and live matches below."""
import atexit
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import threading
import unicodedata

from . import common as C
from . import index, launch, search
from . import sources as S
from .anim import Brain

RESET = "\x1b[0m"
LILAC, CYAN, GOLD, TEXT, DIM, FAINT, RED, GREEN = (
    "\x1b[38;2;%d;%d;%dm" % c for c in
    ((190, 150, 250), (130, 225, 255), (255, 205, 95), (226, 226, 238), (150, 148, 176),
     (96, 94, 124), (255, 130, 130), (130, 225, 160)))
ENTER = "\x1b[?1049h\x1b[?2004h\x1b[?1004h\x1b[5 q\x1b[2J"
LEAVE = "\x1b[?2026l\x1b[?1004l\x1b[?2004l\x1b[0 q\x1b[0m\x1b[?25h\x1b[?1049l"


# ----------------------------------------------------------------- text width

def cw(ch):
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def width(s):
    return sum(map(cw, s))


def fit(s, n):
    """Cut or pad plain text to exactly n cells. Nothing in it can drive the terminal."""
    if n <= 0:
        return ""
    s = C.plain(s)
    if width(s) > n:
        out, used = "", 0
        for ch in s:
            if used + cw(ch) > n - 1:
                break
            out, used = out + ch, used + cw(ch)
        s = out + "…"
    return s + " " * (n - width(s))


def ago(t, now=None):
    d = (now or time.time()) - t
    if not t:
        return ""
    for size, name in ((60, "now"), (3600, "min"), (86400, "h"), (86400 * 14, "d"), (86400 * 60, "wk")):
        if d < size:
            unit = {"min": 60, "h": 3600, "d": 86400, "wk": 604800}.get(name)
            return "now" if unit is None else f"{int(d // unit)}{' ' if name == 'min' else ''}{name}"
    return time.strftime("%b %Y", time.localtime(t))


def msgs(s):
    """How many messages you sent in it (not known for old Antigravity app chats)."""
    return f"{s['prompts']:>4} {'msg' if s['prompts'] == 1 else 'msgs'}" if s["prompts"] else ""


def lasted(t, now=None):
    d = max(0, (now or time.time()) - t)
    return f"{int(d // 60)} min" if d < 3600 else f"{int(d // 3600)} h" if d < 86400 else f"{int(d // 86400)} days"


def wrap(text, n, lines):
    """Break plain text into at most `lines` lines of n cells; the last one may be cut."""
    out, text, n = [], C.plain(text).strip(), max(1, n)
    while text and len(out) < lines - 1 and width(text) > n:
        used = end = 0
        while end < len(text) and used + cw(text[end]) <= n:
            used += cw(text[end])
            end += 1
        space = text.rfind(" ", 1, end + 1)
        end = max(1, space if space > 0 else end)
        out.append(text[:end].rstrip())
        text = text[end:].lstrip()
    return out + [fit(text, n)] if text else out


def short_path(path, n):
    """A folder in at most n cells, keeping its end, which is the part that tells folders apart."""
    path = launch.tilde(path)
    while width(path) > n and "/" in path[2:]:
        path = "…/" + path.lstrip("…").lstrip("/").split("/", 1)[-1]
    return path if width(path) <= n else fit(path, n)


CARD = 6                                       # lines of the "where was I" card


# ------------------------------------------------------------------- keyboard

KEYS = {"b": "wleft", "f": "wright", "\x7f": "wback",      # Option+arrows and Option+delete on a Mac
        "[A": "up", "[B": "down", "[C": "right", "[D": "left", "[H": "home", "[F": "end",
        "OA": "up", "OB": "down", "OC": "right", "OD": "left", "OH": "home", "OF": "end",
        "[1~": "home", "[7~": "home", "[4~": "end", "[8~": "end", "[3~": "del", "[Z": "tab",
        "[1;5C": "wright", "[1;5D": "wleft", "[1;3C": "wright", "[1;3D": "wleft",
        "OQ": "f2", "[12~": "f2", "OR": "f3", "[13~": "f3", "OS": "f4", "[14~": "f4", "[I": "focus", "[O": "blur"}
CTRL = {"\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "back", "\x08": "back", "\x03": "quit",
        "\x04": "quit", "\x01": "home", "\x05": "end", "\x15": "clear", "\x17": "wback", "\x0e": "nick", "\x14": "tool"}
SEQ = re.compile(r"\x1b(\[[0-9;?<>=]*[ -/]*[@-~]|O[ -~]|[^\[O\x1b])", re.S)


class Keys:
    """Turns raw input into ("key", name) and ("text", characters)."""

    def __init__(self):
        self.raw, self.buf, self.paste, self.last, self.pressed = b"", "", None, 0.0, 0.0

    def feed(self, data):
        self.last = time.monotonic()
        self.raw += data
        try:
            text, self.raw = self.raw.decode(), b""
        except UnicodeDecodeError as e:
            cut = e.start if e.reason == "unexpected end of data" else len(self.raw)
            text, self.raw = self.raw[:cut].decode(errors="ignore"), self.raw[cut:]
        self.buf += text
        return self._late() if self.paste == "late" else list(self._parse())

    def idle(self):
        """No more bytes followed: a lone escape byte was the Esc key."""
        if self.paste is not None and time.monotonic() - self.last > 1.5:
            self.paste = "late"                     # it stalled: show what came, but it may still go on
            return self._late(True) if self.buf else []
        if self.buf and self.paste is None:
            lone, self.buf = self.buf == "\x1b", ""
            return [("key", "esc")] if lone else []
        return []

    def _late(self, quiet=False):
        """A paste that stalled. Nothing in it may act as a key, or half a message could be sent."""
        end = self.buf.find("\x1b[201~")
        if end < 0 and self.buf != "\x03":
            for n in range(min(5, len(self.buf)), 0, -1):    # the end marker itself may arrive in pieces
                if "\x1b[201~".startswith(self.buf[-n:]):
                    whole, tail = self.buf[:-n], self.buf[-n:]
                    if not whole:
                        if quiet:
                            break                   # nothing followed: it was not the marker
                        return []
                    self.buf = whole
                    out = self._late(quiet)
                    self.buf += tail
                    return out
        if end < 0 and self.buf in ("\x03", "\x1b"):       # the person wants out
            key, self.buf, self.paste = self.buf, "", None
            return [("key", "quit" if key == "\x03" else "esc")]
        again = self.buf == "\r" and self.pressed and time.monotonic() - self.pressed > 0.3
        if end < 0 and again:
            self.buf, self.paste, self.pressed = "", None, 0.0
            return [("key", "enter")]                       # Enter a second time: the paste is over
        self.pressed = time.monotonic() if self.buf == "\r" else 0.0
        body, self.buf = (self.buf, "") if end < 0 else (self.buf[:end], self.buf[end + 6:])
        if end >= 0:
            self.paste = None
        body = body.replace("\r\n", "\n").replace("\r", "\n")
        return ([("text", body)] if body else []) + (list(self._parse()) if end >= 0 else [])

    def _parse(self):
        while self.buf:
            if self.paste is not None:
                end = self.buf.find("\x1b[201~")
                if end < 0:
                    return
                body, self.buf, self.paste = self.buf[:end], self.buf[end + 6:], None
                yield "text", body.replace("\r\n", "\n").replace("\r", "\n")
                continue
            ch = self.buf[0]
            if ch == "\x1b":
                m = SEQ.match(self.buf)
                if not m:
                    if self.buf[:2] == "\x1b\x1b":
                        self.buf = self.buf[1:]
                        yield "key", "esc"
                        continue
                    return
                self.buf = self.buf[m.end():]
                if m[1] == "[200~":
                    self.paste = True
                elif m[1] in KEYS:
                    yield "key", KEYS[m[1]]
                continue
            self.buf = self.buf[1:]
            if ch in CTRL:
                yield "key", CTRL[ch]
            elif ch >= " ":
                yield "text", ch


# ------------------------------------------------------------- search by meaning

class Thinker(threading.Thread):
    """Asks the local model in the background, so typing never waits for it."""

    def __init__(self):
        super().__init__(daemon=True)
        self.want, self.got, self.trouble = "", ("", None), ""
        self.wake = threading.Event()
        self.reload = False                         # the model was taught something new

    def ask(self, text):
        if text != self.want:
            self.want = text
            self.wake.set()

    def run(self):
        from . import meaning
        try:
            memory = meaning.Memory()
        except Exception as e:                      # never let this feature break the window
            self.trouble = f"Search by meaning is off: {e}"
            return
        while True:
            self.wake.wait()
            self.wake.clear()
            while self.wake.wait(0.18):             # let the person finish the word
                self.wake.clear()
            text = self.want
            try:
                if self.reload:
                    self.reload, memory = False, meaning.Memory()
                self.got = text, (memory.near(text) if len(text) > 3 else [])
                self.trouble = ""
            except Exception as e:
                self.got, self.trouble = (text, None), f"Search by meaning is off: {e}"


# ------------------------------------------------------------------ the window

HELD = 0.7               # seconds: F4 sooner than this after it did something is the same press
LAPSE = 15.0                                   # seconds the time-lapse takes


def terminal_size():
    w, h = os.get_terminal_size(sys.stdout.fileno())
    return w or 80, h or 24                        # some connections do not say


class App:
    demo = False
    exists = staticmethod(os.path.isdir)

    def __init__(self, text="", window=False, lapse=False, private=False):
        self.lapse = -1.0 if lapse else None       # seconds into the time-lapse, None when off
        self.private = private                     # time-lapse without project names
        self.window = window
        self.text, self.cur = text, len(text)
        self.taking = ""               # a nickname of another chat, while it is asked whether to take it
        self.mode = "type"             # type, choose, warn, nick, explore
        self.only = ""                 # list only this project (after exploring)
        self.held = None               # the list as it was when a row was chosen
        self._sel = -1
        self.digit = None              # a number just pressed: (number, when)
        self.decided = None            # what the person decided to say, once asked...
        self.decided_key = ""          # ...and to which session
        self.picked = False            # did the person pick this session, or did it open by itself?
        self.lesson = None             # what to remember when the opening goes through
        self.say = 0                   # which message choice Tab picked
        self.note, self.note_col = "", DIM
        self.pending = self.checked = None
        self.saved_text = ("", 0)
        self.focused, self.dirty = True, True
        self.anim_on = C.settings()["animation"]
        self.skip = self.saved_skip()  # open tools without permission prompts?
        self.cramped = False
        self.copy_on = self.saved_copy()     # go on in a copy after switching accounts, without asking?
        self.sure_until = self.f4_at = self.f4_did = 0     # while "F4 again?" is asked; when F4 came last, and last did something
        self.bypass = not self.demo and launch.own_bypass()
        self.brain = None
        self.size = (0, 0)
        self.shown = {}
        self.plan, self.hurry = None, False
        self.scroll = 0
        self.live, self.live_at = {}, 0
        self.via = self.via_key = ""   # what Ctrl+T chose instead of resuming, and for which session
        self.old = []                  # earlier work like the new chat being typed
        self.news_in = False           # the index was updated; load it at the next quiet moment
        self.thinker = Thinker() if C.settings()["meaning"] and not self.demo else None
        if self.thinker:
            self.thinker.start()
        self.load()
        self.refresher = None if self.demo else subprocess.Popen(
            [*C.system.SELF, "index", "--fast"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.teacher = None            # teaches the local model the new sessions, however long that takes

    # -- data
    def load(self):
        self.sessions, self.problems = index.load()
        nicks, picks, when = index.load_state()
        self.links = index.load_links()
        self.engine = search.Engine(self.sessions, nicks, picks, when)
        self.nick_of = {k: n for n, k in self.engine.nicks.items()}
        if self.brain:
            self.brain.know(self.projects(), self.links)
        self.think()

    def think(self):
        if self.mode == "nick":
            return                          # the box holds a nickname now, not a request
        self.fresh = self.engine.new_chat(self.text)
        self.result = self.engine.search(self.text, limit=9) if self.text.strip() and not self.fresh else None
        self.old = []
        ask = self.meant()
        if self.thinker:
            self.thinker.ask(ask)
        near = self.thinker.got[1] if self.thinker and ask and self.thinker.got[0] == ask else None
        if self.result:
            self.result = self.engine.blend(self.result, near)
        elif self.fresh and len(ask) > 3:
            cwd, topic = self.new_place()
            self.old = self.engine.before(topic, near, index.project_of(cwd))
        self.show_thought()

    def meant(self):
        """The part of the text worth comparing by meaning."""
        if self.fresh:
            return self.new_place()[1].strip()
        return self.result.q.where.strip() if self.result else ""

    def place(self):
        """Where a new chat would open, if that is not obvious."""
        named, _ = search.new_folder(self.text, self.sessions, self.exists)
        return " in " + short_path(named or (str(C.HOME) if self.window else C.here()), 30)

    def new_place(self):
        cwd, topic = search.new_folder(self.fresh[1], self.sessions, self.exists)
        return cwd or (str(C.HOME) if self.window else C.here()), topic

    def show_thought(self):
        """Let the brain act out the real search result."""
        if not self.brain:
            return
        if self.fresh:                               # a new chat: point at the old work like it
            old = list(dict.fromkeys(s["project"] for s in self.old))[:3]
            if 0 <= self.sel < len(self.old):
                self.brain.focus([self.old[self.sel]["project"]])
            else:
                self.brain.focus([], old)
            return
        hits = self.result.hits if self.result else []
        rivals = list(dict.fromkeys(h.s["project"] for h in hits if h.felt or h.cover >= 0.5 * hits[0].cover))[:3]
        if hits and self.result.verdict == "clear":
            self.brain.focus(rivals[::-1])           # weakest first, the winner last
        else:
            self.brain.focus([], rivals if hits and self.result.verdict == "close" else [])

    def projects(self):
        """(name, messages, days since last use), oldest project first."""
        out = {}
        for s in self.engine.docs:
            p = out.setdefault(s["project"], [s["created"] or s["updated"], 0, 0])
            p[0] = min(p[0], s["created"] or s["updated"])
            p[1] += s["prompts"]
            p[2] = max(p[2], s["updated"])
        now = time.time()
        return [(n, m, max(0, now - last) / 86400) for n, (_, m, last) in
                sorted(out.items(), key=lambda kv: (kv[1][0], kv[0]))]

    def in_state(self, *states):
        """Open sessions in one of these states, the longest-waiting last."""
        got = [(v["since"], self.engine.by_key[k]) for k, v in self.live.items()
               if v["state"] in states and k in self.engine.by_key
               and (v["state"] == "waiting" or not self.engine.by_key[k]["hidden"])]
        return [s for _, s in sorted(got, key=lambda x: -x[0])]

    def needs_me(self):
        """Waiting sessions worth interrupting for. After two days a question is old news:
        its row still says so, but it no longer turns red or goes to the top."""
        return [s for s in self.in_state("waiting") if time.time() - self.live[s["key"]]["since"] < 2 * 86400]

    def show_live(self):
        if self.brain and self.lapse is None:
            self.brain.live = {self.engine.by_key[k]["project"] for k in self.live if k in self.engine.by_key}
            self.brain.need = {s["project"] for s in self.needs_me()}

    @property
    def sel(self):
        return self._sel

    @sel.setter
    def sel(self, i):
        """Choosing a row freezes the list: nothing may slide under the highlight."""
        if i < 0:
            self.held, self.via = None, ""     # and what Ctrl+T chose belongs to a chosen row
        elif self.held is None:
            self.held = self.items_now()
        self._sel = i

    def items(self):
        return self.held if self.held is not None else self.items_now()

    def items_now(self):
        if self.fresh:
            return self.old
        if self.result:
            return [h.s for h in self.result.hits]
        if self.text.strip():
            return []
        if self.only:
            return [s for s in self.engine.recent(10 ** 6) if s["project"] == self.only][:9]
        first = self.needs_me()
        return (first + [s for s in self.engine.recent(9 + len(first)) if s not in first])[:9]

    def news(self):
        """One line about what needs the person, or ""."""
        parts = [f"{s['project']} is waiting for you" + (f" ({self.live[s['key']]['why']})" if self.live[s["key"]]["why"] else "")
                 for s in self.needs_me()]
        now = time.time()
        parts += [f"{s['project']} finished {lasted(self.live[s['key']]['since'])} ago" for s in self.in_state("idle")
                  if now - self.live[s["key"]]["since"] < 7200]
        return "   ".join(dict.fromkeys(parts))

    def messages(self, s=None):
        """Tab goes round these. The first is Brain's own reading of the text for this session."""
        if not self.result:
            return [""]
        if s is None:
            items = self.items()
            s = items[max(0, self.sel)] if self.sel < len(items) and items else None
        return list(dict.fromkeys([self.said_to(s)[0], self.text.strip(), ""]))

    def message(self, s=None):
        """What will be said, to session `s` if it is known which one."""
        if self.decided is not None:
            return self.decided
        m = self.messages(s)
        return m[self.say % len(m)]

    def said_to(self, s):
        q = self.result.q if self.result else None
        if not q or not s:
            return (q.message, q.sure) if q else ("", True)
        meant = next((h.nick for h in self.result.hits if h.nick and h.s["key"] == s["key"]), "")
        return search.say(q, s, meant or self.nick_of.get(s["key"], ""))

    def wants_answer(self, s, promised=None):
        """Must the person be asked before this is said to this session?

        Yes when it is not certain. Also when another row was picked by its number and would be told
        something else than the line above the list promised (`promised`).
        """
        if self.decided is not None:
            return False
        message = self.message(s)
        if message and promised is not None and message != promised:
            return True
        return bool(message) and not self.say % len(self.messages(s)) and not self.said_to(s)[1]

    def way(self, s):
        """What Ctrl+T chose for this session: "", "copy" or a tool."""
        return self.via if self.via and s and self.via_key == s["key"] and self.via in self.ways(s) else ""

    def copies(self, s):
        """Will this chat of another account go on in a copy without asking? The screen says so beforehand."""
        return bool(self.copy_on and s and s.get("account") == "other")

    def saved_copy(self):
        return C.settings()["copy_on_switch"]

    # -- the permission switch at the bottom
    def saved_skip(self):
        return C.settings()["skip_permissions"]

    def save(self, key, value):
        try:
            C.save_setting(key, value)
            return True
        except (OSError, ValueError) as e:
            self.tell(f"Could not save the switch, so nothing changed: {e}", RED)
            return False

    def switch_skip(self):
        """F4. Prompts come back at once, but go away only after a second F4: the first may be an accident."""
        now, before = time.monotonic(), self.f4_at
        self.f4_at = now
        if now - self.f4_did < HELD or now - before < HELD * 0.35:      # a key held down repeats itself
            return
        self.f4_did = now
        if not self.skip and not self.sure_until:
            self.sure_until = now + 10
            return
        self.sure_until = 0
        if self.save("skip_permissions", not self.skip):
            self.skip = not self.skip

    def switch_line(self, w):
        key = "F4 switch"
        if self.skip:                                   # whatever else is going on: this is what will be used
            box, col, text = "[ ON ]", RED, "skip permissions: Claude and agy act without asking you"
        elif self.sure_until:
            box, col, key = "[ OFF ]", GOLD, "any other key: no" if w > 72 else ""
            text = ("let Claude and agy act WITHOUT asking you? F4 again: yes" if w > 90 else
                    "skip permissions? F4 again: yes" if w > 46 else "skip? F4 again: yes")
        elif self.bypass:
            box, col = "[ OFF ]", GOLD
            text = "off here, but your own Claude settings skip permission prompts" if w > 86 else "your Claude settings skip prompts"
        else:
            box, col, text = "[ OFF ]", GREEN, "skip permissions: Claude and agy ask before they act"
        room = w - len(box) - len(key) - 8
        return f"  {col}{box}{RESET}  {DIM}{fit(text, room)}{RESET}  {FAINT}{key}{RESET}"

    # -- time-lapse
    def lapse_now(self):
        """(date shown, project -> (messages, days since use), sessions so far)."""
        docs = self.engine.docs
        start = min((s["created"] or s["updated"] for s in docs), default=time.time())
        t = min(1.0, max(0.0, self.lapse / LAPSE))
        date, then, count = start + (time.time() - start) * t, {}, 0
        for s in docs:
            made = s["created"] or s["updated"]
            if made > date:
                continue
            count += 1
            # messages are spread evenly over the life of a session
            part = 1.0 if s["updated"] <= date else (date - made) / max(1.0, s["updated"] - made)
            old = then.get(s["project"], (0, 1e9))
            then[s["project"]] = old[0] + s["prompts"] * part, min(old[1], (date - min(s["updated"], date)) / 86400)
        return date, then, count

    def lapse_step(self, dt):
        if self.lapse is None or not self.brain:
            return
        self.lapse += dt
        self.brain.names = not self.private
        self.brain.past(self.lapse_now()[1])

    def end_lapse(self):
        self.lapse, self.size = None, (0, 0)          # draw everything afresh, for today

    def lapse_panel(self, w):
        date, then, count = self.lapse_now()
        bar = min(46, w - 8)
        done = int(bar * min(1, max(0, self.lapse / LAPSE)))
        total = int(sum(m for m, _ in then.values()))
        facts = "   ".join(f"{n:,} {what}{'s' * (n != 1)}" for n, what in
                           ((len(then), "project"), (count, "session"), (total, "message")) if n)

        def middle(text, col):
            text = fit(text, w - 4).rstrip()
            return " " * ((w - width(text)) // 2) + col + text + RESET
        out = ["", middle(time.strftime("%B %Y", time.localtime(date)), GOLD), "", middle(facts, TEXT), "",
               " " * ((w - bar) // 2) + f"{CYAN}{'━' * done}{FAINT}{'─' * (bar - done)}{RESET}", ""]
        if not self.private and then:
            top = sorted(then.items(), key=lambda kv: -kv[1][0])[:3]
            out.append(middle("most work in: " + ", ".join(p for p, _ in top), DIM))
        return out

    def look_live(self):
        return S.live()

    def ways(self, s):
        """What Ctrl+T can do with this session, besides opening it."""
        return [""] + (["copy"] if s["tool"] != "agy" and s["kind"] == "live" else []) + [
            t for t in C.TOOLS if t != s["tool"] and self.installed(t)]

    # -- actions
    def edited(self):
        if self.news_in and self.mode != "nick":
            self.news_in = False
            self.mode = "type"
            self.load()
        self.sel, self.say, self.mode, self.note, self.only, self.via = -1, 0, "type", "", "", ""
        self.decided = self.digit = None
        if self.brain:
            self.brain.poke()
        self.think()

    def tell(self, text, col=DIM):
        self.note, self.note_col = text, col

    def choose(self, s, promised=None):
        """Open this session, unless something about it needs a decision first."""
        self.via = self.way(s)             # what was chosen for another session does not count
        if self.decided is not None and self.decided_key != s["key"]:
            self.decided = None            # and so was that
        if self.wants_answer(s, promised):
            self.pending, self.mode = s, "warn"
            self.tell("")                  # its numbers meant something else
            how = self.via or ("copy" if self.copies(s) else "")
            self.checked = launch.Check("say", f"Say “{C.one_line(self.message(s), 300)}” to it?", [
                ("1", "say:yes", {"": "yes, open it and say that", "copy": "yes, in a copy"}.get(
                    how, f"yes, hand it over to {self.via}")),
                ("2", "say:no", {"": "no, just open it", "copy": "no, just open a copy"}.get(
                    how, f"no, just hand it over to {self.via}")),
                ("3", "say:new", f"start a new {launch.NAMES[self.new_tool()]} chat with “{C.one_line(self.text, 60)}” instead")])
            return
        self.checked = self.check(s)
        blocked = self.checked.problem in ("moved", "note", "app", "no-tool")
        if self.via and not (self.via == "copy" and blocked):
            return self.start(s, "fork" if self.via == "copy" else "to:" + self.via)
        # Only what the screen said: a row picked by its number is described by its mark alone.
        go = self.checked.go if self.copies(s) and not (self.cramped and (self.mode == "choose" or promised is not None)) else ""
        if self.checked.problem and not go:
            self.pending, self.mode = s, "warn"
            self.tell("")                  # an older note would take the room of what will be said
            return
        self.start(s, go or "resume")

    def start(self, s, action):
        if action.startswith("say:"):
            self.mode, self.pending = "type", None
            if action == "say:new":
                return self.start_new()
            self.decided = self.said_to(s)[0] if action == "say:yes" else ""
            self.decided_key = s["key"]
            return self.choose(s)
        if action == "always":
            if not self.save("copy_on_switch", True):
                return                                  # the question stays, and says why
            self.copy_on, action = True, "fork"
        launch.SHOWN_SKIP = self.skip
        try:
            plan = self.plan_for(s, action, self.message(s))
        except (launch.LaunchError, OSError, sqlite3.Error) as e:
            return self.tell(str(e), RED)
        if self.result and not self.demo and self.picked and action == "resume":
            self.lesson = search.learnable(self.result.q), s["key"]      # learned once it really opens
        if action == "app":
            try:
                launch.go_app(plan)
                self.mode = "type"
                self.tell("Opening the Antigravity app…", GREEN)
            except OSError as e:
                self.tell(f"Could not open the app: {e.strerror}", RED)
            return
        self.finish(plan, s["project"])

    # What the demo replaces: everything that would touch real sessions or tools. The rest is shared.
    def check(self, s):
        return launch.check(s)

    def plan_for(self, s, action, message):
        return launch.act(s, action, message)

    def plan_new(self, tool, topic, cwd, learn_from):
        return launch.build_on(learn_from, topic, tool, cwd) if learn_from else launch.new(tool, topic, cwd)

    def installed(self, tool):
        return bool(C.tool_bin(tool))

    def new_tool(self):
        return (self.fresh or ("", ""))[0] or (self.via if self.via in launch.NAMES else launch.default_tool())

    def start_new(self, learn_from=None):
        launch.SHOWN_SKIP = self.skip
        self.fresh = self.fresh or search.parse_new(self.text) or (self.via if self.via in launch.NAMES else "", self.text.strip())
        if not learn_from:
            self.sel, self.old = -1, []
        cwd, topic = self.new_place()
        try:
            plan = self.plan_new(self.fresh[0], topic, cwd, learn_from)
            self.finish(plan, learn_from["project"] if learn_from else index.project_of(cwd))
        except (launch.LaunchError, OSError, sqlite3.Error) as e:
            self.tell(str(e), RED)

    def stop_opening(self):
        """Esc while something is opening: it does not open."""
        self.plan, self.hurry, self.lesson = None, False, None
        self.edited()
        self.tell("Stopped. Nothing was opened.")

    def finish(self, plan, name):
        self.plan = plan
        self.tell(("Demo: would " if self.demo else "Opening ") + plan.label, GOLD)
        if self.brain:
            going = self.brain.target or ()
            others = [p for p in (going[:-1] or self.brain.maybe[::-1]) if p != name]
            self.brain.focus([*others, name])   # carries on if the signal is already on its way

    def take_digit(self):
        """A number was pressed and nothing followed: that was the answer."""
        v, self.digit = int(self.digit[0]), None
        items = self.items()
        if v == 0:
            self.start_new()
        elif v <= len(items):
            promised = self.message(items[max(0, self.sel)])     # what the line above the list says
            self.picked = True
            self.sel = v - 1
            self.choose(items[v - 1], promised)

    def which(self, items):
        most = min(3, len(items), self.rows_for_list())
        self.tell(f"Which one? Press {'1' if most == 1 else f'1-{most}'}, or ↑↓ and Enter. 0 starts a new chat{self.place()}.", GOLD)

    def enter(self):
        if self.digit:
            return self.take_digit()
        items = self.items()
        if self.fresh:
            return self.start_new(items[self.sel] if 0 <= self.sel < len(items) else None)
        self.picked = 0 <= self.sel < len(items)
        if self.picked:
            return self.choose(items[self.sel])
        if not self.text.strip():
            return self.tell("Type what you want to work on, or pick one with the arrow keys.")
        if self.result.verdict == "clear":
            return self.choose(items[0])
        self.mode, self.held = "choose", items
        if self.result.verdict == "close":
            self.which(items)
        elif items:
            self.tell("No good match. Press a number to pick one, 0 for a new chat, or type other words.", GOLD)
        else:
            gone = next((n for n in self.engine.lost if f" {n} " in f" {C.nick_words(self.text)} "), "")
            self.tell((f"“{gone}” was a chat that no longer exists. " if gone else "Nothing matches. ") + "Press 0 for a new chat, or type other words.", GOLD)

    def key(self, kind, v):
        self.dirty = True
        if v in ("focus", "blur") and kind == "key":
            self.focused = v == "focus"
            return True
        if (kind, v) != ("key", "f4") and self.sure_until:
            self.sure_until = 0             # anything else means no, and does what it always does
            if (kind, v) == ("key", "esc"):
                return True                 # except Esc: that was the answer
        if kind == "key" and v == "quit":
            return False
        if kind == "key" and v != "enter":
            self.digit = None               # doing something else: the number was not an answer
        if self.lapse is not None:                 # any key ends the time-lapse
            if self.private:
                return False                       # never on to a view that shows names
            self.end_lapse()
            return True
        if kind == "key" and v == "f3" and self.mode == "type" and not self.plan:
            self.lapse, self.size = 0.0, (0, 0)
            return True
        if self.plan:
            if kind == "key" and v == "esc":
                self.stop_opening()
            self.hurry |= v == "enter"      # Enter again skips the rest of the animation
            return True
        if kind == "key" and v == "f4":
            self.switch_skip()
            return True
        if kind == "key" and v == "f2":
            if self.mode == "explore":
                self.stop_exploring()
            if self.save("animation", not self.anim_on):
                self.anim_on = not self.anim_on
                self.size = (0, 0)
            return True
        if self.mode == "warn":
            if kind == "key" and v == "esc":
                self.mode, self.pending, self.decided, self.sel, self.via = "type", None, None, -1, ""
                self.tell("")
            elif kind == "text":
                for k, action, _ in self.checked.options:
                    if v.lower() == k:
                        self.start(self.pending, action)
                        break
            return True
        if self.mode == "explore":
            if kind == "key" and v in ("left", "right", "up", "down") and self.brain:
                self.brain.move(v)
                return True
            picked = self.brain.pick if self.brain else None
            self.stop_exploring()
            if kind == "key" and v in ("enter", "nick") and picked:
                self.only, self.sel = picked, 0
            if kind == "key" and v != "nick":
                return True
        elif kind == "key" and v in ("left", "right", "tab") and not self.text and self.mode == "type":
            if self.brain:
                self.mode, self.sel, self.only, self.via = "explore", -1, "", ""
                self.brain.pick = self.only or None
                self.brain.move(v if v != "tab" else "right")
                self.tell("")
            else:
                self.tell("Exploring needs the animation (F2) and a taller window.")
            return True
        items = self.items()
        if self.mode == "choose" and kind == "text":
            if self.digit:                         # "2nd player bug": words, not a choice
                v, self.digit = self.digit[0] + v, None
            elif v in [str(i) for i in range(min(len(items), self.rows_for_list()) + 1)]:
                self.digit = v, time.monotonic()    # acted on in a moment, unless more is typed
                return True
        if kind == "text":
            v = "".join(ch for ch in v.replace("\t", " ") if ch == "\n" or ch >= " " and not "\x7f" <= ch < "\xa0")
            self.text = self.text[:self.cur] + v + self.text[self.cur:]
            self.cur += len(v)
            self.changed()
            return True
        t, c = self.text, self.cur
        if v == "esc":
            if self.mode == "nick":
                self.end_nick()
            elif self.mode == "choose":
                self.mode, self.sel, self.via, self.digit = "type", -1, "", None
                self.tell("")
            elif t and self.sel >= 0:
                self.sel = -1              # first let go of the row, keep the words
                self.tell("")
            elif t:
                self.text, self.cur = "", 0
                self.edited()
            elif self.only or self.sel >= 0:
                self.only, self.sel, self.via = "", -1, ""
            else:
                return False
        elif v == "enter":
            self.save_nick() if self.mode == "nick" else self.enter()
        elif v in ("up", "down") and self.mode != "nick" and items:
            n = len(items)
            self.sel = (self.sel + (1 if v == "down" else -1)) if self.sel >= 0 else (0 if v == "down" else n - 1)
            self.sel %= n
            self.via = ""                  # chosen for the row before, not for this one
            if self.mode == "choose":
                self.mode = "type"         # the arrows took over from the numbers
                self.tell("Enter opens this one.")
            if self.fresh:
                self.show_thought()
        elif v == "tool" and self.mode != "nick" and items and not self.fresh:
            s = items[max(0, self.sel)]
            others = self.ways(s)
            self.sel, self.via_key = max(0, self.sel), s["key"]
            if self.mode == "choose":
                self.mode = "type"             # a row is chosen now, so numbers are words again
                self.tell("Enter opens this one.")
            self.via = others[(others.index(self.via if self.via in others else "") + 1) % len(others)]
            if len(others) == 1:
                self.tell("No other tool is installed to hand this over to.")
        elif v == "tab" and self.mode != "nick":
            self.say += 1
        elif v == "nick" and self.mode != "nick" and items:
            self.pending = items[max(0, self.sel)]
            self.saved_text, self.mode = (t, c), "nick"
            self.text, self.cur = "", 0
            self.tell(f"Nickname for “{self.pending['title'][:60]}”, then Enter. Esc cancels.", GOLD)
        elif v == "left":
            self.cur = max(0, c - 1)
        elif v == "right":
            self.cur = min(len(t), c + 1)
        elif v == "home":
            self.cur = 0
        elif v == "end":
            self.cur = len(t)
        elif v in ("wleft", "wback"):
            i = len(t[:c].rstrip())
            while i and not t[i - 1].isspace():
                i -= 1
            if v == "wback":
                self.text = t[:i] + t[c:]
            self.cur = i
        elif v == "wright":
            self.cur = c + len(re.match(r"\s*\S*", t[c:])[0])
        elif v == "back":
            self.text, self.cur = t[:max(0, c - 1)] + t[c:], max(0, c - 1)
        elif v == "del":
            self.text = t[:c] + t[c + 1:]
        elif v == "clear":
            self.text, self.cur = t[c:], 0
        if self.text != t and v in ("wback", "back", "del", "clear"):
            self.changed()
        return True

    def stop_exploring(self):
        self.mode = "type"
        if self.brain:
            self.brain.pick = None

    def changed(self):
        if self.mode != "nick":
            self.edited()

    def end_nick(self):
        self.taking = ""
        (self.text, self.cur), self.mode, self.pending, self.sel = self.saved_text, "type", None, -1
        self.tell("")
        self.think()

    def save_nick(self):
        name = C.nick_words(self.text)
        owner = self.engine.by_key.get(self.engine.nicks.get(name))
        if owner and owner["key"] != self.pending["key"] and self.taking != name:
            self.taking = name
            return self.tell(f"That is the nickname of “{C.one_line(owner['title'], 60)}”. Enter again gives it to this one instead.", GOLD)
        self.taking = ""
        try:
            name = index.set_nick(self.text, self.pending["key"])
        except (ValueError, sqlite3.Error) as e:
            return self.tell(str(e), RED)
        self.end_nick()
        self.load()
        self.tell(f"Saved. “{name}” now always means that session.", GREEN)

    # -- drawing
    def layout(self):
        w, h = terminal_size()
        if (w, h) != self.size:
            self.size, self.shown = (w, h), {}
            sys.stdout.write("\x1b[2J")
            # below the brain: name, box (3), message line, gap, 9 lines of list and card, note, switch, keys
            rows = min(24, h - (19 if h >= 35 else 16))
            moving = self.anim_on or self.lapse is not None
            picked = self.brain.pick if self.brain else None
            self.brain = Brain(min(w, 78), rows) if moving and rows >= 7 and w >= 30 else None
            if self.brain:
                self.brain.know(self.projects(), self.links)
                self.brain.names = not self.private
                if self.mode == "explore" and picked in self.brain.home:
                    self.brain.pick = picked
                if self.lapse is None:
                    self.show_live()
                    self.think()
                else:
                    self.lapse_step(0)
            if self.mode == "explore" and not (self.brain and self.brain.pick):
                self.stop_exploring()              # no room to explore any more

    def rows_for_list(self):
        used = (self.brain.rows if self.brain else 0) + 10
        return max(1, min(9, self.size[1] - used))

    def list_row(self, i, s, w):
        on = i == self.sel
        tag = {"live": s["tool"], "app": "agy app", "note": "note"}[s["kind"]]
        right = f"{fit(s['project'], 18 if w >= 90 else 13)} {fit(msgs(s), 9)} {fit(ago(s['updated']), 8)}" if w >= 72 else fit(ago(s["updated"]), 8)
        state = self.live.get(s["key"], {}).get("state")
        dot = "●" if state else " "
        dot_col = RED if state == "waiting" else GREEN
        nick = self.nick_of.get(s["key"])
        names = s.get("names") or [s["title"]]
        title = (f"[{nick}] " if nick else "") + s["title"] + (f"  ← {names[-1]}" if names[-1] not in ("", s["title"]) else "")
        room, mark = w - 17 - width(right), ""
        if s.get("account") == "other":                     # kept in sight: only the title is cut
            mark = "  (in a copy)" if self.copies(s) else "  (other account)"
            self.cramped = room < 30                         # then the title needs the room more
            mark = "" if self.cramped else mark
            title = title if width(title) + len(mark) <= room else fit(title, max(1, room - len(mark)))
        col = GOLD if on else TEXT
        tcol = {"claude": LILAC, "agy": CYAN, "codex": GREEN}.get(tag, FAINT)
        return (f"{GOLD if on else FAINT}{'▸' if on else ' '} {i + 1} {tcol}{fit(tag, 8)}{dot_col}{dot} "
                f"{col}{fit(title + mark, room)} {DIM}{right}{RESET}")

    def state_line(self, s):
        v = self.live.get(s["key"])
        if not v:
            return "", DIM
        where = launch.where_is(v["pid"]) if v["pid"] else "another terminal"
        long = f" for {lasted(v['since'])}" if v["since"] else ""
        return {"waiting": (f"waiting for you{long}: {v['why'] or 'needs an answer'}, in {where}", RED),
                "busy": (f"working right now, in {where}", GREEN),
                "idle": (f"finished {lasted(v['since'])} ago, still open in {where}", GREEN),
                }.get(v["state"], (f"open in {where}", GREEN))

    def card(self, s, w):
        """Where was I? The last request, how it ended, what changed. Always CARD lines."""
        def row(name, text, n=1, col=TEXT):
            got = wrap(text, w - 15, n)
            return [f"  {FAINT}{fit(name if i == 0 else '', 11)}{col}{x}{RESET}" for i, x in enumerate(got)]
        out = [f"  {FAINT}{'─' * (w - 4)}{RESET}"]
        out += row("you asked", s["ask"] or s["first"] or "(not recorded)")
        out += row("it ended", re.sub(r"\*\*|`+|(?:^|(?<= ))#+ ", "", s["last"]) or "(no reply yet)", 2)
        state, col = self.state_line(s)
        if s.get("account") and not state:
            state, col = "belongs to another Claude account; opening it " + (
                "goes on in a copy" if self.copies(s) else "offers a copy"), GOLD
        if state:
            out += row("now", state, 1, col)
        files = list(dict.fromkeys(f for f in s["files"].split("\n") if f))
        if files:
            out += row("changed", ", ".join(files[::-1]), 1, DIM)
        folder = launch.tilde(s["cwd"]) if s["cwd"] else "unknown"
        out += row("folder", folder + ("" if not s["cwd"] or self.exists(s["cwd"]) else "  (gone or moved)"), 1, DIM)
        return (out + [""] * CARD)[:CARD]

    def project_card(self, name, w):
        mine = [s for s in self.engine.recent(10 ** 6) if s["project"] == name]
        if not mine:
            return []
        total = sum(s["prompts"] for s in mine)
        head = f"{len(mine)} session{'s' * (len(mine) != 1)}, {total} messages, last used {ago(mine[0]['updated'])}"
        out = [f"  {GOLD}{fit(name, min(30, w // 3))}{DIM}{fit(head, w - 4 - min(30, w // 3))}{RESET}"]
        for s in self.in_state("waiting", "busy"):
            if s["project"] == name:
                text, col = self.state_line(s)
                out.append(f"  {col}{fit(text, w - 4)}{RESET}")
        kin = [(b if a == name else a, t) for a, b, _, t in self.links if name in (a, b)]
        for who, topics in kin[:3]:
            out.append(f"  {CYAN}{fit('linked to ' + who, min(34, w // 2))}{DIM}{fit(', '.join(topics), w - 4 - min(34, w // 2))}{RESET}")
        if not kin:
            out.append(f"  {FAINT}{fit('no strong link to another project yet', w - 4)}{RESET}")
        out.append("")
        out += [self.list_row(i, s, w) for i, s in enumerate(mine[:3])]
        return out

    def draw(self):
        self.layout()
        w, h = self.size
        lines, inner = [], max(10, min(w - 2, 100))
        left = " " * ((w - inner) // 2)

        def put(text=""):
            lines.append(left + text if text else "")

        if self.brain:
            pad = " " * ((w - self.brain.cols) // 2)
            lines += [pad + r for r in self.brain.render()]
        if self.lapse is not None and self.brain:
            for line in self.lapse_panel(inner):
                put(line)
            lines = lines[:h - 1] + [""] * (h - 1 - len(lines))
            put(f"  {FAINT}{fit('any key ends the time-lapse', inner - 4)}{RESET}")
            return self.paint(lines[:h], (h, 1))
        if self.lapse is not None:                 # too small to show it, and nothing else may show
            say = "Make this window bigger to see the time-lapse." if h > 1 else ""
            return self.paint(([""] * (h // 2) + [fit("  " + say, w)] + [""] * h)[:h], (h, 1))
        name = {"nick": "NICKNAME", "explore": "E X P L O R E"}.get(self.mode, "B R A I N")
        if h >= 16:
            lines.append(" " * max(0, (w - len(name)) // 2) + LILAC + name + RESET)
        # input box, scrolled so the cursor stays visible
        room = inner - 5
        used, start = 0, self.cur
        while start > 0 and used + cw(self.text[start - 1]) <= room - 1 and start > self.cur - 1000:
            start -= 1
            used += cw(self.text[start]) if self.text[start] != "\n" else 1
        if self.scroll <= self.cur and self.scroll >= start:
            start = self.scroll                 # keep the view still while the cursor stays in it
        self.scroll = start
        flat = self.text[start:start + room + 1].replace("\n", "⏎")
        view = fit(flat, room)
        if not self.text:
            hint = "a short name for this session" if self.mode == "nick" else \
                "what do you want to work on?  e.g. continue the web shop login, add password reset"
            view = FAINT + fit(hint, room)
        edge = GOLD if self.mode in ("choose", "warn", "nick") else LILAC
        put(f"{edge}╭{'─' * (inner - 2)}╮{RESET}")
        box_row = len(lines)
        put(f"{edge}│ {CYAN}› {TEXT}{view}{edge}│{RESET}")
        put(f"{edge}╰{'─' * (inner - 2)}╯{RESET}")
        cursor = (box_row + 1, len(left) + 5 + width(self.text[self.scroll:self.cur].replace("\n", "⏎")))

        items = self.items()
        if self.mode == "warn":
            roomy = h - len(lines) > 14 + len(self.checked.options)
            put(f"  {TEXT}{fit(self.pending['title'], inner - 4)}{RESET}")
            if roomy:
                put()
            tiny = h < 14 and len(self.checked.options) > 2 and self.checked.problem != "say"     # room for what will be said
            for part in wrap(self.checked.text, inner - 4, 4 if roomy else 1 if tiny else 2):
                put(f"  {GOLD}{part}{RESET}")
            if roomy:
                put()
            for k, _, label in self.checked.options:
                put(f"  {GOLD}{k}{TEXT}  {fit(label, inner - 8)}{RESET}")
            m = self.message(self.pending)
            if m and self.checked.problem != "say":
                put(f"  {DIM}{fit(f'and then say: “{C.one_line(m, 300)}”', inner - 4)}{RESET}")
            if h >= 16:
                put(f"  {GOLD}Esc{TEXT}  go back{RESET}")
        else:
            target = items[max(0, self.sel)] if items and not self.fresh else None
            if self.plan:
                put(f"  {GOLD}{fit(('' if self.demo else 'opening ') + self.plan.label, inner - 4)}{RESET}")
            elif self.fresh:
                tool, topic = self.fresh
                folder, topic = self.new_place()
                tool = tool or launch.default_tool()
                learn = items[self.sel] if 0 <= self.sel < len(items) else None
                extra = f", learning first from {C.plain(learn['project'])}" if learn else \
                    "    you've worked on this before: ↓ reuse it" if items else ""
                room = max(12, inner - 4 - width(extra) - len(f"new {tool} chat in "))
                text = f"new {tool} chat in {short_path(folder, room)}" + extra
                put(f"  {GOLD if items else GREEN}{fit(text, inner - 4)}{RESET}")
            elif self.way(target) and self.sel >= 0 and self.mode != "nick":
                m, way = self.message(target), self.way(target)
                if way == "copy":
                    text = f"in a copy, say “{C.one_line(m, 200)}”" if m else \
                        "continues in a copy, on the account you are signed in to now"
                else:
                    text = f"over to {launch.NAMES[way]}, say “{C.one_line(m, 200)}”" if m else \
                        f"hands this over to {launch.NAMES[way]}: a new chat there reads a summary of it first"
                put(f"  {GOLD}{fit(text, inner - 4)}{RESET}")
            elif self.result and items and self.mode != "nick":
                m = self.message(target)
                text = f"will say: “{C.one_line(m, 400)}”" if m else "opens without sending a message"
                if self.copies(target) and self.mode != "choose":        # there each row has its own mark
                    text = f"in a copy{' on this account' if inner >= 74 else ''}: “{C.one_line(m, 400)}”" if m else \
                        "continues in a copy, on the account you are signed in to now"
                more = "  Tab to change" if len(self.messages()) > 1 else ""
                put(f"  {DIM}{fit(text, inner - 4 - len(more))}{FAINT}{more}{RESET}")
            elif self.mode == "explore":
                put(f"  {DIM}{fit('arrows move from project to project', inner - 4)}{RESET}")
            elif self.only:
                put(f"  {GOLD}{fit(self.only, inner - 4)}{RESET}")
            elif not self.text and self.mode != "nick":
                news = self.news()
                if news:
                    put(f"  {RED if self.needs_me() else GREEN}{fit(news, inner - 4)}{RESET}")
                else:
                    none = "No sessions found yet. Type: new claude, then what you want to work on."
                    put(f"  {DIM}{fit('recent' if items else 'Reading your sessions...' if self.refresher else none, inner - 4)}{RESET}")
            else:
                put()
            put()
            room = self.rows_for_list()
            if self.mode == "explore" and self.brain:
                for line in self.project_card(self.brain.pick, inner)[:room]:
                    put(line)
            elif self.mode != "nick":
                chosen = items[self.sel] if 0 <= self.sel < len(items) else None
                if chosen and 4 <= room <= CARD:                # little room: this row and its card
                    put(self.list_row(self.sel, chosen, inner))
                    for line in self.card(chosen, inner)[1:room]:
                        put(line)
                else:
                    rows = max(1, room - CARD) if chosen and room > CARD else room
                    top = min(max(0, self.sel - rows // 2), max(0, len(items) - rows)) if chosen else 0
                    for i, s in list(enumerate(items))[top:top + rows]:
                        put(self.list_row(i, s, inner))
                    if chosen and room > CARD:
                        for line in self.card(chosen, inner):
                            put(line)
        note, col = self.note, self.note_col
        if not note and C.NOTICES:
            note, col = C.NOTICES[0], RED
        if not note and self.problems:
            note, col = self.problems[0], RED
        lines = lines[:max(0, h - 3)]
        lines += [""] * (h - 3 - len(lines))
        put(f"  {col}{fit(C.one_line(note, 300), inner - 4)}{RESET}" if note else "")
        put(self.switch_line(inner))
        keys = "Enter skips the animation   Esc stops" if self.plan else {"explore": "←→↑↓ move   Enter its sessions   Esc back   or just start typing",
                "warn": "press one of the keys above   Esc back",
                "choose": "press a number   ↑↓ then Enter   Esc back",
                "nick": "Enter save   Esc cancel"}.get(
            self.mode, ("Enter open   ↑↓ pick   Tab message   Ctrl+T copy/other tool   Ctrl+N nickname   Esc clear" if inner >= 92 else
                         "Esc clear  Enter open  ↑↓ pick  Tab message  Ctrl+T copy/tool  Ctrl+N name")
            if self.text else ("↑↓ sessions   ←→ explore your brain   F3 watch it grow   F2 animation   Esc close" if inner >= 86 else
                                       "Esc close  ↑↓ sessions  ←→ explore your brain  F3 watch it grow"))
        put(f"  {FAINT}{fit(keys, inner - 4)}{RESET}")
        self.paint(lines[:h], cursor)

    def paint(self, lines, cursor):
        lines = [shade(x) for x in lines]
        out = ["\x1b[?2026h\x1b[?25l"]
        for i, line in enumerate(lines):
            if self.shown.get(i) != line:
                self.shown[i] = line
                out.append(f"\x1b[{i + 1};1H{line}\x1b[K")
        if self.mode not in ("warn", "explore") and not self.plan and self.lapse is None:
            out.append(f"\x1b[{cursor[0]};{cursor[1]}H\x1b[?25h")
        out.append("\x1b[?2026l")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    # -- main loop
    def run(self):
        board, left = C.system.Keyboard(), False

        def restore():
            nonlocal left
            if not left:
                left = True
                try:
                    os.write(sys.stdout.fileno(), LEAVE.encode())
                except OSError:
                    pass
                board.restore()

        atexit.register(restore)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
        try:
            board.raw()
            sys.stdout.write(ENTER)
            self._loop(board)
        finally:
            restore()
            atexit.unregister(restore)
        if self.plan and self.lesson:
            index.learn(*self.lesson)
        return self.plan

    def _loop(self, board):
        keys = Keys()
        last, stop_at = time.monotonic(), None
        self.heard = self.thinker.got if self.thinker else None
        while True:
            now = time.monotonic()
            if not self.plan:
                stop_at = None                     # stopped again before it opened
            if self.plan and stop_at is None:
                stop_at = now + (self.brain.left() + 0.6 if self.brain else 0)
            if self.digit and now - self.digit[1] > 0.4:
                self.take_digit()
                self.dirty = True
            if stop_at and (now >= stop_at or self.hurry):
                return
            if self.refresher and self.refresher.poll() is not None:
                said = self.refresher.stderr.read().decode(errors="replace").strip()
                if self.refresher.returncode:
                    self.tell("Your sessions could not be updated: " + (said.splitlines() or ["unknown error"])[-1], RED)
                self.refresher, self.news_in = None, True
                self.dirty = True
                if self.thinker:
                    self.teacher = subprocess.Popen([*C.system.SELF, "index", "--meaning"], stdin=subprocess.DEVNULL,
                                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if self.teacher and self.teacher.poll() is not None:
                self.teacher, self.thinker.reload = None, True
            if self.news_in and self.mode == "choose" and not self.items() and not self.plan:
                self.news_in, self.mode, self.sel = False, "type", -1       # nothing had matched yet: look again
                self.load()
                self.mode = "choose"                # the person was told that 0 starts a new chat: it still does
                if self.items():
                    self.held = self.items()
                    self.which(self.held)
            if self.news_in and self.mode == "type" and self.sel < 0 and not self.only and not self.plan:
                self.news_in = False
                self.load()
            if self.sure_until and time.monotonic() > self.sure_until:
                self.sure_until, self.dirty = 0, True
            if now - self.live_at > 2:
                live = self.look_live()
                self.dirty |= live != self.live
                self.live, self.live_at = live, now
                self.show_live()
                if not self.demo and not self.plan and self.skip != self.saved_skip():
                    self.skip, self.dirty = self.saved_skip(), True      # switched in another window
                    self.sure_until = 0                                  # so there is nothing left to ask
                if not self.plan and self.copy_on != self.saved_copy():
                    self.copy_on, self.dirty = self.saved_copy(), True
            if self.thinker and self.thinker.got is not self.heard:
                self.heard = self.thinker.got
                if self.mode in ("type", "choose") and self.sel < 0 and not self.plan and self.heard[0] == self.meant():
                    self.think()
                if self.thinker.trouble and not self.note:
                    self.tell(self.thinker.trouble)
                self.dirty = True
            if self.brain:
                self.brain.step(now - last)
                self.lapse_step(now - last)
            last = now
            if self.brain or self.dirty or terminal_size() != self.size:
                self.dirty = False
                self.draw()
            busy = self.brain and (self.lapse is not None or self.brain.energy > 0 or self.brain.left() or self.plan)
            pause = (1 / 30 if busy else 1 / 18 if self.focused else 1 / 4) if self.brain else 0.25
            if keys.buf and keys.paste is None:
                pause = 0.03
            data = board.read(max(0.001, pause - (time.monotonic() - now)))
            if data == b"":
                return
            events = keys.idle() if data is None else keys.feed(data)
            for kind, v in events:
                if not self.key(kind, v):
                    self.plan = None
                    return


_RGB = re.compile(r"\x1b\[38;2;(\d+);(\d+);(\d+)m")


def shade(text):
    """Colours as this terminal can show them: none if the person wants none, fewer on Apple's Terminal."""
    if "NO_COLOR" in os.environ:
        return _RGB.sub("", text)
    if os.environ.get("TERM_PROGRAM") == "Apple_Terminal" and os.environ.get("COLORTERM") not in ("truecolor", "24bit"):
        return _RGB.sub(lambda m: f"\x1b[38;5;{16 + sum(k * round(int(v) / 51) for k, v in zip((36, 6, 1), m.groups()))}m", text)
    return text


def error_screen(plan, code):
    print(shade(f"\n{RED}{C.plain(plan.label)} stopped right away (exit code {code}).{RESET}"))
    print(shade(f"{DIM}Folder: {launch.tilde(plan.cwd)}\nAny message above is from the tool itself. Press Enter to close.{RESET}"))
    try:
        C.system.answer()
    except (EOFError, KeyboardInterrupt):
        pass


def main(text="", window=False, lapse=False, private=False):
    plan = App(text, window, lapse, private).run()
    if not plan:
        return 0
    if not window:
        launch.replace_process(plan)
    label = C.plain(plan.label)
    sys.stdout.write(shade(f"\x1b]2;{label}\x07{DIM}{label}{RESET}\r\n"))
    sys.stdout.flush()
    code, ran = launch.run_in_window(plan)
    if code not in (0, 130, -2) and ran < 15:
        error_screen(plan, code)
    return 0
