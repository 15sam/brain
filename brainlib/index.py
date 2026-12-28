"""Brain's own database. The index can be rebuilt any time; state (nicknames, picks) is separate."""
import hashlib
import json
import math
import multiprocessing
import os
import secrets
import shutil
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from . import common as C
from . import sources as S

SCHEMA = 10
COLS = ("key tool id kind title cwd project created updated prompts hidden first last ref terms ask files account parent continues origins sig body turns").split()
BIG = ("body", "turns", "sig")                          # only read when one session is looked at closely


def project_of(cwd):
    if not cwd:
        return "?"
    return "home" if C.below_home(cwd) == "" else os.path.basename(C.slashed(cwd).rstrip("/")) or "/"


def term_weights(s, seen=None):
    """token -> [strength, is_strong]. Strong means the title or the folder says so."""
    out = {}

    def add(toks, w, strong=False):
        for t in toks:
            cur = out.get(t)
            if cur is None:
                out[t] = [w, int(strong)]
            else:
                cur[0] = max(cur[0], w)
                cur[1] |= int(strong)

    count = Counter(C.tokens(s["body"], seen=seen))
    for t, n in count.items():
        out[t] = [round(1 + min(1.2, 0.45 * math.log(n)), 2), 0]
    add(C.tokens(s["last"]), 1.1)
    add(C.tokens(s["files"]), 1.6)
    add(C.tokens(s["first"][:400]), 2.0)
    rel = C.below_home(s["cwd"])
    rel = C.slashed(s["cwd"]) if rel is None else rel
    if rel.strip("/"):
        parts = rel.strip("/").split("/")
        add(C.tokens(" ".join(parts[:-1])), 1.5)
        add(C.tokens(parts[-1]), 4.0, True)
    add(C.tokens(s["title"], seen=seen), 5.0, True)
    return out


def related(sessions, seen, least=4, floor=0.2):
    """Links between projects that talk about the same things.

    Returns [[project, project, strength 0-1, [shared topics]]], strongest first. A topic counts
    more the fewer projects use it. `seen` maps a word stem to how it is usually written.
    The home folder is a mix of everything, so it is left out.
    """
    said, spread = defaultdict(lambda: defaultdict(float)), defaultdict(Counter)
    for s in sessions:
        if s["hidden"] or s["project"] in ("home", "?", "/"):
            continue
        for t, (w, _) in s["terms"].items():
            if t[0].isalpha() and len(t) > (2 if t.isascii() else 1) and not any(c.isdigit() for c in t):
                said[s["project"]][t] += w
                spread[s["project"]][t] += 1
    used = Counter(t for words in said.values() for t in words)
    n, vec, users = len(said), {}, defaultdict(list)
    for p in sorted(said):
        v = {t: (1 + math.log(w)) * math.log(n / used[t]) for t, w in said[p].items()
             if 1 < used[t] <= max(2, min(40, n * 0.5)) and w >= 1}   # words everyone uses say nothing
        v = dict(sorted(v.items(), key=lambda x: (-x[1], x[0]))[:400])
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        vec[p] = {t: x / size for t, x in v.items()}
        for t in vec[p]:
            users[t].append(p)
    pairs, close = [], defaultdict(float)
    for t, ps in users.items():
        for i, a in enumerate(ps):
            x = vec[a][t]
            for b in ps[i + 1:]:
                close[a, b] += x * vec[b][t]
    for (a, b), strength in close.items():
        if strength < floor:
            continue
        both = {t: vec[a][t] * vec[b][t] for t in vec[a].keys() & vec[b].keys()}
        if len(both) < least:
            continue
        top = sorted(both, key=lambda t: -both[t] * math.log1p(spread[a][t] + spread[b][t]))
        topics = [seen.get(t, t) for t in top[:12]]
        own = {w for w in C.tokens(f"{a} {b}", keep_stop=True)}     # a name is not a topic
        topics = [t for t in dict.fromkeys(topics) if len(t) > 3 and t not in own][:4]
        pairs.append([a, b, round(min(1, strength), 3), topics])
    pairs.sort(key=lambda x: -x[2])
    kept, count = [], Counter()                 # each project's three best links are enough
    for x in pairs:
        if min(count[x[0]], count[x[1]]) < 2 and max(count[x[0]], count[x[1]]) < 6:
            kept.append(x)
            count[x[0]] += 1
            count[x[1]] += 1
    return kept[:60]


def _connect():
    return C.database(C.INDEX_DB, SCHEMA, {"sessions": ", ".join(COLS) + ", primary key(key)",
                                           "files": "path primary key, size, mtime, state",
                                           "notes": "name primary key, text"})


def _mended(work):
    return C.mended(C.INDEX_DB, _connect, work)


PATIENCE = 30                       # seconds to wait for another Brain that is updating the index


def refresh(wait=True):
    """Bring the index up to date. Returns {"sessions", "seconds", "problems"} or None if busy."""
    t0 = time.time()
    C.ensure_dirs()
    with open(C.DATA / "index.lock", "w") as lock:
        while True:
            try:
                C.system.lock(lock, wait=False)
                break
            except BlockingIOError:
                if not wait:
                    return None
                if time.time() - t0 > PATIENCE:         # go on with what is known instead of hanging
                    n = _mended(lambda con: con.execute("select count(*) from sessions").fetchone()[0])
                    return {"sessions": n, "seconds": time.time() - t0,
                            "problems": ["Another Brain has been updating for a while, so this list may be a little old"]}
                time.sleep(0.05)
        for left in C.DATA.glob("tmp-copy-*"):          # from a run that was killed
            shutil.rmtree(left, ignore_errors=True)
        for old in (C.DATA / "handoff").glob("*.md"):         # summaries that were read long ago
            try:
                if t0 - old.stat().st_mtime > 60 * 86400:
                    old.unlink()
            except OSError:
                pass
        return _mended(lambda con: _refresh(con, t0))


def _owners(found, now):
    """Notice which Claude account each chat answers on, so a switch is known before Claude refuses.

    The chat itself says so in newer versions of Claude Code. Else, one that answered since the last look
    belongs to the account signed in at both looks.
    """
    who, owner = S.claude_account(), {}

    def work(con):
        seen = dict(con.execute("select name, value from seen"))
        owner.clear()
        owner.update(dict(con.execute("select key, who from owner")))
        if who and seen.get("who") == who:
            new = [(s["key"], who) for s in found
                   if s.get("replied", 0) > float(seen["at"]) and s["account"] != "other" and owner.get(s["key"]) != who]
            owner.update(new)
            with con:
                con.executemany("insert or replace into owner values(?,?)", new)
        with con:
            con.executemany("insert or replace into seen values(?,?)", [("who", who), ("at", str(now))])
    try:
        _with_state(work)
    except (sqlite3.Error, ValueError, KeyError):
        owner.clear()                               # a nicety: never a reason to have no index
    for s in found:
        mine = s.pop("owner", "") or owner.get(s["key"])
        if mine and who and s["tool"] == "claude" and s["kind"] == "live":
            s["account"] = "" if mine == who else "other"


def _leave_with(parent):
    """In a worker: stop when the Brain that started it is gone, however it went."""
    def watch():
        if C.system.WINDOWS:                        # there the parent's number never changes
            multiprocessing.parent_process().join()
        else:
            while os.getppid() == parent:
                time.sleep(1)
        os._exit(1)
    threading.Thread(target=watch, daemon=True).start()


def _bundle(fn, jobs):
    """Runs in a worker: each result, or the error it gave."""
    out = []
    for j in jobs:
        try:
            out.append(fn(j))
        except (OSError, MemoryError) as e:
            out.append(e)
    return out


def _unwrap(got):
    if isinstance(got, Exception):
        raise got
    return got


MOST_ORIGINS = 40


def _origins(found, titles, now):
    """Give each session the list of earlier chats whose work it carries on: [[key, title, since], ...].

    `since` is when that began. It is negative for a copy: a copy only stands in for its original while
    that one is refused (another account) or gone, else they are two chats.

    A link is written down once, with the title of the earlier chat, because tools delete old chats.
    """
    here = {s["key"]: s for s in found}
    try:
        known = _with_state(lambda c: c.execute("select child, origin, title, since from chain order by child, place").fetchall())
    except sqlite3.Error:
        known = []
    chain = defaultdict(list)
    for child, origin, title, since in known:
        chain[child].append([origin, title, since])
    changed = set()
    for s in sorted(found, key=lambda s: s["created"]):
        direct = []
        old = here.get(f"{s['tool']}:{s['parent']}") if s["parent"] else None
        if old:
            direct.append((old["key"], -now))
        if s["continues"]:
            direct.append((s["continues"], s["since"]))
        for origin, since in direct:
            mine = chain[s["key"]]
            if origin == s["key"] or any(o == origin for o, _, _ in mine):
                continue
            title = here[origin]["title"] if origin in here else titles.get(origin, "")
            more = [[origin, title, since], *(list(x) for x in chain.get(origin, ()))]
            for x in more:
                if x[0] != s["key"] and not any(o == x[0] for o, _, _ in mine):
                    mine.append(x)
            del mine[MOST_ORIGINS - 1:-1]            # a very long chain: the nearest ones, and the very first
            changed.add(s["key"])
    for s in found:
        for x in chain.get(s["key"], ()):
            if x[0] in here and here[x[0]]["title"] != x[1]:
                x[1] = here[x[0]]["title"]
                changed.add(s["key"])
        s["origins"] = json.dumps(chain.get(s["key"], []))
    if changed:
        def work(con):
            with con:
                con.execute("create index if not exists chain_child on chain(child)")
                for child in changed:
                    con.execute("delete from chain where child=?", (child,))
                    con.executemany("insert into chain values(?,?,?,?,?)",
                                    [(child, o, t, at, n) for n, (o, t, at) in enumerate(chain[child])])
        try:
            _with_state(work)
        except sqlite3.Error:
            pass


def _refresh(con, t0):
    problems, found = [], []
    known = {r["path"]: r for r in con.execute("select * from files")}
    claude = {str(p): sid for sid, p in S.claude_files().items()}
    codex = S.codex_files()
    paths = {**claude, **codex}

    def scan(p):
        return S.scan_codex if p in codex else S.scan_claude

    states, jobs, todo_bytes = {}, [], 0
    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        old = known.get(p)
        state = json.loads(old["state"]) if old else None
        if state and state.get("v") != S.PARSER_VERSION:
            state = None
        if state and (old["size"], old["mtime"]) == (st.st_size, st.st_mtime):
            states[p] = (st.st_mtime, state)
        else:
            if state and st.st_size <= old["size"]:
                state = None                        # changed without growing: somebody edited it, so read it all again
            jobs.append((p, state, st.st_size))
            todo_bytes += st.st_size - (state["offset"] if state else 0)
    jobs.sort(key=lambda j: -j[2])
    done, failed = [], {}

    def one(j, run):
        try:
            done.append(run())
        except (OSError, MemoryError) as e:
            why = getattr(e, "strerror", "") or type(e).__name__
            failed.setdefault(why, []).append(j[0])
            old = json.loads(known[j[0]]["state"]) if j[0] in known else {}
            if old.get("v") == S.PARSER_VERSION:    # could not read it now: keep what is known
                states[j[0]] = (known[j[0]]["mtime"], old)

    pooled = False
    if (todo_bytes > 60_000_000 or len(jobs) > 400) and len(jobs) > 1:
        try:
            # "spawn": workers that hold none of our files, so a killed Brain cannot leave a lock behind
            with ProcessPoolExecutor(min(4, len(jobs)), mp_context=multiprocessing.get_context("spawn"),
                                     initializer=_leave_with, initargs=(os.getpid(),)) as ex:
                for fn in (S.scan_claude, S.scan_codex):
                    mine = [j for j in jobs if scan(j[0]) is fn]
                    n = max(1, len(mine) // 25) if len(mine) > 100 else max(1, len(mine))
                    bundles = [mine[i::n] for i in range(n) if mine[i::n]]
                    for bundle, f in [(b, ex.submit(_bundle, fn, [j[:2] for j in b])) for b in bundles]:
                        for j, got in zip(bundle, f.result()):
                            one(j, lambda got=got: _unwrap(got))
            pooled = True
        except Exception:                           # no worker processes here: read one by one
            done.clear()
            failed.clear()
    if not pooled:
        for j in jobs:
            one(j, lambda j=j: scan(j[0])(j[:2]))
    for why, which in failed.items():
        name = os.path.basename(which[0])
        problems.append(f"{why} ({name})" if len(which) == 1 else f"{why} ({len(which)} chats, such as {name})")

    for p, size, mtime, state in done:
        states[p] = (mtime, state)

    def gather(what, make):
        """Collect sessions from one place. Trouble there must not cost the others."""
        try:
            found.extend(make())
            return True
        except S.SourceError as e:
            problems.append(f"{e}. Showing {what} sessions from the last good read")
        except S.BAD_RECORD + (OSError,) as e:
            problems.append(f"{what} sessions could not be read ({type(e).__name__}: {e})")
        return False

    for p, (mtime, state) in states.items():
        if p in claude:
            gather("some Claude", lambda: [S.claude_session(p, mtime, state)])
    gather("Codex", lambda: S.codex_sessions(codex, states))
    gather("noted", lambda: S.saved_notes(set(claude.values())))
    stamp, old_stamp = S.agy_stamp(), con.execute("select text from notes where name='agy'").fetchone()
    keep_agy = bool(old_stamp) and old_stamp[0] == stamp    # nothing new there
    if not keep_agy and not gather("agy", S.agy_sessions):
        keep_agy, stamp = True, ""                          # look again next time

    first_seen = dict(con.execute("select key, created from sessions where tool='agy'"))
    for s in found:
        for k in ("account", "parent", "continues"):
            s.setdefault(k, "")
        if s["key"] in first_seen:                  # agy only tells when a chat was last used
            s["created"] = min(s["created"], first_seen[s["key"]])
    _owners(found, t0)
    try:                                            # a chat continues another only if Brain started it that way
        marks = _with_state(lambda c: {m: (k, at) for m, k, at in c.execute("select mark, key, at from handoff")})
    except sqlite3.Error:
        marks = {}
    for s in found:
        origin, _, mark = s["continues"].partition(" ")
        s["continues"], s["since"] = (origin, marks[mark][1]) if marks.get(mark, ("",))[0] == origin and mark else ("", 0)
    # A chat that another account owns, and that was carried on in a copy, is only in the way.
    copied = {}
    for s in found:
        if s.get("parent") and s["prompts"] and not s["hidden"] and not s["account"]:     # it must work here itself
            copied[s["parent"]] = max(s["updated"], copied.get(s["parent"], 0))
    for s in found:
        if s["account"] and not s["hidden"] and copied.get(s["id"], 0) >= s["updated"]:
            s["hidden"] = "continued in a copy"
    _origins(found, dict(con.execute("select key, title from sessions")), t0)

    # Only sessions that changed are worked out again.
    before = dict(con.execute("select key, sig from sessions"))
    old_words = con.execute("select text from notes where name='words'").fetchone()
    words = json.loads(old_words[0]) if old_words else {}
    rows, now, odd = [], set(), 0
    for s in found:
        try:
            sig = hashlib.md5(json.dumps([S.PARSER_VERSION, {k: v for k, v in s.items() if k != "replied"}], sort_keys=True).encode(),
                              usedforsecurity=False).hexdigest()
            if before.get(s["key"]) != sig:
                rows.append(_row(s, sig, words))
            now.add(s["key"])
        except S.BAD_RECORD:
            odd += 1
    if odd:
        problems.append(f"{odd} damaged sessions were left out")
    problems = [C.plain(p) for p in problems]       # they name files, and anybody can name a file
    gone = [k for k in before if k not in now and not (keep_agy and k.startswith("agy:"))]
    with con:                               # one transaction: readers never see half an index
        con.executemany("delete from sessions where key=?", [(k,) for k in gone])
        con.executemany(f"insert or replace into sessions values({','.join('?' * len(COLS))})", rows)
        con.executemany("insert or replace into files values(?,?,?,?)",
                        [(p, size, m, json.dumps(st)) for p, size, m, st in done])
        con.executemany("delete from files where path=?", [(p,) for p in known if p not in paths])
        con.execute("insert or replace into notes values('problems',?)", (json.dumps(problems),))
        con.execute("insert or replace into notes values('agy',?)", (stamp,))
        if rows or gone:
            everything = [{**dict(r), "terms": json.loads(r["terms"])} for r in
                          con.execute("select project, hidden, terms from sessions where hidden=''")]
            used = {t for s in everything for t in s["terms"]}
            words = {t: w for t, w in words.items() if t in used}
            con.executemany("insert or replace into notes values(?,?)", [
                ("links", json.dumps(related(everything, words))), ("words", json.dumps(words))])
        n = con.execute("select count(*) from sessions").fetchone()[0]
    return {"sessions": n, "seconds": time.time() - t0, "problems": problems}


def _row(s, sig, words):
    s = dict(s, sig=sig, project=C.plain(project_of(s["cwd"])))
    seen = defaultdict(Counter)
    s["terms"] = json.dumps(term_weights(s, None if s["hidden"] else seen), separators=(",", ":"))
    for t, how in seen.items():
        words.setdefault(t, how.most_common(1)[0][0])
    s["turns"] = json.dumps(s["turns"], separators=(",", ":"))
    s["ask"] = C.one_line(s["ask"], 400)
    if len(s["body"]) > 120_000:                    # keep the start and, above all, the recent part
        s["body"] = s["body"][:20_000] + "\n" + s["body"][-100_000:].split("\n", 1)[-1]
    s["files"] = "\n".join(s["files"].split("\n")[-6:])
    s["last"], s["first"] = C.one_line(s["last"], 600), C.one_line(s["first"], 300)
    return [s[c] for c in COLS]


def load():
    """All sessions as dicts, plus any problems from the last refresh."""
    def work(con):
        out = []
        for r in con.execute(f"select {', '.join(c for c in COLS if c not in BIG)} from sessions"):
            s = dict(r)
            s["terms"], s["origins"] = json.loads(s["terms"]), json.loads(s["origins"])
            out.append(s)
        p = con.execute("select text from notes where name='problems'").fetchone()
        return out, json.loads(p[0]) if p else []
    return _mended(work)


def _one(question, key):
    r = _mended(lambda con: con.execute(question, (key,)).fetchone())
    return r[0] if r else None


def body_of(key):
    """Everything the person said in a session, one message per line."""
    return _one("select body from sessions where key=?", key) or ""


def turns_of(key):
    """[[question, how it was answered], ...] for the recent part of a session."""
    return json.loads(_one("select turns from sessions where key=?", key) or "[]")


def load_links():
    return json.loads(_one("select text from notes where name=?", "links") or "[]")


def learn_meaning():
    """Teach the local model any new sessions. Returns how many pieces, or raises OSError."""
    from . import meaning
    rows = _mended(lambda con: [dict(r) for r in con.execute(
        "select key, title, last, body from sessions where hidden=''")])
    with open(C.DATA / "teach.lock", "w") as handle:
        try:
            C.system.lock(handle, wait=False)
        except BlockingIOError:
            return 0                                # another Brain is teaching it already
        return meaning.update(rows)


# ------------------------------------------------------------ nicknames, picks

def _state():
    return C.database(C.STATE_DB, 1, {"nick": "name primary key, key", "picks": "at, words, key",
                                      "owner": "key primary key, who", "seen": "name primary key, value", "nicktime": "name primary key, at",
                                      "handoff": "mark primary key, key, at",
                                      "chain": "child, origin, title, since, place"}, keep=True)


def _with_state(work):
    return C.mended(C.STATE_DB, _state, work)


def load_state():
    """(nicknames, picks, when each nickname was given)."""
    def work(con):
        nicks = dict(con.execute("select name, key from nick"))
        picks = [(frozenset(w.split()), k, at) for w, k, at in
                 con.execute("select words, key, at from picks order by at desc limit 1000")]
        return nicks, picks, dict(con.execute("select name, at from nicktime"))
    return _with_state(work)


def note_handoff(key):
    """Remember that Brain is about to start a chat that continues `key`. Returns the mark that proves it."""
    mark = secrets.token_hex(8)
    _change("insert into handoff values(?,?,?)", (mark, key, time.time()))
    return mark


def _change(question, values):
    def work(con):
        with con:
            return con.execute(question, values).rowcount
    return _with_state(work)


def set_nick(name, key):
    distinct, name = C.tokens(name), C.nick_words(name)
    if not distinct:
        raise ValueError("Pick a nickname with at least one distinctive word.")
    _change("insert or replace into nick values(?,?)", (name, key))
    _change("insert or replace into nicktime values(?,?)", (name, time.time()))
    return name


def drop_nick(name):
    return _change("delete from nick where name=?", (C.nick_words(name),))


def learn(words, key):
    if not words:
        return
    try:
        _change("insert into picks values(?,?,?)", (time.time(), " ".join(sorted(set(words))), key))
    except (sqlite3.Error, OSError):
        pass                                        # never a reason not to open the session
