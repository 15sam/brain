"""Turn what was typed into: which session, and what to say to it."""
import math
import os
import re
import time
import unicodedata
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field

from . import common as C

# "let's continue the water shader" names a session as well
GOING = re.compile(r"^\s*(?:let'?s|let us|i want to|i wanna|i'd like to|can we|we should)\s+(?:continue|resume|open|go (?:back )?to|"
                   r"get back to|work on)\b|"
                   r"^\s*(?:(?:please|pls|plz|now|could you|can you|would you|can u|could u)\s+)+(?:continue|resume|open|show me|"
                   r"find (?:me )?(?:the|my|our|that)|go (?:back )?to)\b", re.I)
# "Good morning," and the like say nothing about which session is meant.
GREETING = re.compile(r"\s*(?:good (?:morning|afternoon|evening|day)|hi|hey|hello|dear|thanks|thank you|thx|sorry|excuse me|ok|okay|yo)"
                      r"(?:\s+(?:claude|codex|brain|there|again|all|team|everyone|so much|a lot|very much|"
                      r"for\s+(?:(?:the|your|all)\s+)*(?:inconvenience|delay|trouble|wait|help|patience|support|time|that|this|it|everything)))*"
                      r"\s*[,;:.!?\n-]+\s*(?=\S)", re.I)
NAV = set("open resume continue goto go show find switch load start back".split())
ACT = ("check|fix|run|add|make|tell|test|update|write|create|build|remove|delete|change|give|explain|"
       "start|do|see|look|list|finish|review|try|rerun|improve|generate|deploy|send|use|set|show|verify|"
       "implement|debug|move|handle|include|allow|increase|decrease|reduce|convert|enable|disable|clean|rename|"
       "refactor|replace|upgrade|install|merge|split|translate|summari[sz]e|optimi[sz]e|simplify|copy|undo|revert|"
       "commit|push|publish|connect|integrate|prepare|restart|stop|keep|continue|let|let's|lets|turn|put|save|"
       "load|store|hide|rewrite|migrate|resize|download|upload|plot|train|investigate|polish|import|export|reset|"
       "rebuild|redo|reorder|sort|ask|parse|validate|encrypt|notify|restore|"
       "apply|adjust|extend|ensure|don't|dont|get|find|compare|measure|draw|document|explore|say")
SPLIT = re.compile(r"\s{0,3}(?:[,;\n—]|\.\s|:\s|[?!]+\s|\s[-–]+\s|\s(?:and\s+)?then\s|\s(?:and\s+)?(?:please|pls|plz)\s+(?=(?:%s)\b|open\s+\S)|"
                   r"\sand\s+(?=(?:%s|open)(?:\s+\S|[,;.]\s)))\s*" % (ACT, ACT), re.I)
# "load balancer", "change log": these verbs are nouns just as often
NAMES_TOO = re.compile(r"^\W*(?:upload|download|reset|sort|train|plot|restore|parse|format|rebuild|redo|hide|draw|link|load|change|review|test|build|update|copy|document|store|set|show|look|list|push|commit|stop|start|run|"
                       r"use|draw|measure|deploy|finish|report|split|merge|import|export|design|plan|backup|release)\W+(?!it\b|this\b|that\b|"
                       r"them\b|the\b|a\b|an\b|all\b|my\b)\w+\W*$", re.I)


def certain(message):
    """Is this surely something to say, and not the next item of a list?"""
    return bool(ASKS.search(message)) and not NAMES_TOO.match(message)


DOES = re.compile(r"^\s*(?:please\s+|pls\s+|can (?:yo)?u\s+)?(?:%s)\b" % ACT, re.I)
# How a real instruction or question starts, as opposed to the second item of a list. Anything
# else is not dropped: Brain shows it and asks whether to say it.
ASKS = re.compile(r"^\W*(?:(?:please|pls|plz|now|then|also|and|next|just)\s+)*(?:can|could|would|should|what|why|how|when|"
                  r"where|which|who|is|are|does|did|you|u|i|we|it|go|%s)\b\W+\w|"
                  r"^\W*(?:continue|go on|go|proceed|retry|rerun|finish|commit|push|undo|revert|yes|no|ok|okay|stop|thanks)\W*$|"
                  # somewhere in it: a word that sentences have and lists of things do not
                  r"\b(?:is|are|was|were|isn't|aren't|there's|it's|it|doesn't|don't|didn't|can't|won't|not|has|have|needs?|should|"
                  r"must|still|again|fails?|failing|failed|broken|breaks|crashes|i|i'm|we|you|because|instead)\b" % ACT, re.I)
NEW = re.compile(r"^\s*(?:(?:please\s+)?(?:start|open|begin|create|make)\s+(?:me\s+)?a\s+)?new\s+(claude|agy|antigravity|codex|(?:session|chat)(?=\s*$|\s*[:,-]|\s+(?:in|about|on|for|to)\b))\b[\s:,-]*(.*)$", re.I | re.S)
# "new fix my mic", "new in web-shop ...": also a new chat. "new customer page" stays a search.
NEW_BARE = re.compile(r"^\s*new[\s:,-]+((?:in\s+\S|(?:%s)\s+\S).*)$" % ACT, re.I | re.S)
TOOL_AT = re.compile(r"\b(?:in|on|from|using|with|my)\s+(?:the\s+)?(agy|antigravity|claude|codex)\b(?!\s+(?:code|api|md|sdk))", re.I)
TOOL_EDGE = re.compile(r"^\s*(agy|antigravity|claude|codex)\b(?!\.)|\b(agy|antigravity|claude|codex)\s*$", re.I)
DAY = 86400
LEADING = NAV | {"please", "pls", "plz", "to", "the", "now"}
COURTESY = {C.stem(w) for w in "thanks thank thx sorry dear morning evening".split()}
FILLER = set("a an the of to in on at for with and my our please pls".split())


@dataclass
class Query:
    text: str
    where: str = ""
    message: str = ""                 # what would be sent; "" means just open
    words: list = field(default_factory=list)
    extra: list = field(default_factory=list)
    parts: dict = field(default_factory=dict)      # "webshop" -> ["web", "shop"], when typed as WebShop
    tool: str = ""          # only this tool
    likes: str = ""         # rather this tool, but the word may also just be part of the title
    named: bool = False     # it began with the full title of a session
    sure: bool = True       # is it certain which part is the message?
    since: float = 0
    until: float = 0


def learnable(q):
    """The words worth remembering with a pick, without anything that looks like a secret."""
    safe = set(C.tokens(C.redact(q.where)))
    return [w for w in q.words if w in safe]


def _tool(name):
    return "agy" if name.lower() == "antigravity" else name.lower()


def _dates(text, now):
    lt = time.localtime(now)
    midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    t = text.lower()
    m = re.search(r"\b(\d{1,3})\s+(day|week|month)s?\s+ago\b", t)
    if m:
        n = int(m[1]) * {"day": 1, "week": 7, "month": 30}[m[2]]
        slack = {"day": 0, "week": 3, "month": 12}[m[2]]
        return m[0], midnight - (n + slack) * DAY, midnight - (n - slack - 1) * DAY
    for pat, a, b in ((r"\btoday\b", 0, -1), (r"\byesterday\b", 1, 0), (r"\bthis week\b", 6, -1),
                      (r"\blast week\b", 13, -1), (r"\blast month\b", 60, -1)):
        m = re.search(pat, t)
        if m:
            return m[0], midnight - a * DAY, midnight - b * DAY
    return "", 0, 0


def _name_words(q, look):
    """The words that say which session is meant."""
    q.parts = {}
    q.words = list(dict.fromkeys(C.tokens(look)))
    for name in C._INNER.findall(look):
        parts = [t for t in C.tokens(name) if t != C.stem(name.lower())]
        if C.stem(name.lower()) in q.words:
            q.parts[C.stem(name.lower())] = parts
            alone = C.tokens(look.replace(name, " "))
            q.words = [w for w in q.words if w not in parts or w in alone]


LONGEST = 4000        # characters looked at to find the session; the message itself is kept whole


def parse(text, now=None):
    q = Query(text=text)
    body = text.strip()
    if len(body) > LONGEST:
        q = parse(body[:LONGEST], now)
        cut = body.find(q.message) if q.message else -1
        q.message, q.text = (body[cut:] if cut >= 0 else ""), text
        return q
    hello = GREETING.match(body)
    if hello:
        return parse(body[hello.end():], now)
    parts = SPLIT.split(body, maxsplit=1)
    where, rest = parts[0].strip(), (parts[1] if len(parts) > 1 else "")
    if rest and not C.tokens(where) and not TOOL_AT.search(where):
        where, rest = body, ""        # "hey, open the bakery one": the first part names nothing
        first = re.sub(r"^\W*\w+\W+", "", body).split()
        nav = bool(first) and first[0].lower() in NAV or bool(GOING.match(body))
        q.message = "" if nav else body
        q.sure = False
    elif rest:
        q.message = rest.strip()
        q.sure = certain(q.message)
    else:
        # "fix the login in web shop" is an instruction; "web shop login" only names a session.
        first = body.split()[:1]
        nav = bool(first) and first[0].lower() in NAV or bool(GOING.match(body))
        q.message = body if DOES.match(body) and not nav else ""
        q.sure = False                    # it may also be new work, or the name of a session
    q.where = where
    phrase, q.since, q.until = _dates(where, now or time.time())
    look = re.sub(re.escape(phrase), " ", where, flags=re.I) if phrase else where
    m = TOOL_AT.search(look)
    edge = None if m else TOOL_EDGE.search(look)
    if m:
        q.tool = _tool(next(g for g in m.groups() if g))
        look = look[:m.start()] + " " + look[m.end():]
    elif edge:
        word = next(g for g in edge.groups() if g)
        look = look[:edge.start()] + " " + look[edge.end():]
        if C.tokens(look):
            q.likes = _tool(word)
            rest = f"{rest} {word}"
        else:
            q.tool = _tool(word)
    _name_words(q, look)
    q.extra = [t for t in dict.fromkeys(C.tokens(rest)) if t not in q.words]
    return q


def _parts(text):
    """[(word, where it ends)]. The signs of C++ and C# belong to the word, spelled as C.symbols() does."""
    out = []
    for m in C._WORD.finditer(text):
        w, end = C.nick_words(m[0]), m.end()
        if w == "c" and text.startswith("++", end):
            w, end = "cpp", end + 2
        elif w in ("c", "f", "j") and text.startswith("#", end):
            w, end = w + "sharp", end + 1
        out.append((w, end))
    return out


def _words(text):
    return [w for w, _ in _parts(text)]


MARK = re.compile(r"[,;:\n—]|[.?!]\s|\s[-–]+\s")


def _marks(text, parts):
    """After which of these words is there a comma, a colon and so on?"""
    ends = [end for _, end in parts] + [len(text)]
    return {n for n, (end, after) in enumerate(zip(ends, ends[1:])) if MARK.search(text[end:after])}


def _telling(text):
    return {C.stem(w) for w in _words(text[:LONGEST]) if w not in FILLER}


def within(text, name):
    """Is every telling word of the text also in this name, give or take a letter?"""
    said, name = _telling(text), _telling(name)
    return bool(said) and all(w in name or len(w) >= 4 and any(close(w, n, 1) or n.startswith(w) for n in name) for w in said)


def say(q, s, nick=""):
    """What to say to this very session: (message, is that certain)."""
    message, sure = _say(q, s, nick)
    if message and sure and not q.named:
        # "merge main and fix conflicts" may be the title, remembered not quite right, and so may
        # "crypto dash: fix memory leak". In "dash login, fix the redirect" the chat was named already.
        cut = SPLIT.match(q.text.strip()[len(q.where):])
        mark = cut and re.search(r"[^\w\s]|\n", cut[0])
        for name in s.get("names") or [s["title"]]:
            own, where = _telling(name) - _telling(s["project"]), _telling(q.where) - LEADING
            if within(message, name) and not (mark and where & own and where <= own | _telling(s["project"])):
                sure = False
            # "Plan, violins and lamps" when it is called "Plan, violins and chairs"
            begin = [w for w in _words(q.where) if w not in LEADING]
            if begin and _words(name)[:len(begin)] == begin:
                said = _telling(SPLIT.split(message, maxsplit=1)[0])
                same = said & _telling(" ".join(_words(name)[len(begin):]))
                if len(same) * 2 >= len(said) and any(not DOES.match(w) for w in same):
                    sure = False
    return message, sure


def _say(q, s, nick):
    """say(), as far as the way it was typed tells.

    What the person typed after a comma, a colon and so on is the message, word for word. Only two
    things are not a message: the session's own title, even when it contains such a separator
    ("Payments: fix refunds"), and a plain name that looks like an instruction ("review bot").
    """
    text, names = q.text.strip(), s.get("names") or [s["title"]]
    if not q.message:
        rest = after_name(text, _words(nick), True) if nick and not q.named else ""
        return rest or "", not rest or certain(rest)        # "c, go on": a nickname too short to be a word
    if q.named:
        return q.message, q.sure                        # the title was taken off already
    named = set(_words(f"{' '.join(names)} {s['project']} {nick}"))
    does = DOES.match(q.where)
    if does and q.message != text and not GOING.match(text) and not _telling(does[0]) - LEADING <= {C.stem(w) for w in named} | LEADING:
        return text, False                              # "fix the footer, then deploy it": both are to be done
    if q.message == text:                               # no separator: an instruction, or just the name?
        typed = {w for w in _words(text) if w not in FILLER}
        for name in (*names, nick):
            whole = {w for w in _words(name) if w not in FILLER}
            if whole and whole <= typed <= named:
                return "", True
        return q.message, False
    for name in (*names, nick):
        rest = after_name(text, _words(name), name == nick)
        if rest is not None and len(rest) < len(q.message):     # the separator was inside the name
            return rest, not rest or certain(rest)
    piece, *more = SPLIT.split(q.message, maxsplit=1)
    joined = re.match(r"\s+and\s", text[len(q.where):], re.I)
    if more and joined and any(f" and {' '.join(_words(piece))} " in f"{' '.join(_words(n))} " for n in names):
        return more[0].strip(), certain(more[0])        # "search and sort, make it faster": it is called "Search and sort lists"
    return q.message, q.sure


def after_name(text, name, nick=False):
    """What follows `name` (a list of words) at the start of the text: "" if nothing does, None if the
    text does not start with it. "Open", "please" and greetings may come before it."""
    if not name:
        return None
    hello = GREETING.match(text)
    for start in (text, text[hello.end():] if hello else ""):
        parts = _parts(start[:LONGEST])
        for skip in range(5):
            if skip and (len(parts) < skip or parts[skip - 1][0] not in LEADING):
                break
            words = [w for w, _ in parts[skip:skip + len(name)]]
            if nick:                                        # nicknames are kept without signs
                words = [{"cpp": "c", "csharp": "c", "fsharp": "f", "jsharp": "j"}.get(w, w) if w != n else w for w, n in zip(words, name)]
            if words == name:
                return _rest(start, parts[skip + len(name) - 1][1])
    return None


def _rest(text, end):
    """What is said after a name that ends here: "" for nothing, None if the name just goes on."""
    rest = text[end:]
    if not C._WORD.search(rest) and not any(unicodedata.category(c) == "So" for c in rest):
        return ""                                           # only signs left: "?", ")", but not an emoji
    sep = SPLIT.match(rest) or SPLIT.match(re.sub(r"^[^\w\s,;:]+", "", rest))      # the name may end in ")" or "?"
    return re.sub(r"^(?:[,;:]\s+)+", "", sep.string[sep.end():].strip()) if sep and sep.end() else None

def parse_new(text):
    """'new agy fix my terminal' -> (tool, topic), else None."""
    m = NEW.match(text)
    if not m:
        bare = NEW_BARE.match(text)
        return ("", bare[1].strip()) if bare else None
    t, topic = m[1].lower(), m[2].strip()
    if t in ("session", "chat"):
        return "", re.sub(r"^about\s+(?=\S)", "", topic, flags=re.I)
    return _tool(t), topic


def close(a, b, limit):
    """True if a and b are within `limit` single-letter edits (swaps count as one)."""
    if abs(len(a) - len(b)) > limit:
        return False
    before, prev = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            v = min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y))
            if before and j > 1 and x == b[j - 2] and a[i - 2] == y:
                v = min(v, before[j - 2] + 1)
            cur.append(v)
        if min(cur) > limit:
            return False
        before, prev = prev, cur
    return prev[-1] <= limit


@dataclass
class Hit:
    s: dict
    score: float
    cover: float          # share of the naming words this session matches
    strong: float         # share matched by its title or folder
    nick: str = ""
    plain: float = 0.0    # the score without what was learned from a single earlier pick
    raw: float = 0.0      # the score without anything learned
    picked: float = 0.0   # when the person last picked it for these words
    felt: bool = False    # found by meaning, not by words


@dataclass
class Result:
    q: Query
    hits: list
    verdict: str          # "clear", "close", "weak" or "none"


class Engine:
    def __init__(self, sessions, nicks=None, picks=None, nick_times=None, show_all=False, now=None):
        self.now = now or time.time()
        self.docs = [s for s in sessions if show_all or not s["hidden"]]
        self.by_key = {s["key"]: s for s in sessions}
        self._follow_continuations()
        when = nick_times or {}
        named = {n: self.latest(k, when.get(n, 0)) for n, k in (nicks or {}).items()}
        self.nicks = {n: k for n, k in named.items() if k in self.by_key}
        self.lost = [n for n in named if n not in self.nicks]           # named chats that no longer exist
        self.picks = [(words, k, at) for words, k, at in
                      ((words, self.latest(k, at), at) for words, k, at in picks or []) if k in self.by_key]
        self.post = defaultdict(list)
        for i, s in enumerate(self.docs):
            for t, (w, strong) in self.terms_of(s).items():
                self.post[t].append((i, w, strong))
        self.vocab = sorted(self.post)
        self.places = defaultdict(set)                  # a word -> the projects with it in their name
        for p in {s["project"] for s in self.docs} - {"home", "?"}:
            for w in C.tokens(p):
                self.places[w].add(p)
        self.titles = defaultdict(list)                 # the words of a title -> how it is written
        for s in self.docs:
            for name in s["names"]:
                self.titles[tuple(_words(name))].append(name)
        self.titles.pop((), None)
        self.longest = min(60, max(map(len, self.titles), default=0))
        self._cache = {}

    def _follow_continuations(self):
        """Which chats were carried on elsewhere. `on`: earlier chat -> [(since, newer chat)];
        `next`: earlier chat -> the newest chat with its work."""
        self.on = defaultdict(list)
        for s in self.docs:
            for origin, _, since in self.earlier(s):
                old = self.by_key.get(origin)
                if not old or old["hidden"] or s["updated"] >= old["updated"]:
                    self.on[origin].append((abs(since), s))
        self.next = {k: max((s for _, s in v), key=lambda s: s["updated"])["key"] for k, v in self.on.items()}

    def earlier(self, s):
        """The chats whose work this one carries on, the nearest first."""
        for origin, title, since in s.get("origins") or ():
            old = self.by_key.get(origin)
            if since < 0 and old and old["hidden"] != "continued in a copy":
                return          # a copy beside its living original: a side road, also for everything before that
            if origin != s["key"]:
                yield origin, title, since

    def latest(self, key, chosen=0):
        """The session where the work of `key` went on after it was chosen (named or picked).

        Chats that carried it on before that were known then, so choosing `key` was meant as it is.
        """
        later = [s for since, s in self.on.get(key, ()) if since > chosen or key not in self.by_key]
        return max(later, key=lambda s: s["updated"])["key"] if later else key

    def new_chat(self, text):
        """parse_new(), unless the text is a nickname or a full title ("New test server"): that always wins."""
        said = C.nick_words(text[:LONGEST]) + " "
        if any(said.startswith(n + " ") for n in self.nicks):
            return None
        new = parse_new(text)
        title = new and self._title_in(text.strip())
        # but "new chat" starts one, also when a chat was called just that
        if title and (parse_new(self.titles[title[0]][0]) or ("", ""))[1]:
            return None
        return None if new and self._nearly_new(text) else new

    def _nearly_new(self, text):
        """Is this "new ..." nearly the title of a chat, like "New Claude skill for invoices"? Then the person is asked."""
        text = SPLIT.split(text, maxsplit=1)[0]
        said = _telling(text)
        return any((parse_new(t) or ("", ""))[1] and len(said) > 2 and len(said) >= 0.6 * len(_telling(t)) and within(text, t)
                   for ts in self.titles.values() for t in ts[:1] if t[:12].lower().lstrip().startswith("new"))

    def terms_of(self, s):
        """A chat that carries on others is also found by their names and most telling words."""
        s["names"] = [s["title"]]
        out = s["terms"]
        for n, (origin, title, _) in enumerate(self.earlier(s)):
            old = self.by_key.get(origin)
            s["names"].append(old["title"] if old else title)
            if old and n < 6:
                telling = sorted(old["terms"].items(), key=lambda x: (-x[1][1], -x[1][0], x[0]))[:300]
            else:
                telling = [(t, (5.0, 1)) for t in C.tokens(s["names"][-1])]
            out = dict(out)
            for t, (w, strong) in telling:
                mine = out.get(t, (0, 0))
                out[t] = max(mine[0], w * 0.9), mine[1] or strong
        return out

    def _having(self, word):
        return {self.docs[i]["key"] for i in self._lookup(word)[1]}

    def _elsewhere(self, word, s):
        """Does this word name a project, and not the one of this session?"""
        named = {p for w, ps in self.places.items() if w == word or len(word) >= 3 and w.startswith(word)
                 or len(word) >= 4 and close(w, word, 1) for p in ps}
        return bool(named) and s["project"] not in named

    def recent(self, n=20, tool=""):
        return sorted((s for s in self.docs if not tool or s["tool"] == tool),
                      key=lambda s: -s["updated"])[:n]

    def _lookup(self, word):
        """word -> (rarity, {doc: (weight, strong)}), allowing endings and typos."""
        if word in self._cache:
            return self._cache[word]
        variants = {}
        if word in self.post:
            variants[word] = 1.0
        number = any(c.isdigit() for c in word)         # 1235 is not a typo of 1234, and 12 not its beginning
        if (len(word) >= 3 or not word.isascii()) and not word.isdigit():
            i = bisect_left(self.vocab, word)
            while i < len(self.vocab) and self.vocab[i].startswith(word) and len(variants) < 40:
                variants.setdefault(self.vocab[i], 0.7)
                i += 1
        if not variants and len(word) >= 4 and not number:
            limit = 2 if len(word) >= 8 else 1
            for v in self.vocab:
                if v[0] == word[0] and close(word, v, limit):
                    variants[v] = 0.6
        if number:                                      # 2.1 and v2.1
            variants.update({v: 0.9 for v in ("v" + word, word[1:] if word[0] == "v" else "") if v in self.post and v not in variants})
        docs = {}
        for v, q in variants.items():
            for i, w, strong in self.post[v]:
                if w * q > docs.get(i, (0, 0))[0]:
                    docs[i] = (w * q, strong)
        n = len(self.docs)
        rarity = math.log(1 + (n - len(docs) + 0.5) / (len(docs) + 0.5)) if docs else 0
        if len(self._cache) > 5000:
            self._cache.clear()
        self._cache[word] = rarity, docs
        return self._cache[word]

    def search(self, text, limit=8, now=None):
        q = self._by_title(parse(text, now or self.now), text.strip())
        nick = self._nick(q, text.strip())
        if nick and q.tool not in ("", self.by_key[self.nicks[nick]]["tool"]) and C.nick_words(q.where) != nick and (
                q.tool not in map(_tool, nick.split())):
            nick = ""                               # "harbour in codex" asks for something else
        if nick:
            hit = Hit(self.by_key[self.nicks[nick]], 1e6, 1, 1, nick)
            others = [h for h in self._rank(q, limit) if h.s["key"] != hit.s["key"]]
            # with other telling words around it, the nickname may just be an ordinary word
            alone = not set(C.tokens(C.nick_words(q.where))) - set(C.tokens(nick)) - set(C.tokens(q.tool)) - set(C.tokens(hit.s["title"]))
            exact = f" {nick} " in f" {C.nick_words(q.text[:LONGEST])} "
            return Result(q, [hit] + others[:limit - 1], "clear" if alone and exact else "close")
        hits = self._rank(q, 40 if q.named else limit)
        verdict = self._verdict(q, hits)
        if q.named and hits:
            called = _words(q.where)
            own = [h for h in hits if any(_words(n) == called for n in h.s["names"])]
            if own and hits[0] not in own:              # the words after the title, or a habit, spoke for another chat
                hits, verdict = own + [h for h in hits if h not in own], "close"
            hits = hits[:limit]
        if verdict == "clear" and not q.named and q.message != q.text.strip():      # a whole sentence is asked about anyway
            words = [x for w in q.words for x in (q.parts[w] if w in q.parts and not self._lookup(w)[1] else [w])]
            if any(hits[0].s["key"] not in self._having(w) for w in words if w not in COURTESY):
                verdict = "close"                       # "letter to maria", but there is only one to Anna
        words = _words(q.where)
        while words and words[0] in LEADING:
            words.pop(0)
        if q.message and any(within(f"{' '.join(words)} {q.message}", n) for h in hits if h.s["title"] for n in h.s["names"]
                             if _words(n) != _words(q.where)):
            q.sure = False                              # all of it together may be the title of one of these
        if verdict == "clear" and not q.named and parse_new(typed := text.strip()) and self._nearly_new(typed):
            verdict = "close"                           # or is it a new chat after all?
        if verdict == "clear" and any(f" {n} " in f" {C.nick_words(q.where)} " for n in self.lost):
            verdict = "close"                           # it was the name of a chat that is gone: do not guess
        return Result(q, hits, verdict)

    def blend(self, r, near, limit=9):
        """Mix in sessions that are close in meaning. A result that was clear stays as it is,
        and meaning alone never makes one clear, so it can never open anything by itself."""
        if r.verdict == "clear" or not near:
            return r
        shown = {s["key"]: s for s in self.docs}
        near = [(k, x) for k, x in near if k in shown and (not r.q.tool or shown[k]["tool"] == r.q.tool)
                and (not r.q.since or r.q.since <= shown[k]["updated"] < r.q.until)]
        if not near or near[0][1] < 0.36:
            return r
        words = {h.s["key"]: h for h in self._rank(r.q, 40)}
        top = max(words.values(), key=lambda h: h.score) if words else None
        trust = top.cover ** 2 * (0.4 + 0.6 * top.strong) if top else 0   # how well words explain the request
        low, high = 0.30, max(near[0][1], 0.45)
        felt = {k: max(0.0, (x - low) / (high - low)) for k, x in near}
        score = {k: trust * (words[k].score / top.score if k in words else 0) + (1.1 - trust) * felt.get(k, 0)
                 for k in {*words, *felt}}
        order = sorted(score, key=lambda k: (-score[k], -shown[k]["updated"]))[:limit]
        hits = [words[k] if k in words and words[k].cover >= 0.5 else Hit(shown[k], score[k], 0, 0, felt=True) for k in order]
        if r.hits and r.hits[0].nick:                   # nearly a nickname: that one stays first
            hits = [r.hits[0]] + [h for h in hits if h.s["key"] != r.hits[0].s["key"]][:limit - 1]
        return Result(r.q, hits, "close")

    def before(self, topic, near, project="", limit=5):
        """Earlier sessions, in other projects, that dealt with the same problem as `topic`."""
        shown = {s["key"]: s for s in self.docs}
        if near is not None:
            got = [shown[k] for k, x in near if k in shown and x >= max(0.42, near[0][1] - 0.14)]
        else:
            q = parse(topic, self.now)
            q.words = list(dict.fromkeys(q.words + q.extra))
            got = [h.s for h in self._rank(q, 30) if h.cover >= 0.6 and len(q.words) > 1]
        out, seen = [], set()
        for s in got:
            name = re.sub(r"\s*\((?:fork|branch|continued)[^)]*\)", "", s["title"], flags=re.I)
            if s["project"] != project and s["prompts"] >= 2 and name not in seen:
                seen.add(name)                       # forks of one chat count once
                out.append(s)
        return out[:limit]

    def _title_in(self, text):
        """The longest full title at the start of the text: (its words, what is said after it, is that certain)."""
        parts = _parts(text[:LONGEST])
        words, marks = [w for w, _ in parts], _marks(text[:LONGEST], parts)
        best = longest = None
        for at in range(min(5, len(words))):            # after "open" or "please" as well
            if at and words[at - 1] not in LEADING:
                break
            across = None
            for n in range(min(self.longest, len(words) - at), 0, -1):
                name = tuple(words[at:at + n])
                if name not in self.titles or best and n <= len(best[0]):
                    continue
                rest = _rest(text, parts[at + n - 1][1])
                if rest is None and n > 1 and (not longest or n > len(longest[0])):
                    longest = name, re.sub(r"^[^\w\s]*\s+", "", text[parts[at + n - 1][1]:]).strip(), False
                if rest is None or n < 2 and rest and not across:      # one word and more: the usual reading does that better
                    continue
                if across:                              # "Site, run tests": there is a "Site" and a "Site run tests"
                    across = name, rest, False
                    break
                typed = {m - at for m in marks if at <= m < at + n - 1}
                if any(typed <= _marks(t, _parts(t)) for t in self.titles[name]):
                    best = name, rest, not rest or certain(rest)
                    break
                across = name, rest, not rest           # a comma where the title has none: is a shorter one meant?
            best = across or best
        # A full title and then something without a comma. A shorter title inside it is not what was meant,
        # and "mobile menu can you make it work" says something to "Mobile menu".
        if not longest or best and len(best[0]) >= len(longest[0]):
            return best
        name, rest, _ = longest
        more = SPLIT.split(rest, maxsplit=1)[0]
        if any(len(t) > len(name) and t[:len(name)] == name and within(more, " ".join(t)) for t in self.titles):
            return None                                 # "heat pumps list prices", and there is a "Heat pumps and list prices"
        if best or ASKS.search(rest) or not C._WORD.search(rest) or SPLIT.search(self.titles[name][0]):
            return longest
        return None

    def _by_title(self, q, typed):
        """If the text starts with the full title of a chat, that is the name, whatever else is in it."""
        hello = GREETING.match(typed)                   # the title itself may begin with "Hi"
        cut = C.one_line(typed, len(typed) + 1) if len(typed) > 150 else ""
        for s in self.docs if cut else ():              # a whole first message again: its title is only the start of it
            if s["title"].endswith("…") and len(s["title"]) > 100 and cut.startswith(s["title"][:-1]):
                q.where, q.message, q.named, q.sure = " ".join(_words(s["title"])), typed, True, False
                q.tool, q.likes, q.since, q.until = "", "", 0, 0
                _name_words(q, s["title"])
                return q
        found = [x for x in (self._title_in(typed), hello and self._title_in(typed[hello.end():])) if x]
        if found:
            name, q.message, q.sure = max(found, key=lambda x: len(x[0]))
            title = self.titles[name][0]
            q.where, q.named = " ".join(name), True
            if C.tokens(title):                         # else, like "Last week", it may also be meant as it says
                q.tool, q.likes, q.since, q.until = "", "", 0, 0
            _name_words(q, title if C.tokens(title) else "")
            q.extra = [t for t in dict.fromkeys(C.tokens(q.message)) if t not in q.words]
        return q

    def _nick(self, q, typed):
        said = f" {C.nick_words(q.where)} "
        # a nickname may itself contain a comma, a colon or "and build"
        starts = []
        for full in dict.fromkeys((C.nick_words(q.text[:LONGEST]), C.nick_words(typed[:LONGEST]))):
            starts += [full + " ", re.sub(r"^(?:%s) " % "|".join(sorted(NAV)), "", full) + " "]
        found = [n for n in self.nicks if f" {n} " in said or any(x.startswith(n + " ") for x in starts)]
        if not found and not q.named:                   # a small typo; then it is not certain, see search()
            found = [n for n in self.nicks if len(n) >= 4 and any(close(n, x.strip(), 2 if len(n) >= 8 else 1) for x in starts)
                     or len(n) >= 4 and close(n, said.strip(), 2 if len(n) >= 8 else 1)]
        return max(found, key=len) if found else ""

    def _rank(self, q, limit):
        if not q.words:
            called = _words(q.where)
            own = [s for s in self.docs if q.named and any(_words(n) == called for n in s["names"])]
            if own:                                     # a title of only common words, like "What is this"
                own.sort(key=lambda s: (s["key"] in self.next, -s["updated"]))
            if not (q.tool or q.since):
                return [Hit(s, 1.0, 1, 1) for s in own[:limit]]
            got = [s for s in self.recent(10 ** 6, q.tool)
                   if not q.since or q.since <= s["updated"] < q.until]
            return [Hit(s, 1.0, 0, 0) for s in (own + [s for s in got if s not in own])[:limit]]
        score, cover, strong = defaultdict(float), defaultdict(float), defaultdict(float)
        total = 0.0
        words = []
        for w in q.words:                               # "WebShop": as one word if known, else as two
            words += q.parts[w] if w in q.parts and not self._lookup(w)[1] else [w]
        for w in dict.fromkeys(words):
            rarity, docs = self._lookup(w)
            weight = max(rarity, 0.4) if docs else 2.0      # an unknown word is a doubt
            total += weight
            for i, (fw, st) in docs.items():
                score[i] += rarity * fw
                cover[i] += weight
                if st:
                    strong[i] += weight
        for w in q.extra:
            rarity, docs = self._lookup(w)
            for i, (fw, st) in docs.items():
                if i in score:
                    score[i] += 0.25 * rarity * min(fw, 2)
        said = frozenset(q.words)
        taught, times = defaultdict(float), defaultdict(int)
        last, lately = {}, 0
        for words, key, at in self.picks:                # newest first
            j = len(said & words) / len(said | words)
            if j >= 0.5 and any(self._elsewhere(w, self.by_key[key]) for w in said - words):
                continue                                # now another project is named
            if j >= 0.5 and lately < 5:                 # habits change: only the latest few count
                lately += 1
                taught[key] = max(taught[key], j)
                times[key] += j == 1
                last[key] = max(at, last.get(key, 0))
        exact = _words(q.where)
        hits = []
        for i, sc in score.items():
            s = self.docs[i]
            if q.tool and s["tool"] != q.tool:
                continue
            c, st = cover[i] / total, strong[i] / total
            age = max(0, self.now - s["updated"]) / DAY
            sc *= (0.25 + 0.75 * c ** 1.5) * (1 + 0.35 * math.exp(-age / 10))
            sc *= 0.6 + 0.4 * st
            sc *= 1 + min(0.2, 0.04 * math.log1p(s["prompts"]))
            # its work went on in another chat, and the person has not kept picking it all the same
            left = s["key"] in self.next and s["key"] not in taught
            if exact and not left and any(_words(n) == exact for n in s["names"]):
                sc *= 2                                     # called exactly that
            if q.likes == s["tool"]:
                sc *= 1.5
            if s["kind"] != "live":
                sc *= 0.75                                  # prefer what can really resume
            if q.since and not q.since <= s["updated"] < q.until:
                sc *= 0.35
            # A pick puts it higher next time. Opening it without asking takes the same pick twice.
            if left:
                sc *= 0.55
            learned = 1 + taught[s["key"]]
            hits.append(Hit(s, sc * learned, c, st, plain=sc * (learned if times[s["key"]] > 1 else 1),
                            raw=sc, picked=last.get(s["key"], 0)))
        hits.sort(key=lambda h: (-h.score, -h.s["updated"]))
        return self._biggest_first(hits)[:limit]

    @staticmethod
    def _biggest_first(hits):
        """Among matches about as good as the best one, the session you talked in most leads.

        This changes the order only. Scores, and so how sure Brain is, stay as they are.
        """
        if not hits:
            return hits
        best = hits[0]
        peers = [h for h in hits if h.score >= 0.5 * best.score and h.strong >= best.strong - 0.15]
        peers.sort(key=lambda h: -h.score * (1 + 0.25 * math.log1p(h.s["prompts"])))
        chosen = {id(h) for h in peers}
        return peers + [h for h in hits if id(h) not in chosen]

    @staticmethod
    def _verdict(q, hits):
        if not hits:
            return "none"
        top = hits[0]
        if not q.words:
            return "clear" if q.named and len(hits) == 1 and hits[0].cover else "close"
        if top.cover < 0.5:
            return "weak"
        # one word that several titles share names none of them
        if len(q.words) == 1 and top.plain == top.raw and _words(top.s["title"]) != _words(q.where) and any(
                h.strong == 1 and h.cover == 1 for h in hits[1:]):
            return "close"
        # something new that fits as well may be what is meant now, whatever was picked before it existed
        if any(h.raw * 1.35 > top.raw and h.s["created"] > top.picked for h in hits[1:]) and top.plain > top.raw:
            return "close"
        lead = top.plain / max(h.plain for h in hits[1:]) if len(hits) > 1 else 9
        if top.cover >= 0.7 and top.strong >= 0.5 and lead >= 1.35 and not (
                q.since and not q.since <= top.s["updated"] < q.until):
            return "clear"
        return "close"


def new_folder(topic, sessions, exists=os.path.isdir):
    """'in web shop fix the login' -> (folder, 'fix the login'); folder "" if none is named."""
    m = re.match(r"^\s*in\s+(.*)$", topic, re.S | re.I)
    if not m:
        return "", topic
    folders = {}
    for s in sorted(sessions, key=lambda s: s["updated"]):
        if s["cwd"] and s["project"] not in ("home", "?") and exists(s["cwd"]):
            folders[re.sub(r"[\W_]+", "", C.symbols(s["project"]).lower())] = s["cwd"]
    words = list(re.finditer(r"[^\s,:]+", m[1]))[:6]
    for n in range(len(words), 0, -1):                  # the longest name that fits: "web shop" before "web"
        said = re.sub(r"[\W_]+", "", C.symbols(m[1][:words[n - 1].end()]).lower())
        if said in folders:
            return folders[said], m[1][words[n - 1].end():].lstrip(" ,:\t\n")
    said = re.sub(r"[\W_]+", "", C.symbols(words[0][0]).lower()) if words else ""
    near = {v for k, v in folders.items() if len(said) >= 4 and k.startswith(said)}
    return (near.pop(), m[1][words[0].end():].lstrip(" ,:\t\n")) if len(near) == 1 else ("", topic)
