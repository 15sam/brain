"""Search by meaning, with a small model that runs on this computer through Ollama.

Optional: `brain meaning on`. Without Ollama everything else works as before. Text is only ever
sent to the local Ollama address below. Results are suggestions; they never open a session alone.
"""
import hashlib
import http.client
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from array import array
from collections import defaultdict
from operator import mul

from . import common as C

MODEL = "embeddinggemma"
SIZE = 256                          # the model allows shortened vectors; plenty for this
DB = C.DATA / "meaning.db"
CHUNK, MOST = 900, 8                # characters per piece, pieces per session
VERSION = 1


def address():
    host = os.environ.get("BRAIN_OLLAMA") or "http://127.0.0.1:11434"
    try:
        url = urllib.parse.urlsplit(host)
        here = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1") and "@" not in url.netloc
    except ValueError:
        here = False
    if not here:
        raise OSError("Brain only talks to Ollama on this computer")
    return host


class _StayHere(urllib.request.HTTPRedirectHandler):
    """Never let an answer send Brain to another address."""
    def redirect_request(self, *_):
        return None


def _post(path, body, timeout):
    req = urllib.request.Request(address() + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), _StayHere)
    until, parts, size = time.monotonic() + timeout, [], 0
    with direct.open(req, timeout=timeout) as r:
        while True:                                 # a deadline for the whole answer, not for each piece
            part = r.read1(1 << 16)
            if not part:
                break
            parts.append(part)
            size += len(part)
            if time.monotonic() > until or size > 200_000_000:
                raise OSError("Ollama took too long to answer")
    return json.loads(b"".join(parts))


def embed(texts, timeout=60):
    """One unit vector per text. Raises OSError if Ollama or the model is not there."""
    try:
        got = _post("/api/embed", {"model": MODEL, "input": texts, "truncate": True, "keep_alive": "10m"}, timeout)
        out = []
        if len(got["embeddings"]) != len(texts):
            raise ValueError("the wrong number of results")
        for v in got["embeddings"]:
            v = v[:SIZE]
            n = math.sqrt(sum(map(mul, v, v))) or 1.0
            out.append(array("f", [x / n for x in v]))
        return out
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as e:
        raise OSError("Ollama is not answering") from e
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError, http.client.HTTPException) as e:
        raise OSError(f"unexpected answer from Ollama: {e}") from e


def ready():
    """"" if usable, else what is missing."""
    try:
        embed(["hello"], timeout=30)
        return ""
    except urllib.error.HTTPError as e:
        return f"the model is missing; run: ollama pull {MODEL}" if e.code == 404 else f"Ollama error {e.code}"
    except OSError:
        return "Ollama is not running; get it at https://ollama.com"


def pieces(s, body):
    """What a session is about, in a few short pieces: its title and what the person said."""
    said, cur = [], ""
    for line in body.split("\n"):
        line = re.sub(r"https?://\S+|/[\w./-]{12,}|[0-9a-f]{8}-[0-9a-f-]{20,}", " ", line)
        line = re.sub(r"\s+", " ", line).strip()
        if len(line) < 12:
            continue
        if len(cur) + len(line) > CHUNK and cur:
            said.append(cur)
            cur = ""
        cur = f"{cur} {line}"[:CHUNK].strip()
    if cur:
        said.append(cur)
    if len(said) > MOST - 1:                        # keep the start, and spread over the rest
        rest = said[2:]
        step = len(rest) / (MOST - 3)
        said = said[:2] + [rest[int(i * step)] for i in range(MOST - 3)]
    title = s["title"]
    return [f"title: {title} | text: {t}" for t in [f"{title}. {s['last'][:300]}", *said]]


def _connect():
    return C.database(DB, VERSION, {"vec": "key, hash, data blob, primary key(key, hash)"})


def update(sessions):
    """Learn new or changed sessions. `sessions`: dicts with a "body". Returns pieces learned."""
    def work(con):
        have, want = defaultdict(set), {}
        for k, h in con.execute("select key, hash from vec"):
            have[k].add(h)
        for s in sessions:
            want[s["key"]] = {hashlib.sha1(t.encode()).hexdigest(): t for t in pieces(s, s["body"])}
        todo = [(k, h, t) for k, p in want.items() for h, t in p.items() if h not in have[k]]
        for i in range(0, len(todo), 32):
            part = todo[i:i + 32]
            vecs = embed([t for _, _, t in part])
            with con:
                con.executemany("insert or replace into vec values(?,?,?)",
                                [(k, h, v.tobytes()) for (k, h, _), v in zip(part, vecs)])
        old = [(k, h) for k, hs in have.items() for h in hs if h not in want.get(k, ())]
        with con:
            con.executemany("delete from vec where key=? and hash=?", old)
        return len(todo)
    return C.mended(DB, _connect, work)


class Memory:
    """All vectors, loaded once."""

    def __init__(self):
        self.rows = []
        if DB.exists():
            def work(con):
                rows = []
                for k, data in con.execute("select key, data from vec"):
                    v = array("f")
                    v.frombytes(data)
                    rows.append((k, v))
                return rows
            self.rows = C.mended(DB, _connect, work)

    def near(self, text, limit=30, timeout=20):
        """[(session key, closeness 0-1)], best first. A session counts by its closest pieces."""
        if not self.rows or not text.strip():
            return []
        q = embed([f"task: search result | query: {text.strip()[:1000]}"], timeout=timeout)[0]
        best = defaultdict(list)
        for k, v in self.rows:
            best[k].append(sum(map(mul, q, v)))
        out = []
        for k, xs in best.items():
            xs.sort(reverse=True)
            out.append((k, xs[0] * 0.8 + 0.2 * sum(xs[:3]) / len(xs[:3])))
        out.sort(key=lambda x: -x[1])
        return out[:limit]
