"""Accuracy on your own sessions: does the right one land in the top 3?

    python3 tests/requests.py [-v]

Reads tests/requests.local.json, which stays private (it is in .gitignore):
    {"find": [["what you would type", "regex for: tool | title | project"], ...],
     "vague": ["requests that must never open anything by themselves", ...]}
"""
import json
import os
import re
import sys
from pathlib import Path

# An index of its own, so that measuring a new version never disturbs the installed one.
os.environ.setdefault("BRAIN_DATA", str(Path(__file__).resolve().parent / ".work-accuracy"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brainlib import index, search  # noqa: E402

HERE = Path(__file__).parent / "requests.local.json"


def main():
    if not HERE.exists():
        print(__doc__)
        return 0
    got = json.loads(HERE.read_text())
    cases, vague = got["find"], got.get("vague", [])
    verbose = "-v" in sys.argv
    index.refresh()
    if got.get("meaning"):
        index.learn_meaning()
    sessions, _ = index.load()
    eng = search.Engine(sessions)
    top1 = top3 = bad = 0
    for text, want in cases:
        r = eng.search(text)
        rank = next((i + 1 for i, h in enumerate(r.hits)
                     if re.search(want, f"{h.s['tool']} | {h.s['title']} | {h.s['project']}", re.I)), 0)
        top1 += rank == 1
        top3 += 1 <= rank <= 3
        wrong = r.verdict == "clear" and rank != 1
        bad += wrong
        if verbose or not 1 <= rank <= 3 or wrong:
            print(f"{'ok ' if 1 <= rank <= 3 else 'BAD'} rank={rank} {r.verdict:5} send={r.q.message!r:28} {text}")
            for h in r.hits[:3]:
                print(f"      {h.score:7.1f} c={h.cover:.2f} s={h.strong:.2f} {h.s['tool']} {h.s['title'][:50]} | {h.s['project']}")
    for text in vague:
        r = eng.search(text)
        if r.verdict == "clear":
            bad += 1
            print("BAD would open by itself:", text, "->", r.hits[0].s["title"])
        elif verbose:
            print(f"ok  vague {r.verdict:5} {text}")
    good = True
    if got.get("meaning"):
        from brainlib import meaning
        memory = meaning.Memory()
        for name, limit in (("meaning", 3), ("before", 3)):
            hit = 0
            for text, want in got.get(name, []):
                near = memory.near(text)
                if name == "meaning":
                    r = eng.search(text)
                    clear = r.verdict == "clear"
                    found = [h.s for h in eng.blend(r, near).hits]
                else:
                    clear, found = False, eng.before(text, near)
                ok = any(re.search(want, f"{s['title']} | {s['project']}", re.I) for s in found[:limit])
                hit += ok
                bad += clear and not ok
                if verbose or not ok:
                    print(("ok  " if ok else "BAD ") + f"{name}: {text} -> " + " / ".join(f"{s['title'][:34]} ({s['project'][:14]})" for s in found[:3]))
            total = len(got.get(name, []))
            print(f"{name}: right in top {limit}: {hit}/{total}")
            good &= hit >= 0.8 * total
        again = sum(any(re.search(w, f"{h.s['tool']} | {h.s['title']} | {h.s['project']}", re.I) for h in
                        eng.blend(eng.search(t), memory.near(search.parse(t).where)).hits[:3]) for t, w in cases)
        print(f"word requests with meaning mixed in: {again}/{len(cases)} in top 3")
        good &= again >= 0.9 * len(cases)
    n = len(cases)
    print(f"right session first: {top1}/{n}   in top 3: {top3}/{n}   wrong auto-opens: {bad}")
    return 0 if top3 >= 0.9 * n and not bad and good else 1


if __name__ == "__main__":
    sys.exit(main())
