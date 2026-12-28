"""Film the real Brain window running its made-up demo, as an MP4 for posting.

    python3 tools/make_video.py out.mp4 [--stills folder]
    python3 tools/make_video.py out.mp4 --short      a short teaser
    python3 tools/make_video.py out.mp4 --mine       your own year, with every name hidden

It drives brainlib's own window code frame by frame and draws what that prints. The captions, camera,
soft glow and key hints are added on top; everything inside the window is the program itself. Needs ffmpeg and Pillow. Only --mine reads your
sessions, and it refuses to save a video
showing any text other than the month and the totals.
"""
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont  # noqa: E402

from brainlib import demo, launch, ui  # noqa: E402

FPS, COLS, ROWS = 30, 76, 42
CELL_W, CELL_H = 14, 27
SIZE = (1080, 1350)
TOP = 190
SHARP = 1.5                       # draw larger than needed, so zooming in stays crisp
BG, TITLE, SOFT = (13, 12, 24), (240, 238, 252), (164, 158, 196)


def font(names, size):
    for n in names:
        got = subprocess.run(["fc-match", "-f", "%{family}|%{file}", n], capture_output=True, text=True).stdout
        if got and n.split(":")[0].lower() in got.split("|")[0].lower():
            return ImageFont.truetype(got.split("|")[1], size)
    raise SystemExit(f"none of these fonts is installed: {names}")


class Camera:
    """A window with a virtual clock, collecting frames instead of printing them."""

    def __init__(self, **k):
        self.frames, self.title, self.part = [], ("", ""), (0, 1)
        self.zoom, self.aim = [1.0, 0.5, 0.35, 0.0], (1.0, 0.5, 0.35, 0.0)
        self.cap, self.cap_left, self.fade = "", 0.0, 1.0
        self.fading = 0
        super().__init__(window=True, **k)
        self.live = self.look_live()

    def paint(self, lines, cursor):
        self.lines, self.cursor = lines, cursor

    def shoot(self, seconds):
        for _ in range(round(seconds * FPS)):
            self.draw()
            show = self.mode not in ("warn", "explore") and not self.plan and self.lapse is None
            self.zoom = [z + (a - z) * 0.075 for z, a in zip(self.zoom, self.aim)]     # ease towards the aim
            self.fade = min(1.0, max(0.0, self.fade + self.fading))
            self.frames.append((self.title, list(self.lines), self.cursor if show else None, tuple(self.zoom),
                                self.fade, (self.cap, min(1.0, self.cap_left * 4)) if self.cap_left > 0 else None, self.part))
            self.cap_left -= 1 / FPS
            self.brain.step(1 / FPS)
            self.lapse_step(1 / FPS)

    def look(self, zoom, x=0.5, y=0.35, alone=True):
        """Move the camera: zoom, and the point of the window (0-1) to centre on. When it moves in on
        the brain, the text below fades away instead of being cut off at the edges."""
        self.aim = (zoom, x, y, 1.0 if alone and zoom > 1 else 0.0)

    def scene(self, number, big, small, reset=None):
        """Fade out, change the words, fade in."""
        self.fading = -0.14
        self.shoot(0.27)
        if reset:
            reset()
        self.title, self.part = (big, small), (number, self.part[1])
        self.zoom, self.aim, self.cap_left = [1.0, 0.5, 0.35, 0.0], (1.0, 0.5, 0.35, 0.0), 0
        self.fading = 0.12
        self.shoot(0.3)

    def clear(self):
        if self.lapse is not None:
            self.end_lapse()
        self.plan, self.hurry, self.via, self.only = None, False, "", ""
        self.stop_exploring()
        self.text, self.cur = "", 0
        self.edited()

    def type(self, text, speed=0.05):
        for ch in text:
            self.key("text", ch)
            self.shoot(speed * (1.6 if ch in " ," else 1))

    def press(self, key, name="", wait=0.5):
        if name:
            self.cap, self.cap_left = name, min(1.5, max(0.8, wait))
        self.key("key", key)
        self.shoot(wait)


class Local:
    """The real local model, looking at the made-up sessions."""

    def __init__(self, sessions):
        from brainlib import meaning
        self.memory, self.got, self.trouble = meaning.Memory.__new__(meaning.Memory), ("", None), ""
        parts = [(s["key"], t) for s in sessions for t in meaning.pieces(s, s["body"])]
        self.memory.rows = [(k, v) for i in range(0, len(parts), 64) for (k, _), v in
                            zip(parts[i:i + 64], meaning.embed([t for _, t in parts[i:i + 64]]))]

    def ask(self, text):
        self.got = text, self.memory.near(text) if len(text) > 3 else []


class Film(Camera, demo.Demo):
    def __init__(self):
        super().__init__()
        try:
            self.thinker = Local(self.sessions)
        except OSError as e:
            print(f"without the search by meaning scene: {e}", file=sys.stderr)

    def check(self, s):
        """The program's own question about a chat of another account; the demo has none otherwise."""
        if s["account"] != "other":
            return super().check(s)
        real = launch.C.tool_bin, launch.os.path.isdir
        launch.C.tool_bin, launch.os.path.isdir = (lambda *_: "claude"), (lambda *_: True)     # its folder is made up
        try:
            c = launch.check(s, {})
            c.go = ""                    # whatever this person chose for their own chats
            return c
        finally:
            launch.C.tool_bin, launch.os.path.isdir = real


class Mine(Camera, ui.App):
    demo = True                     # no refresh, no model: only look at what is indexed


def grow(f, seconds):
    """The time-lapse, played in this many seconds."""
    step, speed = type(f).lapse_step, ui.LAPSE / seconds
    f.lapse_step = lambda dt: step(f, dt * speed)
    f.lapse = 0.0
    f.lapse_step(0)
    f.look(1.06, 0.53, 0.38, alone=False)
    f.shoot(seconds)
    f.shoot(1.2)
    del f.lapse_step


def mine(f):
    f.draw()
    f.title = ("My year with AI coding agents", "every neuron is a project, every line a real connection")
    grow(f, 15)
    f.shoot(1.8)
    allowed = re.compile(r"[A-Z][a-z]+ \d{4}|[\d,]+ projects? +[\d,]+ sessions?(?: +[\d,]+ messages?)?|[━─]+|"
                         r"any key ends the time-lapse")
    for _, lines, *_ in f.frames:                  # nothing but these may appear as text
        for line in lines:
            text = re.sub(r"\x1b\[[\d;]*m|[\u2800-\u28ff]", "", line).strip()
            if text and not allowed.fullmatch(text):
                raise SystemExit("some other text would be visible, so no video was made")


def top(f):
    return f.items()[max(0, f.sel)]["title"]


def find(f, number):
    f.scene(number, "Say what you want to work on", "watch it search, then open the right session", f.clear)
    f.shoot(0.3)
    f.type("password reset emails, make the link expire")
    f.shoot(0.35)
    f.look(1.45, 0.47, 0.3)
    f.shoot(2.5)
    f.look(1.0)
    f.shoot(0.5)
    f.press("enter", "Enter", 1.7)
    assert f.plan and top(f) == "Password reset emails"


def accounts(f, number):
    chat = next(s for s in f.sessions if s["title"] == "Password reset emails")
    chat["tool"], chat["account"] = "claude", "other"
    f.scene(number, "Switched Claude accounts?", "your conversations carry on, nothing to copy and paste", f.clear)
    f.shoot(0.3)
    f.type("password reset emails, now do the template")
    f.shoot(0.9)
    f.press("enter", "Enter", 3.6)
    assert f.mode == "warn" and f.checked.problem == "account"
    f.cap, f.cap_left = "C", 1.4
    f.key("text", "c")
    f.shoot(2.4)
    assert f.plan and "in a copy" in f.plan.label, f.plan
    chat["account"] = ""


def light(f, number):
    f.scene(number, "No GPU needed", "it runs on your own laptop, with no API key and no sign-up", f.clear)
    f.shoot(0.4)
    f.type("slow product search")
    f.shoot(0.4)
    f.look(1.3, 0.5, 0.3)
    f.shoot(2.4)
    assert top(f) == "Slow product search"


def ending(f, number, small="free and open source"):
    f.scene(number, "Brain", small, f.clear)
    f.look(1.3, 0.5, 0.29)
    f.shoot(3.0)
    f.fading = -0.05
    f.shoot(0.7)


def short(f):
    f.part = (0, 3)
    f.draw()
    f.title = ("Every AI coding session you have", "becomes one living brain")
    grow(f, 6)
    find(f, 1)
    ending(f, 2)


def story(f):
    f.part = (0, 10 if f.thinker else 9)
    f.draw()
    f.title = ("Every AI coding session you have", "becomes one living brain")
    grow(f, 8.5)
    find(f, 1)
    n = 2
    if f.thinker:
        f.scene(n, "Forgot what it was called?", "just describe it: a small local model finds the meaning", f.clear)
        f.type("people get kicked out of their account")
        f.shoot(0.9)
        f.look(1.35, 0.62, 0.3)
        f.shoot(1.8)
        assert top(f).startswith(("Login keeps expiring", "Users get logged out")), top(f)
        f.look(1.0)
        f.shoot(1.5)
        n += 1
    f.scene(n, "Red means an agent needs you", "and one key shows where you left off", f.clear)
    f.shoot(0.4)
    f.look(1.6, 0.68, 0.33)
    f.shoot(1.9)
    f.look(1.0)
    f.shoot(0.4)
    f.press("down", "↓", 3.3)
    assert top(f) == "Zero downtime deploys"
    f.scene(n + 1, "Starting something new?", "it remembers when you already solved it", f.clear)
    f.type("new claude in booking-site login session expires", 0.042)
    f.shoot(1.3)
    f.press("down", "↓", 0.4)
    assert f.items()[0]["project"] != "booking-site"
    f.shoot(1.2)
    f.look(1.4, 0.62, 0.33)
    f.shoot(2.1)
    f.look(1.0)
    f.shoot(0.4)
    f.press("enter", "Enter", 1.3)
    f.scene(n + 2, "Switch tools, keep the memory", "Claude Code, Codex and Antigravity hand work to each other", f.clear)
    f.type("password reset emails")
    f.shoot(0.5)
    f.press("tool", "Ctrl + T", 0.4)              # the first press offers a copy
    f.press("tool", "Ctrl + T", 1.7)
    f.press("tool", "Ctrl + T", 1.5)
    accounts(f, n + 3)
    f.scene(n + 4, "Your projects are connected", "walk through them and see why", f.clear)
    f.press("right", "→", 0.3)
    f.brain.pick = "web-shop"
    f.shoot(1.5)
    f.press("right", "→", 1.4)
    f.press("up", "↑", 1.4)
    f.look(1.0)
    f.press("left", "←", 1.4)
    light(f, n + 5)
    ending(f, n + 6, "all your sessions in one place, free and open source")


_cache = {}


def fonts():
    if not _cache:
        sans = ["Inter", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans"]
        _cache.update(mono=font(["JetBrainsMono Nerd Font Mono", "JetBrains Mono", "DejaVu Sans Mono"], round(23 * SHARP)),
                      big=font([f"{n}:bold" for n in sans], 54), small=font(sans, 33),
                      key=font(["JetBrainsMono Nerd Font Mono", "JetBrains Mono", "DejaVu Sans Mono"], 34))
    return _cache


STYLE = re.compile(r"\x1b\[([\d;]*)m|(.)", re.S)
DOTS = ((0, 0, 1), (0, 1, 2), (0, 2, 4), (1, 0, 8), (1, 1, 16), (1, 2, 32), (0, 3, 64), (1, 3, 128))


def picture(frame):
    (big, small), lines, cursor, (zoom, zx, zy, alone), fade, cap, (part, parts) = frame
    f = fonts()
    w, h = round(COLS * CELL_W * SHARP), round(ROWS * CELL_H * SHARP)
    win = Image.new("RGB", (w, h), BG)
    d, cx, cy, mono = ImageDraw.Draw(win), CELL_W * SHARP, CELL_H * SHARP, f["mono"]
    dot = 4.7 * SHARP
    for r, line in enumerate(lines):
        x, y, col = 0.0, r * cy, (226, 226, 238)
        for m in STYLE.finditer(line):
            if m[1] is not None:
                p = m[1].split(";")
                col = tuple(map(int, p[2:5])) if p[0] == "38" and len(p) > 4 else (226, 226, 238)
                continue
            ch, code = m[2], ord(m[2])
            if 0x2800 <= code < 0x2900:
                for dx, dy, bit in DOTS:
                    if (code - 0x2800) & bit:
                        a, b = x + dx * cx / 2 + 1, y + dy * cy / 4 + 1
                        d.ellipse((a, b, a + dot, b + dot), fill=col)
            elif ch != " ":
                d.text((x, y), ch, font=mono, fill=col)
            x += cx * ui.cw(ch)
    if cursor:
        x, y = (cursor[1] - 1) * cx, (cursor[0] - 1) * cy
        d.rectangle((x, y + 2, x + 4, y + cy - 4), fill=(130, 225, 255))
    if alone > 0.01:
        below = (0, round(24 * cy), w, h)
        dim = win.crop(below)
        win.paste(Image.blend(dim, Image.new("RGB", dim.size, BG), min(1.0, alone)), below)
    # the camera: cut out what it looks at, kept inside the window
    room = (SIZE[0], SIZE[1] - TOP - 46)
    fit_w = w / 1.0 * (SIZE[0] / (COLS * CELL_W))                 # width of the view at zoom 1
    vw, vh = fit_w / zoom, fit_w / zoom * room[1] / room[0]
    left = zx * w - vw / 2 if vw < w else (w - vw) / 2
    left = min(max(left, 0), w - vw) if vw < w else left
    up = min(max(zy * h - vh / 2, 0), max(0, h - vh))
    view = Image.new("RGB", room, BG)
    cut = win.transform(room, Image.Transform.EXTENT, (left, up, left + vw, up + vh), Image.Resampling.BICUBIC, fillcolor=BG)
    view.paste(cut)
    soft = view.resize((room[0] // 6, room[1] // 6), Image.Resampling.BILINEAR)
    soft = soft.point(lambda v: max(0, v - 34)).filter(ImageFilter.GaussianBlur(2.4)).resize(room, Image.Resampling.BICUBIC)
    view = ImageChops.add(view, soft.point(lambda v: int(v * 0.75)))
    im = Image.new("RGB", SIZE, BG)
    im.paste(view, (0, TOP))
    d = ImageDraw.Draw(im)
    for text, y, face, col in ((big, 56, f["big"], TITLE), (small, 126, f["small"], SOFT)):
        d.text(((SIZE[0] - d.textlength(text, font=face)) / 2, y), text, font=face, fill=col)
    if fade < 1:
        im = Image.blend(Image.new("RGB", SIZE, BG), im, fade)
        d = ImageDraw.Draw(im)
    for i in range(parts):                                        # which scene this is
        x = SIZE[0] / 2 + (i - (parts - 1) / 2) * 30
        on = i == part
        d.rounded_rectangle((x - (10 if on else 4), 1316, x + (10 if on else 4), 1324), 4, fill=(190, 150, 250) if on else (62, 58, 88))
    if cap:
        text, strength = cap
        tw = d.textlength(text, font=f["key"])
        box = (SIZE[0] - 60 - tw - 56, 1218, SIZE[0] - 60, 1290)
        lid = Image.new("RGB", SIZE, BG)
        lid.paste(im)
        k = ImageDraw.Draw(lid)
        k.rounded_rectangle((box[0], box[1] + 6, box[2], box[3] + 6), 14, fill=(92, 72, 132))
        k.rounded_rectangle(box, 14, fill=(38, 34, 58), outline=(190, 150, 250), width=3)
        k.text((box[0] + 28, box[1] + 14), text, font=f["key"], fill=TITLE)
        im = Image.blend(im, lid, strength)
    return im


def raw(frame):
    return picture(frame).tobytes()


def film():
    os.get_terminal_size = lambda *_: os.terminal_size((COLS, ROWS))
    write, sys.stdout.write = sys.stdout.write, lambda *_: 0       # the window clears the screen on resize
    try:
        if "--mine" in sys.argv:
            f = Mine(private=True)
            mine(f)
        else:
            f = Film()
            (short if "--short" in sys.argv else story)(f)
    finally:
        sys.stdout.write = write
    return f.frames


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "brain-demo.mp4"
    t0, frames = time.time(), film()
    if "--stills" in sys.argv:
        folder = Path(sys.argv[sys.argv.index("--stills") + 1])
        folder.mkdir(parents=True, exist_ok=True)
        marks = [int(len(frames) * k / 12) for k in range(12)]
        for i in marks:
            picture(frames[i]).save(folder / f"{i:05}.png")
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{SIZE[0]}x{SIZE[1]}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "17",
                            "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as ex:
        for data in ex.map(raw, frames, chunksize=12):
            enc.stdin.write(data)
    enc.stdin.close()
    if enc.wait():
        raise SystemExit("ffmpeg failed")
    print(f"{out}: {len(frames) / FPS:.0f} s of video, made in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
