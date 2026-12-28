"""The brain: a dotted side view where every neuron is one of your projects.

What you see, and what it means:
  bigger neuron     you sent more messages in that project
  brighter neuron   you used it recently
  green neuron      it has a session open right now
  red neuron        a session there is waiting for your answer
  teal line         two projects that talk about the same things; cyan sparks run along these
  gold signal       the search: it leaves the stem, visits the runner-up projects,
                    weakest first, and ends at the project of the winning session
  amber neurons     a close call: these projects are still in the running

Drawn with braille characters (2x4 dots per cell). render() returns one styled
string per row, always exactly `cols` cells wide.
"""
import heapq
import math
import random
import zlib
from collections import defaultdict, deque

BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
OUTLINE, FOLD, LINK = (168, 120, 235), (84, 64, 130), (40, 48, 84)
TRAVEL = 2.4                       # seconds for the gold signal to reach its neuron
NODE, PULSE, GOLD = (120, 200, 255), (150, 245, 255), (255, 205, 95)
SPARK = (255, 244, 200)
AMBER, LIVE, NEED = (214, 150, 60), (110, 235, 150), (255, 84, 84)
NERVE = (52, 150, 160)

# (centre x, centre y, radius x, radius y): the front of the brain is on the left.
CEREBRUM = [(-0.12, -0.16, 0.86, 0.62), (0.36, -0.06, 0.60, 0.52), (-0.52, 0.02, 0.46, 0.42),
            (-0.10, 0.34, 0.52, 0.27)]
CEREBELLUM = (0.56, 0.50, 0.33, 0.23)
FOLDS = [  # lines through these points, smoothed
    [(-0.62, 0.20), (-0.36, 0.13), (-0.08, 0.10), (0.20, 0.02), (0.38, -0.10)],
    [(0.02, -0.76), (-0.04, -0.56), (0.04, -0.38), (-0.04, -0.16), (0.0, 0.0)],
    [(-0.46, -0.64), (-0.40, -0.46), (-0.52, -0.30), (-0.44, -0.12)],
    [(-0.80, -0.36), (-0.66, -0.26), (-0.72, -0.08), (-0.62, 0.02)],
    [(0.36, -0.58), (0.28, -0.42), (0.40, -0.28), (0.60, -0.26)],
    [(0.80, -0.30), (0.68, -0.12), (0.76, 0.04), (0.62, 0.14)],
    [(-0.40, 0.42), (-0.16, 0.34), (0.08, 0.36), (0.28, 0.26)],
]


def _in(e, x, y, bumps=0.0):
    dx, dy = (x - e[0]) / e[2], (y - e[1]) / e[3]
    r = math.hypot(dx, dy)
    return r <= 1 + (bumps * math.sin(13 * math.atan2(dy, dx)) if bumps else 0)


def _cerebrum(x, y):
    return any(_in(e, x, y, 0.028) for e in CEREBRUM)


def _stem(x, y):
    return 0.30 <= y <= 0.97 and abs(x - (0.20 + 0.16 * (y - 0.3))) <= 0.105 - 0.045 * (y - 0.3)


def _line(a, b):
    n = max(abs(a[0] - b[0]), abs(a[1] - b[1]), 1)
    return [(round(a[0] + (b[0] - a[0]) * i / n), round(a[1] + (b[1] - a[1]) * i / n)) for i in range(n + 1)]


def _smooth(p, steps=14):
    p = [p[0], *p, p[-1]]
    for i in range(1, len(p) - 2):
        for k in range(steps):
            t = k / steps
            yield tuple(0.5 * (2 * p[i][d] + (p[i + 1][d] - p[i - 1][d]) * t
                               + (2 * p[i - 1][d] - 5 * p[i][d] + 4 * p[i + 1][d] - p[i + 2][d]) * t * t
                               + (3 * p[i][d] - p[i - 1][d] - 3 * p[i + 1][d] + p[i + 2][d]) * t ** 3)
                        for d in (0, 1))
    yield p[-1]


class Brain:
    def __init__(self, cols, rows, seed=7):
        self.cols, self.rows = cols, rows
        self.rng = random.Random(seed)
        self.t = 0.0
        self.energy = 0.0                 # 0 idle .. 1 searching
        self.path, self.path_t, self.target = [], 0.0, None
        self.stops = {}                   # position in path -> project visited there
        self.maybe = []                   # projects in a close call
        self.live = set()                 # projects with an open session
        self.need = set()                 # projects with a session waiting for an answer
        self.pick = None                  # project the person has moved to
        self.nerves = {}                  # (neuron, neuron) -> strength of a real link
        self.kin = defaultdict(list)      # neuron -> neurons it is really linked to
        self.alive = None                 # time-lapse: only these neurons exist yet
        self.born = {}                    # time-lapse: neuron -> seconds since it appeared
        self.names = True                 # show project names
        self.home, self.look = {}, {}     # project -> neuron, neuron -> (size, brightness)
        self.glow = defaultdict(float)
        self.pulses = []
        self._build()

    # -- geometry -------------------------------------------------------------
    def _build(self):
        w, h = self.cols * 2, self.rows * 4
        scale = min((w - 2) / 2.04, (h - 2) / 1.80)
        ox, oy = w / 2 + 0.0 * scale, h / 2 - 0.09 * scale
        self._dot = lambda x, y: (round(ox + x * scale), round(oy + y * scale))
        layer = {}

        def region(x, y):
            if _cerebrum(x, y):
                return 1
            if _in(CEREBELLUM, x, y, 0.03):
                return 2
            return 3 if _stem(x, y) else 0

        grid = [[region((i - ox) / scale, (j - oy) / scale) for i in range(w)] for j in range(h)]
        for j in range(h):
            for i in range(w):
                here = grid[j][i]
                around = [grid[y][x] if 0 <= x < w and 0 <= y < h else 0
                          for x, y in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1))]
                if here and any(a == 0 or a > here for a in around):
                    layer[i, j] = (3, OUTLINE)
                elif here == 2 and j % 3 == 0:
                    layer[i, j] = (1, FOLD)
        for f in FOLDS:
            pts = [self._dot(*p) for p in _smooth(f)]
            for a, b in zip(pts, pts[1:]):
                for d in _line(a, b):
                    layer.setdefault(d, (2, FOLD))
        # neurons: spread out, inside, and away from the edge
        pts, tries = [], 0
        want = max(14, min(68, self.cols * self.rows // 20))
        gap = 1.08 / math.sqrt(want)
        while len(pts) < want and tries < 6000:
            tries += 1
            x, y = self.rng.uniform(-0.95, 0.95), self.rng.uniform(-0.75, 0.7)
            inside = all(_cerebrum(x + a, y + b) for a, b in ((.07, 0), (-.07, 0), (0, .07), (0, -.07)))
            if (inside or _in(CEREBELLUM, x, y)) and all(math.dist((x, y), p) > gap for p in pts):
                pts.append((x, y))
        pts.append((0.29, 0.82))          # the stem: every thought enters here
        self.root = len(pts) - 1
        self.nodes = [self._dot(*p) for p in pts]
        links = set()
        for i, p in enumerate(pts):
            near = sorted((k for k in range(len(pts)) if k != i), key=lambda k: math.dist(p, pts[k]))
            links.update((min(i, k), max(i, k)) for k in near[:3])
        self._connect(pts, links)
        self.links = {}
        self.near = defaultdict(list)
        for a, b in links:
            dots = _line(self.nodes[a], self.nodes[b])
            self.links[a, b], self.links[b, a] = dots, dots[::-1]
            self.near[a].append(b)
            self.near[b].append(a)
            for d in dots[::3]:
                layer.setdefault(d, (0, LINK))
        self.tissue, self.layer = dict(self.links), layer
        self._compose()

    def _compose(self):
        w, h, layer, cells = self.cols * 2, self.rows * 4, dict(self.layer), {}
        # at rest only the strongest links show; moving to a project shows all of its own
        shown = [x for x in self.nerves.items() if self.alive is None or self.alive.issuperset(x[0])]
        for (a, b), strength in sorted(shown, key=lambda x: -x[1])[:max(8, min(30, len(self.home) * 2 // 3))]:
            k = 0.35 + 0.45 * strength
            for d in self.links[a, b]:
                if layer.get(d, (0,))[0] < 3:
                    layer[d] = (2.5, tuple(int(v * k) for v in NERVE))
        for (i, j), (rank, col) in layer.items():
            if 0 <= i < w and 0 <= j < h:
                c = cells.setdefault((j // 4, i // 2), [0, -1, None])
                c[0] |= BITS[j % 4][i % 2]
                if rank > c[1]:
                    c[1], c[2] = rank, col
        self.cells = cells

    @staticmethod
    def _connect(pts, links):
        """Add the shortest links needed so every neuron can be reached."""
        group = list(range(len(pts)))

        def find(i):
            while group[i] != i:
                i = group[i]
            return i
        for a, b in links:
            group[find(a)] = find(b)
        for d, a, b in sorted((math.dist(pts[a], pts[b]), a, b)
                              for a in range(len(pts)) for b in range(a)):
            if find(a) != find(b):
                group[find(a)] = find(b)
                links.add((b, a))

    # -- behaviour ------------------------------------------------------------
    def poke(self):
        """The person typed something."""
        self.energy = 1.0

    def know(self, projects, links=()):
        """Give each project its own neuron. `projects`: (name, messages, days since use), oldest first.
        `links`: (project, project, strength, ...) for projects that are really related.

        Older projects choose first, so a new project never moves the others. If there are more
        projects than neurons, the ones with the fewest messages go without.
        """
        dist = self._walk(self.root)[1]
        slots = [n for n in range(self.root) if dist[n] > 1] or list(range(self.root))
        free = set(slots)
        if len(projects) > len(slots):
            keep = set(sorted(projects, key=lambda p: (-p[1], p[2]))[:len(slots)])
            projects = [p for p in projects if p in keep]
        self.home, self.look = {}, {}
        for name, messages, days in projects:
            at = zlib.crc32(name.encode()) % len(slots)
            while slots[at] not in free:
                at = (at + 1) % len(slots)
            n = slots[at]
            free.discard(n)
            self.home[name] = n
            size = 0 if messages < 15 else 1 if messages < 150 else 2
            light = 0.35 + 0.6 * math.exp(-days / 14)
            self.look[n] = size, light
        self.links, self.nerves, self.kin = dict(self.tissue), {}, defaultdict(list)
        self.target, self.path, self.stops, self.path_t = None, [], {}, 0.0     # the old way may be gone
        top = max((x[2] for x in links), default=1)
        for x in links:
            a, b = self.home.get(x[0]), self.home.get(x[1])
            if a is None or b is None or a == b or (min(a, b), max(a, b)) in self.nerves:
                continue
            a, b = min(a, b), max(a, b)
            self.nerves[a, b] = x[2] / top
            dots = self._bow(self.nodes[a], self.nodes[b])
            self.links[a, b], self.links[b, a] = dots, dots[::-1]
            self.kin[a].append(b)
            self.kin[b].append(a)
        self.pulses = []
        self._compose()

    @staticmethod
    def _bow(a, b):
        """A gently curved line, bent towards the middle of the brain's upper half."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        side = 0.16 if dx > 0 else -0.16
        mid = ((a[0] + b[0]) / 2 + dy * side, (a[1] + b[1]) / 2 - dx * side)
        out, n = [], max(4, int(math.hypot(dx, dy) / 3))
        pts = [tuple(round((1 - t) ** 2 * a[i] + 2 * t * (1 - t) * mid[i] + t * t * b[i]) for i in (0, 1))
               for t in (k / n for k in range(n + 1))]
        for p, q in zip(pts, pts[1:]):
            out += _line(p, q)[:-1]
        return out + [b]

    def past(self, then):
        """Time-lapse: show the brain as it was. `then`: project -> (messages, days since use).
        None goes back to today."""
        if then is None:
            self.alive, self.born = None, {}
            return self._compose()
        now = set()
        for p, (messages, days) in then.items():
            n = self.home.get(p)
            if n is None:
                continue
            now.add(n)
            self.look[n] = (0 if messages < 15 else 1 if messages < 150 else 2), 0.3 + 0.7 * math.exp(-days / 12)
            if self.alive is not None and n not in self.alive:
                self.born[n] = 0.0
        if now != self.alive:
            self.alive = now
            self.pulses = [x for x in self.pulses if x[0] in now and x[1] in now]
            self._compose()

    def move(self, direction):
        """Step from the picked project to the nearest one in a direction. Returns its name."""
        if not self.home:
            return None
        if self.pick not in self.home:
            self.pick = max(self.home, key=lambda p: self.look[self.home[p]][1])
            return self.pick
        ux, uy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[direction]
        here, options = self.nodes[self.home[self.pick]], []
        for p, n in self.home.items():
            dx, dy = self.nodes[n][0] - here[0], self.nodes[n][1] - here[1]
            ahead, off = dx * ux + dy * uy, abs(dx * uy) + abs(dy * ux)
            if ahead > 0:                       # within 45 degrees first, then anything that way
                options.append((off > ahead, math.hypot(dx, dy), p))
        if options:
            self.pick = min(options)[2]
        return self.pick

    def _route(self, start, goal):
        """The way from neuron to neuron, following real links where they help."""
        best, back, queue = {start: 0}, {}, [(0, start)]
        while queue:
            d, n = heapq.heappop(queue)
            if n == goal:
                break
            if d > best[n]:
                continue
            for m in {*self.near[n], *self.kin[n]}:
                key = (min(n, m), max(n, m))
                cost = d + len(self.links[n, m]) * (0.45 if key in self.nerves else 1)
                if cost < best.get(m, 1e9):
                    best[m], back[m] = cost, n
                    heapq.heappush(queue, (cost, m))
        leg = [goal]
        while leg[-1] != start:
            leg.append(back[leg[-1]])
        return leg[::-1]

    def _walk(self, start):
        back, dist, todo = {start: None}, {start: 0}, deque([start])
        while todo:
            n = todo.popleft()
            for m in self.near[n]:
                if m not in back:
                    back[m], dist[m] = n, dist[n] + 1
                    todo.append(m)
        return back, dist

    def focus(self, visits, maybe=()):
        """Send the gold signal through these projects, in order; the last one is the answer.

        Asking for the same trip again lets it carry on. No visits: no signal.
        """
        self.maybe = [p for p in maybe if p in self.home]
        visits = tuple(dict.fromkeys(p for p in visits if p in self.home))
        if visits == self.target:
            return
        self.target, self.path, self.stops, self.path_t = visits, [], {}, 0.0
        if not visits:
            return
        self.path = [self.root]
        for p in visits:
            self.path += self._route(self.path[-1], self.home[p])[1:]
            self.stops[len(self.path) - 1] = p

    def _roads(self):
        """Where sparks may run: along real links, once there are any."""
        if not self.nerves:
            return self.near
        if self.alive is None:
            return self.kin
        return {a: [b for b in bs if b in self.alive] for a, bs in self.kin.items() if a in self.alive}

    def left(self):
        """Seconds until the gold signal arrives."""
        return max(0.0, TRAVEL - self.path_t) if self.path else 0.0

    def step(self, dt):
        dt = min(dt, 0.1)
        self.t += dt
        self.energy = max(0.0, self.energy - dt * 0.8)
        self.path_t += dt
        self.born = {n: t + dt for n, t in self.born.items() if t < 1.3}
        for n in list(self.glow):
            self.glow[n] -= dt * 2.2
            if self.glow[n] <= 0:
                del self.glow[n]
        want = 5 + int(26 * self.energy)
        if len(self.pulses) < want and self.rng.random() < dt * (8 + 90 * self.energy):
            roads = self._roads()
            starts = [n for n in roads if roads[n]]
            if starts:
                a = self.rng.choice(starts)
                self.pulses.append([a, self.rng.choice(roads[a]), 0.0, self.rng.randint(1, 4)])
                self.glow[a] = 1.0
        speed = 26 + 60 * self.energy
        alive = []
        for p in self.pulses:
            p[2] += dt * speed
            if p[2] >= len(self.links[p[0], p[1]]) - 1:
                self.glow[p[1]] = 1.0
                p[3] -= 1
                onward = [n for n in self._roads().get(p[1], ()) if n != p[0]]
                if p[3] <= 0 or not onward:
                    continue
                p[0], p[1], p[2] = p[1], self.rng.choice(onward), 0.0
            alive.append(p)
        self.pulses = alive

    def render(self):
        hot = {}                              # cell -> [bits, strength, colour]

        def light(dot, strength, col):
            i, j = dot
            if 0 <= i < self.cols * 2 and 0 <= j < self.rows * 4:
                c = hot.setdefault((j // 4, i // 2), [0, 0.0, col])
                c[0] |= BITS[j % 4][i % 2]
                if strength > c[1]:
                    c[1], c[2] = strength, col

        def ball(x, y, r2, strength, col):
            for dx in range(-3, 4):
                for dy in range(-3, 4):
                    if dx * dx + dy * dy <= r2:
                        light((x + dx, y + dy), strength, col)

        labels = []                           # (neuron, text, colour), most important first
        today = self.alive is None
        open_now = {self.home[p] for p in self.live if p in self.home and today}
        waiting = {self.home[p]: p for p in self.need if p in self.home and today}
        chosen = self.home.get(self.pick)
        if chosen is not None:
            labels.append((chosen, self.pick, GOLD))
            for m in self.kin[chosen]:
                for d in self.links[chosen, m]:
                    light(d, 0.95, SPARK)
                who = next((p for p, n in self.home.items() if n == m), "")
                labels.append((m, who, NODE))
        labels += [(n, p, NEED) for n, p in waiting.items() if p != self.pick]
        for n, (x, y) in enumerate(self.nodes):
            g = self.glow.get(n, 0.0)
            size, bright = self.look.get(n, (0, 0.25))
            if self.alive is not None:
                if n not in self.alive:
                    continue
                if n in self.born:                    # just appeared: a ring that spreads and fades
                    b = self.born[n]
                    ball(x, y, 9 * max(0.0, 1 - b) + 1, 1.9, SPARK if b < 0.4 else GOLD)
                    labels.append((n, next((p for p, m in self.home.items() if m == n), ""), GOLD))
                    continue
            if n == chosen:
                ball(x, y, 6 + 2 * math.sin(self.t * 5), 1.8, GOLD)
            elif n in waiting:
                ball(x, y, 5 + 4 * math.sin(self.t * 5), 1.55, NEED)
            elif n in open_now:
                ball(x, y, max(1, size), 0.75 + 0.2 * math.sin(self.t * 2.5 + n), LIVE)
            else:
                ball(x, y, size, bright + (1 - bright) * g, NODE)
            if g > 0.35:
                for d in ((1, 0), (0, 1), (1, 1), (-1, 0), (0, -1)):
                    light((x + d[0], y + d[1]), 0.4 + 0.6 * g, PULSE)
        for a, b, pos, _ in self.pulses:
            dots = self.links[a, b]
            for k in range(6):
                i = int(pos) - k
                if 0 <= i < len(dots):
                    light(dots[i], 1.0 - k * 0.14, PULSE)
        if self.path:
            trail, joints = [], []
            for i, (a, b) in enumerate(zip(self.path, self.path[1:])):
                joints.append((len(trail), a, self.stops.get(i)))
                trail += self.links[a, b]
            u = min(1.0, self.path_t / TRAVEL)
            head = u * u * (3 - 2 * u) * (len(trail) - 1)        # eases in and out
            for k in range(int(head) + 1):
                fresh = math.exp(-(head - k) / 9)                 # bright near the head
                light(trail[k], 1.1 + 0.5 * fresh, tuple(
                    int(v * (0.72 + 0.10 * math.sin(self.t * 5 - k * 0.25) * (1 - fresh) + 0.28 * fresh)) for v in GOLD))
            for at, n, project in joints:
                if project and at <= head:                        # a runner-up, looked at and left
                    ball(*self.nodes[n], 4, 1.7, AMBER)
                    labels.append((n, project, AMBER))
            if u < 1:
                ball(*trail[int(head)], 4, 1.9, SPARK)
            else:                                                 # arrived: burst, then a slow heartbeat
                since = self.path_t - TRAVEL
                beat = 0.5 + 0.5 * math.sin(since * 4)
                ball(*self.nodes[self.path[-1]], 9 if since < 0.35 else 5 + 3 * beat, 1.9,
                     SPARK if since < 0.35 else GOLD)
                labels.insert(0, (self.path[-1], self.target[-1], GOLD))
        for p in self.maybe:
            ball(*self.nodes[self.home[p]], 5 + 3 * math.sin(self.t * 4), 1.6, AMBER)
            labels.append((self.home[p], p, AMBER))
        names = self._place(labels)
        rows = []
        for r in range(self.rows):
            out, last = [], None
            for c in range(self.cols):
                if (r, c) in names:
                    ch, col = names[r, c]
                    if col != last:
                        out.append("\x1b[38;2;%d;%d;%dm" % col)
                        last = col
                    out.append(ch)
                    continue
                base, top = self.cells.get((r, c)), hot.get((r, c))
                if not base and not top:
                    out.append(" ")
                    continue
                bits = (base[0] if base else 0) | (top[0] if top else 0)
                if top:
                    k, col = min(1.0, top[1]), top[2]
                else:
                    wave = math.sin(self.t * 1.7 - 0.16 * math.hypot(c - self.cols / 2, 2 * (r - self.rows / 2)))
                    k, col = 0.78 + 0.22 * wave, base[2]
                key = tuple(int(v * k) & ~7 for v in col)
                if key != last:
                    out.append("\x1b[38;2;%d;%d;%dm" % key)
                    last = key
                out.append(chr(0x2800 + bits))
            rows.append("".join(out) + "\x1b[39m")
        return rows

    def _place(self, labels):
        """Write project names beside their neurons, skipping any that would overlap."""
        names = {}
        for n, text, col in labels if self.names else ():
            text = "".join(ch if ch.isascii() and ch.isprintable() else "?" for ch in text)[:18]
            x, y = self.nodes[n][0] // 2, self.nodes[n][1] // 4
            for r, c in ((y, x + 3), (y, x - 2 - len(text)), (y - 1, x + 2), (y + 1, x + 2),
                         (y - 1, x - 1 - len(text)), (y + 1, x - 1 - len(text))):
                spots = [(r, c + i) for i in range(-1, len(text) + 1)]
                if 0 <= r < self.rows and c >= 1 and c + len(text) < self.cols and not any(k in names for k in spots):
                    names.update({k: (ch, col) for k, ch in zip(spots, f" {text} ")})
                    break
        return names
