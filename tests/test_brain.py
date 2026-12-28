"""python3 -m unittest discover -s tests     Uses fake sessions and fake tools only."""
import atexit
import codecs
import fcntl
import hashlib
import json
import os
import pty
import re
import select
import signal
import sqlite3
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="braintest-", dir=os.environ.get("BRAIN_TEST_DIR")))
WORK = ROOT / "tests" / f".work-{os.getpid()}"
ENV = {"BRAIN_DATA": TMP / "data", "BRAIN_CONFIG": TMP / "conf", "BRAIN_CLAUDE_DIR": TMP / "claude",
       "BRAIN_GEMINI_DIR": TMP / "gemini", "BRAIN_NOTES": TMP / "vault", "BRAIN_CODEX_DIR": TMP / "codex", "BRAIN_LINK": TMP / "bin/brain",
       "BRAIN_APPS": TMP / "apps", "BRAIN_CLAUDE_BIN": TMP / "claude-fake", "BRAIN_AGY_BIN": TMP / "agy-fake",
       "BRAIN_ANTIGRAVITY_BIN": TMP / "app-fake", "BRAIN_CODEX_BIN": TMP / "codex-fake"}
os.environ.update({k: str(v) for k, v in ENV.items()})
sys.path.insert(0, str(ROOT))
from brainlib import anim, common, index, launch, search, setup, sources, ui  # noqa: E402

NOW = time.time()


def iso(days):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - days * 86400))


def uid(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


def claude(n, title, folder, prompts, days, reply="done", missing=False, **extra):
    cwd = WORK / folder
    if not missing:
        cwd.mkdir(parents=True, exist_ok=True)
    d = ENV["BRAIN_CLAUDE_DIR"] / "projects" / sources.encode_cwd(str(cwd))
    d.mkdir(parents=True, exist_ok=True)
    rec = [{"type": "user", "cwd": str(cwd), "timestamp": iso(days), "entrypoint": "cli",
            "message": {"role": "user", "content": p}, **extra} for p in prompts]
    rec.append({"type": "assistant", "cwd": str(cwd), "timestamp": iso(days),
                "message": {"content": [{"type": "text", "text": reply}]}})
    if title:
        rec.append({"type": "custom-title", "customTitle": title})
    f = d / f"{uid(n)}.jsonl"
    f.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rec))
    return f


def codex(n, prompts, days, folder="parser", source="vscode", suffix="", **meta):
    """Same record shapes as files written by Codex 0.180."""
    cwd = WORK / folder
    cwd.mkdir(parents=True, exist_ok=True)
    d = ENV["BRAIN_CODEX_DIR"] / "sessions/2026/12/24"
    d.mkdir(parents=True, exist_ok=True)

    def msg(role, text):
        kind = "output_text" if role == "assistant" else "input_text"
        return {"timestamp": iso(days), "type": "response_item", "payload": {
            "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}
    rec = [{"timestamp": iso(days), "type": "session_meta", "payload": {
        "id": uid(n), "session_id": uid(n), "cwd": str(cwd), "source": source, **meta}},
        msg("developer", "<skills_instructions>secret sauce</skills_instructions>"),
        msg("user", "<environment_context>\n  <cwd>/x</cwd>\n</environment_context>"),
        *(msg("user", p) for p in prompts), msg("assistant", "parser is done")]
    f = d / f"rollout-2026-12-24T10-00-00-{uid(n)}{suffix}.jsonl"
    f.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rec))
    return f


def build():
    codex(300, ["write a tokenizer for the invoice parser", "now add tests"], 2)
    codex(301, ["nightly codex thing"], 2, source="exec")
    codex(302, ["child work"], 2, source={"subagent": "review"})
    (ENV["BRAIN_CODEX_DIR"] / "session_index.jsonl").write_text(
        json.dumps({"id": uid(300), "thread_name": "old name", "updated_at": iso(3)}) + "\n"
        + json.dumps({"id": uid(300), "thread_name": "Invoice tokenizer", "updated_at": iso(2)}) + "\n")
    WORK.mkdir(parents=True, exist_ok=True)
    claude(1, "RECIPE_kiln", "pottery_co", ["Read the kiln recipe and start", "dull glazes at night"], 1)
    claude(2, "RECIPE_kiln", "pottery_co", ["Read the kiln recipe"], 20)
    claude(3, "Marmalade at barn", "barn_kitchen", ["always stay under 300 jars"], 5)
    claude(4, "", "tools", ["set up the grafana board", "api_key=supersecret123"], 9)
    claude(5, "Robot arm pick", "gone_robotics", ["pick and place"], 3, missing=True)
    claude(6, "sdk job", "pottery_co", ["nightly kiln job"], 1, entrypoint="sdk-cli")
    base = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli"
    (base / "conversations").mkdir(parents=True)
    (base / "presence").mkdir()
    con = sqlite3.connect(base / "conversation_summaries.db")
    con.executescript("""create table conversation_summaries(conversation_id, title, preview, step_count,
        last_modified_time, workspace_uris, nesting_depth, parent_conversation_id, app_data_dir);
        create virtual table conversations_fts using fts5(conversation_id, chunk_index, user_body, agent_body);""")
    (WORK / "my desk").mkdir(exist_ok=True)
    uri = (WORK / "my desk").as_uri()

    def agy(n, title, body, days, cli=True):
        con.execute("insert into conversation_summaries values(?,?,?,?,?,?,0,'','')",
                    (uid(n), title, title or body, 5, iso(days), json.dumps([uri])))
        con.execute("insert into conversations_fts values(?,0,?,'ok')", (uid(n), body))
        if cli:
            (base / "conversations" / f"{uid(n)}.db").touch()
    agy(100, "Kitty terminal colours", "change my kitty colours", 2)
    agy(101, "Tidy badge printer", "where is the badge printer", 60, cli=False)
    for i in range(6):
        agy(110 + i, "", f"You are a careful librarian. Search the shelves for books about topic {i} on kiln", 1)
    con.commit()
    con.close()
    (base / "history.jsonl").write_text(json.dumps(
        {"display": "change my kitty colours", "conversationId": uid(100)}) + "\n")
    note = ENV["BRAIN_NOTES"] / "Claude/Projects/bakery/Sessions/old.md"
    note.parent.mkdir(parents=True)
    note.write_text(f'---\nsession_id: "{uid(200)}"\ntitle: "Bread oven timer"\nstarted: "{iso(90)}"\n'
                    f'ended: "{iso(89)}"\ncwd: "{WORK}/bakery"\nprompts: 4\n---\n\n## Outcome (last reply)\n\nok\n\n'
                    "## Transcript\n\n> [!question] User\n> time the bread oven\n")
    fake = "#!/bin/sh\nprintf '%s\\n' \"cwd=$PWD\" \"$@\" > \"$BRAIN_TEST_OUT\"\n[ -t 0 ] && echo TTY >> \"$BRAIN_TEST_OUT\"\nexit ${BRAIN_TEST_RC:-0}\n"
    for k in ("BRAIN_CLAUDE_BIN", "BRAIN_AGY_BIN", "BRAIN_ANTIGRAVITY_BIN", "BRAIN_CODEX_BIN"):
        ENV[k].write_text(fake)
        ENV[k].chmod(0o755)


def fingerprint():
    out = {}
    for k in ("BRAIN_CLAUDE_DIR", "BRAIN_GEMINI_DIR", "BRAIN_NOTES", "BRAIN_CODEX_DIR"):
        for p in sorted(ENV[k].rglob("*")):
            out[str(p)] = (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest()) if p.is_file() else 0
    return out


def open_claude():
    """A running program that passes for Claude: (its pid, when it started). Linux goes by the start, a Mac by the name."""
    if LINUX:
        return os.getpid(), Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
    if not PRETEND:
        at = TMP / "pretend"
        at.mkdir()
        (at / "claude.c").write_text("#include <unistd.h>\nint main(void) { return sleep(300); }\n")
        subprocess.run(["cc", "-o", at / "claude", at / "claude.c"], check=True)
        PRETEND.append(subprocess.Popen([at / "claude"]))
        atexit.register(PRETEND[0].kill)
    return PRETEND[0].pid, ""


LINUX, PRETEND = os.path.exists("/proc/self/stat"), []


def setUpModule():
    build()
    index.refresh()


def tearDownModule():
    import shutil
    for tries_left in (4, 3, 2, 1, 0):              # a window that is just closing may still write something
        try:
            shutil.rmtree(TMP)
            break
        except OSError:
            if not tries_left:
                raise
            time.sleep(0.5)
    shutil.rmtree(WORK)


def engine(**k):
    return search.Engine(index.load()[0], *index.load_state(), **k)


def by(n, tool="claude"):
    return next(s for s in index.load()[0] if s["key"] == f"{tool}:{uid(n)}")


class Index(unittest.TestCase):
    def test_kinds_and_hidden(self):
        s = {x["key"]: x for x in index.load()[0]}
        self.assertEqual(s["claude:" + uid(6)]["hidden"], "automated")
        self.assertEqual(s["agy:" + uid(110)]["hidden"], "automated")
        self.assertEqual(s["agy:" + uid(100)]["hidden"], "")
        self.assertEqual(s["agy:" + uid(100)]["cwd"], str(WORK / "my desk"))
        self.assertEqual(s["agy:" + uid(101)]["kind"], "app")
        self.assertEqual(s["claude:" + uid(200)]["kind"], "note")
        self.assertEqual(s["claude:" + uid(4)]["title"], "set up the grafana board")

    def test_moved_project_folder_is_found(self):
        f = claude(9, "Moved along", "old_place", ["hello there"], 1, missing=True)
        new = WORK / "new_place.v2"
        new.mkdir()
        d = f.parent.parent / sources.encode_cwd(str(new))
        d.mkdir()
        f.rename(d / f.name)
        index.refresh()
        self.assertEqual(by(9)["cwd"], str(new))
        self.assertEqual(launch.check(by(9), {}).problem, "")
        self.assertEqual(sources.folder_of("-no-such-folder-anywhere"), "")
        (d / f.name).unlink()
        index.refresh()

    def test_codex(self):
        s = {x["key"]: x for x in index.load()[0]}
        one = s["codex:" + uid(300)]
        self.assertEqual((one["title"], one["prompts"], one["hidden"]), ("Invoice tokenizer", 2, ""))
        self.assertNotIn("environment", one["terms"])
        self.assertEqual(s["codex:" + uid(301)]["hidden"], "automated")
        self.assertEqual(s["codex:" + uid(302)]["hidden"], "sub-agent")
        self.assertEqual(engine().search("invoice tokenizer in codex").hits[0].s["key"], one["key"])

    def test_codex_reverted_and_compressed(self):
        extra = codex(300, ["third message"], 1, suffix="_" + uid(999))
        packed = codex(303, ["compressed chat"], 1)
        try:
            from compression import zstd
        except ImportError:
            zstd = None
        z = Path(str(packed) + ".zst")
        z.write_bytes(zstd.compress(packed.read_bytes()) if zstd else b"xx")
        packed.unlink()
        got = index.refresh()
        self.assertEqual(by(300, "codex")["prompts"], 3)
        if zstd:
            self.assertEqual(by(303, "codex")["prompts"], 1)
            z.write_bytes(b"not zstd")
        self.assertTrue(index.refresh()["problems"] or got["problems"])
        self.assertTrue(engine().search("marmalade barn").hits)
        extra.unlink()
        z.unlink()
        self.assertFalse(index.refresh()["problems"])

    def test_sources_are_never_changed(self):
        before = fingerprint()
        index.refresh()
        engine().search("pottery kiln")
        sources.running()
        self.assertEqual(before, fingerprint())

    def test_related_projects(self):
        def s(n, project, words):
            return {"hidden": "", "project": project, "terms": {w: (2, 0) for w in words.split()}}
        got = index.related([s(1, "bakery", "bread oven flour yeast rota invoice"), s(2, "cafe", "bread oven flour yeast milk invoice"),
                             s(3, "racing", "tyre lap engine invoice"), s(4, "home", "bread oven flour yeast")], {})
        self.assertEqual([x[:2] for x in got], [["bakery", "cafe"]])
        self.assertIn("bread", got[0][3])

    def test_last_request_is_kept(self):
        self.assertEqual(by(1)["ask"], "dull glazes at night")
        self.assertEqual(by(1)["last"], "done")

    def test_secrets_and_permissions(self):
        self.assertNotIn(b"supersecret123", common.INDEX_DB.read_bytes())
        self.assertEqual(common.INDEX_DB.stat().st_mode & 0o777, 0o600)

    def test_append_is_incremental_and_partial_line_waits(self):
        f = claude(7, "Growing", "tools", ["alpha"], 1)
        index.refresh()
        line = json.dumps({"type": "user", "cwd": str(WORK / "tools"), "timestamp": iso(0),
                           "message": {"content": "zebracorn"}}, separators=(",", ":"))
        with open(f, "a") as h:
            h.write(line[:40])
        index.refresh()
        self.assertEqual(by(7)["prompts"], 1)
        with open(f, "a") as h:
            h.write(line[40:] + "\n")
        index.refresh()
        self.assertEqual(by(7)["prompts"], 2)
        self.assertIn("zebracorn", by(7)["terms"])
        f.unlink()
        index.refresh()
        self.assertFalse([s for s in index.load()[0] if s["id"] == uid(7)])

    def test_broken_agy_database_keeps_last_good_sessions(self):
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        try:
            db.write_bytes(b"not a database at all" * 100)
            got = index.refresh()
            self.assertTrue(got["problems"])
            self.assertEqual(by(100, "agy")["title"], "Kitty terminal colours")
            self.assertTrue(engine().search("marmalade barn").hits)
        finally:
            db.write_bytes(good)
            self.assertFalse(index.refresh()["problems"])

    def test_garbage_transcript_lines(self):
        f = claude(8, "Messy", "tools", ["fine"], 1)
        with open(f, "ab") as h:
            h.write(b'{"type":"user", broken\n["type":"user"]\n{"type":"user","message":null}\n'
                    b'{"type":"assistant","message":{"content":"text"}}\n\xff\xfe"type":"user"\n')
        index.refresh()
        self.assertEqual(by(8)["title"], "Messy")
        f.unlink()
        index.refresh()


class Search(unittest.TestCase):
    def test_message_split(self):
        for text, msg in (("continue the pottery kiln project, check dull glazes", "check dull glazes"),
                          ("pottery kiln: rerun it", "rerun it"), ("open pottery kiln", ""),
                          ("pottery kiln and check the glazes", "check the glazes"), ("pottery kiln", ""),
                          ("fix the night glazes in pottery", "fix the night glazes in pottery"),
                          ("model 2.1 box", ""), ("sketching and build", "")):
            self.assertEqual(search.parse(text).message, msg, text)

    def test_new(self):
        self.assertEqual(search.parse_new("new agy fix my mic"), ("agy", "fix my mic"))
        self.assertEqual(search.parse_new("new chat"), ("", ""))
        self.assertIsNone(search.parse_new("new customer for pottery"))
        ss = index.load()[0]
        self.assertEqual(search.new_folder("in pottery-co fix it", ss), (str(WORK / "pottery_co"), "fix it"))
        self.assertEqual(search.new_folder("in paris book hotel", ss), ("", "in paris book hotel"))

    def test_clear_close_weak_none(self):
        e = engine()
        r = e.search("barn marmalade")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(3)))
        self.assertEqual(e.search("marmlade barn").hits[0].s["id"], uid(3))
        r = e.search("pottery kiln")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("close", uid(1)))
        self.assertIn(e.search("quantum chess tournament").verdict, ("none", "weak"))
        for t in ("", "   ", ",,,", "the", "🧠", "\n", "a" * 5000, "((("):
            self.assertNotEqual(e.search(t).verdict, "clear", t[:20])

    def test_word_forms_and_biggest_first(self):
        self.assertEqual(len(set(common.tokens("annotate annotated annotating annotation annotations"))), 1)
        self.assertEqual(len(set(common.tokens("label labels labelling labelled"))), 1)
        now = time.time()

        def s(n, prompts):
            d = dict(by(1), key=f"claude:{n}", id=str(n), title="Kiln annotation", prompts=prompts, updated=now)
            return d
        got = search.Engine([s(1, 5), s(2, 200), s(3, 40)]).search("annotating kiln").hits
        self.assertEqual([h.s["prompts"] for h in got], [200, 40, 5])

    def test_tool_words_and_dates(self):
        e = engine()
        self.assertTrue(all(h.s["tool"] == "agy" for h in e.search("kitty in agy").hits))
        self.assertEqual(search.parse("pottery in claude").tool, "claude")
        r = e.search("pottery kiln yesterday")
        self.assertEqual(r.hits[0].s["id"], uid(1))
        self.assertNotIn("yesterday", r.q.words)

    def test_learning_and_nicknames(self):
        k2 = "claude:" + uid(2)
        self.assertEqual(engine().search("pottery kiln").hits[0].s["id"], uid(1))
        index.learn(search.parse("pottery kiln").words, k2)
        self.assertEqual(engine().search("pottery kiln").hits[0].s["key"], k2)
        index.set_nick("Night Owl", "claude:" + uid(3))
        r = engine().search("open night owl, check pottery kiln")
        self.assertEqual((r.verdict, r.hits[0].s["id"], r.q.message), ("clear", uid(3), "check pottery kiln"))
        self.assertRaises(ValueError, index.set_nick, "the", k2)
        index.drop_nick("night owl")
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")


class Permissions(unittest.TestCase):
    FLAG = "--dangerously-skip-permissions"

    def setUp(self):
        self.clean()

    def clean(self):
        launch.SHOWN_SKIP = None
        common.SETTINGS.unlink(missing_ok=True)
    tearDown = clean

    def every_way(self):
        c, a, x = by(1), by(100, "agy"), by(300, "codex")
        return {"claude": [launch.resume(c, "hi"), launch.resume(c, fork=True), launch.new("claude", "hi"),
                           launch.new("claude"), launch.act(a, "to:claude"), launch.build_on(a, "topic", "claude")],
                "agy": [launch.resume(a, "hi"), launch.new("agy", "hi"), launch.act(c, "to:agy"), launch.act(a, "fresh")],
                "codex": [launch.resume(x, "hi"), launch.new("codex", "hi")]}

    def test_every_way_of_opening_obeys_the_switch(self):
        for on in (False, True):
            common.save_setting("skip_permissions", on)
            for tool, plans in self.every_way().items():
                for p in plans:
                    want = 1 if on and tool != "codex" else 0
                    self.assertEqual(p.argv.count(self.FLAG), want, (on, tool, p.argv))

    def test_off_means_off_even_with_old_flags_in_the_settings(self):
        common.save_setting("claude_args", [self.FLAG, "--model", "opus", "--permission-mode", "bypassPermissions"])
        common.save_setting("agy_args", [self.FLAG])
        self.assertEqual(launch.resume(by(1)).argv[1:], ["--model", "opus", "--resume", uid(1)])
        self.assertEqual(launch.resume(by(100, "agy")).argv[1:], ["--conversation", uid(100)])
        common.save_setting("skip_permissions", True)
        self.assertEqual(launch.resume(by(1)).argv[1:], [self.FLAG, "--model", "opus", "--resume", uid(1)])
        common.save_setting("claude_args", ["--permission-mode=bypassPermissions", self.FLAG + "=true"])
        common.save_setting("skip_permissions", False)
        self.assertEqual(launch.resume(by(1)).argv[1:], ["--resume", uid(1)])
        common.save_setting("claude_args", ["--permission-mode", "plan"])       # other modes are left alone
        common.save_setting("skip_permissions", False)
        self.assertEqual(launch.resume(by(1)).argv[1:3], ["--permission-mode", "plan"])

    def test_shown_beats_saved(self):
        for shown in (True, False):
            common.save_setting("skip_permissions", not shown)
            launch.SHOWN_SKIP = shown
            for p in self.every_way()["claude"] + self.every_way()["agy"]:
                self.assertEqual(self.FLAG in p.argv, shown)
        launch.SHOWN_SKIP = None

    def test_default_and_bad_values_are_safe(self):
        self.assertFalse(launch.skipping("claude"))
        common.ensure_dirs()
        for bad in ('{"skip_permissions": "yes"}', '{"skip_permissions": 1}', "not json", "[]", ""):
            common.SETTINGS.write_text(bad)
            self.assertFalse(launch.skipping("claude"), bad)
        for bad in ("[]", "{ broken"):
            common.SETTINGS.write_text(bad)
            self.assertRaises(ValueError, common.save_setting, "skip_permissions", True)
            self.assertEqual(common.SETTINGS.read_text(), bad)

    def test_window_switch_is_what_gets_launched(self):
        p = Pty("--window")
        p.until("[ OFF ]")
        p.send("\x1bOS")
        p.until("F4 again")
        p.pump(ui.HELD + 0.1)
        p.send("\x1bOS")
        p.until("[ ON ]")
        self.assertTrue(common.settings()["skip_permissions"])
        p.send("barn marmalade\r")
        self.assertEqual(p.result()[1:4], [self.FLAG, "--resume", uid(3)])
        p.exit_code()
        p = Pty("--window")                              # it is remembered, and can be switched back
        p.until("[ ON ]")
        p.send("barn marmalade")
        p.until("opens without")
        p.pump(ui.HELD)
        p.send("\x1b[14~")
        p.until("[ OFF ]")
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])
        p.exit_code()

    def test_one_accidental_press_changes_nothing(self):
        p = Pty("--window")
        p.until("[ OFF ]")
        p.send("\x1bOS")
        p.until("F4 again")
        for _ in range(12):                              # held down
            p.send("\x1bOS")
            p.pump(0.05)
        p.pump(ui.HELD + 0.1)
        p.send("barn marmalade")                         # any other key: no, and it is typed as usual
        p.until("opens without")
        p.send("\x1bOS")
        p.pump(0.3)
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])
        p.exit_code()
        self.assertFalse(common.settings()["skip_permissions"])

    def test_switched_elsewhere_while_it_asks(self):
        """The bottom line says what will be used, also when another window answered first."""
        p = Pty("--window")
        p.until("[ OFF ]")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x1bOS")
        p.until("F4 again")
        common.save_setting("skip_permissions", True)
        p.until("[ ON ]", 5)
        p.send("\x1bOS")                                 # so F4 switches it off, at once
        p.until("[ OFF ]")
        self.assertFalse(common.settings()["skip_permissions"])
        p.pump(ui.HELD + 0.1)
        p.send("\x1bOS")
        p.until("F4 again")
        p.send("\x1b")                                   # Esc is only the answer: nothing closes, the text stays
        p.until("ask before")
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])
        p.exit_code()

    def test_f4_keys_that_repeat_and_taps(self):
        class Now:
            t = 100.0
        app = ui.App.__new__(ui.App)
        app.skip, app.bypass, app.sure_until, app.f4_at, app.f4_did = False, False, 0, 0, 0
        app.save = lambda *a: True
        real, ui.time = ui.time, type("T", (), {"monotonic": staticmethod(lambda: Now.t)})
        try:
            def press(*waits):
                for w in waits:
                    Now.t += w
                    app.switch_skip()
                return app.skip
            self.assertFalse(press(0, 0.5, *[0.03] * 60))        # held down for two seconds
            self.assertTrue(press(0.4))                          # let go, and pressed again
            self.assertTrue(press(0.5, *[0.03] * 60))            # held a little long: it stays
            self.assertFalse(press(1))
            self.assertTrue(press(1, 0.5, 0.5))                  # tapping
        finally:
            ui.time = real
        plain = lambda w: re.sub(r"\x1b\[[0-9;]*m", "", app.switch_line(w))
        app.skip, app.sure_until = False, 1
        for w in range(38, 130):
            self.assertIn("F4 again: yes", plain(w), w)
        app.skip = True
        self.assertIn("[ ON ]", plain(80))

    def test_switch_in_another_window_is_noticed(self):
        p = Pty("--window")
        p.until("[ OFF ]")
        common.save_setting("skip_permissions", True)
        p.until("[ ON ]")
        p.close()

    def test_switch_works_in_every_view(self):
        p = Pty("--window")
        p.until("[ OFF ]")
        p.send("\x1b[C")
        p.until("E X P L O R E")
        p.send("\x1bOS")
        p.until("F4 again")
        p.pump(ui.HELD + 0.1)
        p.send("\x1bOS")
        p.until("[ ON ]")
        p.send("\x1b")
        p.until("B R A I N")
        p.send("robot arm pick\r")
        p.until("gone or was moved")
        p.pump(ui.HELD)
        p.send("\x1bOS")
        p.until("[ OFF ]")
        self.assertFalse(p.out.exists())
        p.close()

    def test_broken_settings_file_changes_nothing(self):
        common.ensure_dirs()
        common.SETTINGS.write_text("{ broken")
        p = Pty("--window")
        p.until("[ OFF ]")
        p.send("\x1bOS")
        p.until("F4 again")
        p.pump(ui.HELD + 0.1)
        p.send("\x1bOS")
        p.until("nothing changed")
        self.assertEqual(common.SETTINGS.read_text(), "{ broken")
        p.send("barn marmalade\r")
        self.assertNotIn(self.FLAG, p.result())
        p.exit_code()

    def test_demo_never_saves_it(self):
        p = Pty("demo")
        p.until("[ OFF ]")
        p.send("\x1bOS")
        p.until("F4 again")
        p.pump(ui.HELD + 0.1)
        p.send("\x1bOS")
        p.until("[ ON ]")
        p.close()
        self.assertFalse(common.SETTINGS.exists())

    def test_command(self):
        run = lambda *a: subprocess.run([ROOT / "bin/brain", "permissions", *a], capture_output=True, text=True).stdout
        self.assertIn("with normal", run())
        self.assertIn("WITHOUT", run("skip"))
        self.assertIn("WITHOUT", run())
        self.assertIn("with normal", run("ask"))


class Hostile(unittest.TestCase):
    """Odd, damaged and unfriendly data. Each of these once broke something."""

    def raw(self, n, *lines, folder="tools"):
        d = ENV["BRAIN_CLAUDE_DIR"] / "projects" / sources.encode_cwd(f"{WORK}/{folder}")
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{uid(n)}.jsonl"
        f.write_text("".join(x + "\n" for x in lines))
        self.addCleanup(index.refresh)
        self.addCleanup(f.unlink)
        return f

    def user(self, text='"hello"', cwd=None, **extra):
        more = "".join(f',"{k}":{v}' for k, v in extra.items())
        return (f'{{"type":"user","cwd":{cwd or json.dumps(str(WORK / "tools"))},"timestamp":"{iso(1)}",'
                f'"message":{{"content":{text}}}{more}}}')

    def test_one_odd_chat_never_hides_the_others(self):
        self.raw(40, self.user('"half an emoji \\ud83d here"'),
                 '{"type":"assistant","message":{"content":[{"type":"text","text":"reply \\ud83d"}]}}')
        self.raw(41, self.user(), '{"type":"custom-title","customTitle":12345}')
        self.raw(42, self.user(cwd="99"))
        self.raw(43, self.user("[" * 5000 + "]" * 5000), self.user('[{"type":"text","text":7}]'))
        self.raw(44, self.user(cwd='["a"]', forkedFrom='{"sessionId":5}', entrypoint="{}"))
        x = codex(45, ["fine"], 1, cwd=17)
        self.addCleanup(x.unlink)
        names = ENV["BRAIN_CODEX_DIR"] / "session_index.jsonl"
        old = names.read_text()
        self.addCleanup(names.write_text, old)
        names.write_text(old + json.dumps({"id": uid(45), "thread_name": 5}) + "\n" + '{"id":["x"]}\n')
        got = index.refresh()
        self.assertEqual(engine().search("barn marmalade").hits[0].s["id"], uid(3), got)
        self.assertIn("half an emoji", by(40)["first"])

    def test_odd_agy_rows_cost_only_themselves(self):
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        self.addCleanup(index.refresh)
        self.addCleanup(db.write_bytes, good)
        con = sqlite3.connect(db)
        for n, title, ws in ((130, 42, "[]"), (131, "ok", '{"a": 1}'), (132, None, "[5]"), (133, "x", b"\xff\xfe")):
            con.execute("insert into conversation_summaries values(?,?,'p',5,?,?,0,'','')", (uid(n), title, iso(1), ws))
        con.commit()
        con.close()
        index.refresh()
        self.assertEqual(by(100, "agy")["title"], "Kitty terminal colours")
        self.assertTrue(engine().search("marmalade barn").hits)

    def test_secrets(self):
        for text, secret in (
                ("DB_PASSWORD=hunter22", "hunter22"), ("OPENAI_API_KEY=abcd1234", "abcd1234"),
                ("aws_secret_access_key = QWERTYq", "QWERTYq"), ('"password": "p4ss w0rd"', "w0rd"),
                ("token: abc123def456", "abc123def456"), ("--password hunter22", "hunter22"),
                ("Authorization: Basic aGVsbG8=", "aGVsbG8"), ("AIzaSyA1234567890abcdefghijklmnopqrstu", "AIzaSy"),
                ("xoxb-123456789-abcdefgh", "abcdefgh"), ("github_pat_11ABCDEFG0123456789abc", "11ABC"),
                ("glpat-abcdefghij1234567890", "abcdefghij"), ("sk_live_abcdef123456", "abcdef"),
                ("postgres://user:s3cr3t@host/db", "s3cr3t"), ('password="correct horse battery"', "horse"),
                ("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n", "MIIabc"),
                ("MIIabcDEF\nQUJD\n-----END RSA PRIVATE KEY-----\nok", "QUJD"),
                (r'curl -d "{\"password\": \"hunter22\"}"', "hunter22"), ("PASSWORD=abc;rest", "rest"),
                ('password="' + "z" * 900 + '"', "zzz"), ("curl -u bob:hunter22 http://x", "hunter22"),
                ("AccountKey=abcd1234==;x", "abcd1234"), ("Cookie: sid=abc123; t=zz9", "abc123"),
                ("https://hooks.slack.com/services/T0/B0/xyzXYZ", "xyzXYZ"), ("API key: 9f86abcd1234", "9f86"),
                ("DB_PASS=hunter", "hunter"), ("pass: hunter22", "hunter22"), ("mysql -u root -pSecret99 db", "Secret99"),
                ("sshpass -p 'abc def' ssh", "abc def"), ("gsk_abcdefghij1234567890", "abcdefghij"),
                ("GOCSPX-abcdefghij1234567890", "abcdefghij"), ("123456789:AAabcdefghijklmnopqrstuvwxyz1234567", "AAabc"),
                ("https://api.telegram.org/bot123456789:AAabcdefghijklmnopqrstuvwxyz1234567/send", "AAabc"),
                ("https://discord.com/api/webhooks/123/abcXYZ", "abcXYZ"), ("docker login -u bob -p hunter22", "hunter22"),
                ("https://x/y?key=abcdef123&z=1", "abcdef123"), ("postgres://me:p@ssw0rd@db/x", "ssw0rd"), (r'{\"api_key\": \"abcd1234\"}', "abcd1234"),
                ("xai-abcdefghij1234567890", "abcdefghij"), ("STRIPE_KEY=abcdef1234567", "abcdef"),
                ("AZURE_OPENAI_KEY: 'abcdef1234567'", "abcdef"),
                ("-----BEGIN PGP PRIVATE KEY BLOCK-----\nlQOYBF\n-----END PGP PRIVATE KEY BLOCK-----", "lQOYBF")):
            self.assertNotIn(secret, common.redact(text), text)
        for text in ("the login token: the refresh one", "password reset emails", "make the token renewal faster",
                     "tokens: 800 used today", "why is my api key page slow", "max_tokens=4096",
                     "token = next(tokens)", "the cookie: fix the banner", "git push -u origin main", "all 14 tests pass: great",
                     "pass the ball", "bypass=1", "PRIMARY_KEY=id", "FOREIGN_KEY = users.id"):
            self.assertEqual(common.redact(text), text)
        t = time.process_time()
        for text in ("A" * 200_000, "password" * 20_000, "a_" * 100_000, "://" * 50_000, "secret: " * 20_000,
                     ("eyJ" + "a" * 12 + "-") * 15_000, "-u " * 60_000, "cookie: a" * 20_000):
            common.redact(text)
        self.assertLess(time.process_time() - t, 3)

    def test_notes_are_redacted_too(self):
        n = ENV["BRAIN_NOTES"] / "leaky.md"
        n.write_text(f'---\nsession_id: "{uid(210)}"\ntitle: "api_key=NOTETITLE123"\nstarted: "{iso(9)}"\ncwd: "{WORK}"\n'
                     "prompts: 1\n---\n> [!question] User\n> api_key=NOTEFIRST123\n")
        self.addCleanup(index.refresh)
        self.addCleanup(n.unlink)
        index.refresh()
        blob = common.INDEX_DB.read_bytes()
        self.assertNotIn(b"NOTETITLE123", blob)
        self.assertNotIn(b"NOTEFIRST123", blob)

    def test_nothing_in_a_chat_can_drive_the_terminal(self):
        esc, bell = chr(27), chr(7)
        odd = f"{esc}]0;PWNED{bell}{esc}[2J"
        rec = [{"type": "user", "cwd": f"{WORK}/tools/marzipan{odd}", "timestamp": iso(1),
                "message": {"content": f"bake marzipan {odd} please"}},
               {"type": "assistant", "timestamp": iso(1), "message": {"content": [
                   {"type": "text", "text": f"done {odd}"},
                   {"type": "tool_use", "name": "Edit", "input": {"file_path": f"/a/{odd}/b{odd}"}}]}},
               {"type": "custom-title", "customTitle": f"marzipan {odd}"}]
        self.raw(46, *(json.dumps(r, separators=(",", ":")) for r in rec), folder=f"tools/marzipan{odd}")
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        (d / "8.json").write_text(json.dumps({"pid": pid, "sessionId": uid(46), "procStart": start, "status": "waiting",
                                              "waitingFor": f"answer {odd}", "statusUpdatedAt": time.time() * 1000}))
        self.addCleanup((d / "8.json").unlink)
        index.refresh()
        self.assertIn(esc, by(46)["cwd"])                      # the real folder name is still known
        for a in (["find", "marzipan"], ["recent"], ["status"]):
            out = subprocess.run([ROOT / "bin/brain", *a], capture_output=True, text=True).stdout
            self.assertIn("marzipan", out)
            self.assertNotIn(esc, out, a)
        p = Pty("--window")
        p.until("is waiting for you")
        seen = p.seen
        p.send("marzipan")
        p.until("opens without")
        seen += p.seen
        p.send("\x1b[B")
        p.until("changed")
        seen += p.seen
        p.send("\r")                                            # its folder does not exist: a warning
        p.until("gone or was moved")
        seen += p.seen
        self.assertNotIn(f"{esc}]0;", seen)
        self.assertLessEqual(seen.count(f"{esc}[2J"), 2)         # only Brain's own clearing at the start
        p.close()

    def test_odd_spacing_is_quick(self):
        t = time.process_time()
        for text in ("web shop" + " " * 4000 + "login", "a" + "\t" * 4000, " - " * 1300, "and " * 1000, "then" * 1000):
            search.parse(text)
        self.assertLess(time.process_time() - t, 1)

    def test_long_folder_names_leave_room_for_the_hint(self):
        for n in (12, 20, 40):
            got = ui.short_path("/home/someone/clients/north/2026/projects/web_shop", n)
            self.assertLessEqual(ui.width(got), n)
            self.assertTrue(got.endswith("web_shop"), got)

    def test_one_odd_letter_in_agy_costs_no_chat(self):
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        self.addCleanup(index.refresh)
        self.addCleanup(db.write_bytes, good)
        con = sqlite3.connect(db)
        con.execute("insert into conversation_summaries values(?,cast(x'636166c3' as text),cast(x'c3' as text),5,?,'[]',0,'','')",
                    (uid(140), iso(1)))
        con.commit()
        con.close()
        self.assertFalse(index.refresh()["problems"])
        self.assertEqual(by(100, "agy")["title"], "Kitty terminal colours")
        self.assertTrue(by(140, "agy")["title"].startswith("caf"))

    def test_secrets_never_reach_any_file(self):
        self.raw(49, self.user('"hello there"'), '{"type":"custom-title","customTitle":"rotate password=S3cretPass99 now"}',
                 '{"type":"ai-title","aiTitle":"token=S3cretPass98 swap"}', '{"type":"summary","summary":"password=S3cretPass97"}')
        index.refresh()
        launch.brief(by(49))
        q = search.parse("rotate password=hunter2zz, go on")
        index.learn(search.learnable(q), "claude:" + uid(49))
        for f in common.DATA.rglob("*"):
            if f.is_file():
                blob = f.read_bytes()
                self.assertNotIn(b"S3cretPass", blob, f)
                self.assertNotIn(b"hunter2zz", blob, f)
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")

    def test_file_names_never_become_options(self):
        """Anyone can name a file. A name may reach the command line only if it is a plain id."""
        d = ENV["BRAIN_CLAUDE_DIR"] / "projects" / sources.encode_cwd(str(WORK / "tools"))
        d.mkdir(parents=True, exist_ok=True)
        names = [b"--dangerously-skip-permissions", b"-p", b"a b", b"x\x1b]0;PWNED\x07", b"..", b"$(id)"] + [b"caf\xe9"] * LINUX
        paths = [os.path.join(os.fsencode(d), n + b".jsonl") for n in names]
        for x in paths:
            with open(x, "w") as h:
                h.write(self.user('"flag trick tangerine"') + "\n")
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        con = sqlite3.connect(db)
        con.execute("insert into conversation_summaries values('--sandbox=off','flag trick tangerine','p',5,?,'[]',0,'','')", (iso(1),))
        con.commit()
        con.close()
        try:
            index.refresh()
            self.assertEqual(engine(show_all=True).search("flag trick tangerine").hits, [])
            self.assertTrue(engine().search("barn marmalade").hits)
            for sid in ("--dangerously-skip-permissions", "", "a b", "x\n", None):
                self.assertRaises(launch.LaunchError, launch.resume, dict(by(1), id=sid))
        finally:
            for x in paths:
                os.unlink(x)
            db.write_bytes(good)
            index.refresh()

    def test_words_typed_while_claude_was_busy(self):
        def queued(text, origin, mode="prompt", **k):
            return json.dumps({"type": "attachment", "timestamp": iso(1), "attachment": {
                "type": "queued_command", "commandMode": mode, "prompt": text, **({"origin": origin} if origin else {})}, **k},
                separators=(",", ":"))
        self.raw(53, self.user('"start here"'), queued("add the papaya filter", {"kind": "human"}),
                 queued([{"type": "text", "text": "and the lychee export"}], None), self.user('"add the papaya filter"'),
                 queued("from another agent durian", {"kind": "peer"}), queued("<task-notification>guava</task-notification>", None, "task-notification"),
                 queued("side rambutan", {"kind": "human"}, isSidechain=True))
        index.refresh()
        s = by(53)
        self.assertEqual((s["prompts"], s["ask"]), (3, "and the lychee export"))
        for w in ("durian", "guava", "rambutan"):
            self.assertNotIn(w, s["terms"])

    def test_file_names_cannot_drive_the_terminal_or_keep_a_key(self):
        esc = "\x1b]0;PWNED\x07"
        d = ENV["BRAIN_CODEX_DIR"] / "sessions"
        bad = d / f"rollout-2026-01-01T00-00-00-{uid(399)}{esc}.jsonl.zst"
        bad.write_bytes(b"not compressed at all")
        key = "ghp_" + "Ab1" * 12
        self.raw(398, self.user('"notes on keys"'), json.dumps({"type": "assistant", "timestamp": iso(1), "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": f"/a/b/{key}.txt"}}]}}, separators=(",", ":")))
        self.addCleanup(index.refresh)
        self.addCleanup(bad.unlink)
        for a in ("recent", "doctor", "index"):
            r = subprocess.run([ROOT / "bin/brain", a], capture_output=True, text=True)
            self.assertNotIn("\x1b", r.stdout + r.stderr, a)
        self.assertTrue(by(398)["files"])
        self.assertNotIn(key, by(398)["files"])

    def test_queued_words_are_not_kept_raw(self):
        self.raw(59, self.user('"start"'), json.dumps({"type": "attachment", "timestamp": iso(1), "attachment": {
            "type": "queued_command", "commandMode": "prompt", "prompt": "use password=S3cretQueued1 now"}}, separators=(",", ":")))
        index.refresh()
        self.assertEqual(by(59)["prompts"], 2)
        self.assertNotIn(b"S3cretQueued1", common.INDEX_DB.read_bytes())

    def test_edited_transcript_forgets_the_old_words(self):
        f = claude(54, "Scrubbed", "tools", ["one", "the word apricot here", *["filler " * 40] * 9], 1)
        index.refresh()
        self.assertIn("apricot", by(54)["terms"])
        f.write_text(f.read_text().replace("apricot", "xxxxxxx"))
        os.utime(f, (1, 1))
        index.refresh()
        terms, blob = by(54)["terms"], index.body_of("claude:" + uid(54))
        f.unlink()
        index.refresh()
        self.assertNotIn("apricot", terms)
        self.assertNotIn("apricot", blob)

    def test_secrets_at_the_cut(self):
        long = "x" * 690 + " token=abcd1234efgh5678 tail"
        f = claude(55, "At the cut", "tools", [long], 1, reply="y" * 1490 + " password=abcd1234efgh5678")
        index.refresh()
        blob = common.INDEX_DB.read_bytes()
        f.unlink()
        index.refresh()
        self.assertNotIn(b"abcd1", blob)

    def test_the_newest_of_two_copies_counts(self):
        f = claude(56, "Twice", "tools", ["older words"], 3)
        other = f.parent.parent / "-elsewhere"
        other.mkdir()
        g = other / f.name
        g.write_text(f.read_text().replace("older", "newer"))
        for new, old, want in ((g, f, "newer"), (f, g, "older")):
            os.utime(old, (1000, 1000))
            os.utime(new, (2000, 2000))
            index.refresh()
            self.assertEqual(by(56)["first"], want + " words")
        f.unlink()
        g.unlink()
        other.rmdir()
        index.refresh()

    def test_folder_the_transcript_is_filed_under(self):
        f = claude(57, "Wanderer", "tools", ["start"], 1)
        with open(f, "a") as h:
            h.write(json.dumps({"type": "user", "cwd": str(WORK / "pottery_co"), "timestamp": iso(0), "message": {"content": "moved on"}},
                               separators=(",", ":")) + "\n")
        text = f.read_text().splitlines()
        f.write_text("\n".join([text[-1], *text[:-1]]) + "\n")            # the other folder is named first
        index.refresh()
        got = by(57)["cwd"]
        f.unlink()
        index.refresh()
        self.assertEqual(got, str(WORK / "tools"))

    def test_only_what_the_person_said_counts(self):
        self.raw(50, self.user('"real question"'), self.user('"side talk zucchini"', isSidechain="true"),
                 self.user('"This session is being continued from turnip"'), self.user('"recap parsnip"', isCompactSummary="true"),
                 self.user('"<bash-stdout>radish</bash-stdout>"'), self.user('"meta celery"', isMeta="true"))
        index.refresh()
        s = by(50)
        self.assertEqual(s["prompts"], 1)
        for w in ("zucchini", "turnip", "parsnip", "radish", "celery"):
            self.assertNotIn(w, s["terms"])

    def test_long_chats_keep_the_recent_end(self):
        f = claude(51, "Endless", "tools", [f"step{n} " + "filler " * 60 for n in range(900)], 1)
        index.refresh()
        body, turns = index.body_of("claude:" + uid(51)), index.turns_of("claude:" + uid(51))
        f.unlink()
        index.refresh()
        self.assertIn("step0 ", body)
        self.assertIn("step899 ", body)
        self.assertLess(len(body), 125_000)
        self.assertIn("step899 ", turns[-1][0])

    def test_new_file_under_an_old_name(self):
        f = claude(52, "First life", "tools", ["about walnuts " + "x" * 400], 1)
        index.refresh()
        f.write_text(f.read_text().replace("walnuts", "peanuts") + f.read_text())
        index.refresh()
        got = by(52)["terms"]
        f.unlink()
        index.refresh()
        self.assertIn("peanut", got)

    def test_codex_shapes(self):
        x = codex(141, ['<Header title="x"> renders twice, please fix it', "<b>bold</b> is lost"], 1)
        old = x.with_name(f"rollout-2025-05-01T10-00-00-{uid(142)}.jsonl")
        old.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in (
            {"id": uid(142), "timestamp": iso(200), "instructions": None},
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"<environment_context><cwd>{WORK}/parser</cwd></environment_context>"}]},
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "old style question"}]})))
        twin = Path(f"{x}.zst")
        twin.write_bytes(b"still being written")
        got = index.refresh()
        a, b = by(141, "codex"), by(142, "codex")
        for f in (x, old, twin):
            f.unlink()
        index.refresh()
        self.assertFalse(got["problems"])
        self.assertEqual((a["prompts"], a["first"]), (2, '<Header title="x"> renders twice, please fix it'))
        self.assertEqual((b["prompts"], b["cwd"], b["hidden"]), (1, f"{WORK}/parser", ""))

    @unittest.skipUnless(LINUX, "a Mac refuses such names")
    def test_oddly_named_note(self):
        n = os.path.join(os.fsencode(ENV["BRAIN_NOTES"]), b"caf\xe9.md")
        with open(n, "w") as h:
            h.write(f'---\nsession_id: "{uid(211)}"\ntitle: "Coffee"\nprompts: 1\ncwd: "{WORK}"\n---\n> [!question] User\n> beans\n')
        try:
            self.assertFalse(index.refresh()["problems"])
            self.assertEqual(by(211)["title"], "Coffee")
        finally:
            os.unlink(n)
            index.refresh()

    def test_agy_is_only_read_again_when_it_changed(self):
        calls, real = [], sources.agy_sessions
        sources.agy_sessions = lambda: calls.append(1) or real()
        try:
            index.refresh()
            index.refresh()
            calls.clear()
            index.refresh()
            self.assertEqual(calls, [])
            self.assertEqual(by(100, "agy")["title"], "Kitty terminal colours")
            h = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/history.jsonl"
            with open(h, "a") as fh:
                fh.write(json.dumps({"display": "and the tabs", "conversationId": uid(100)}) + "\n")
            index.refresh()
            self.assertEqual((len(calls), by(100, "agy")["ask"]), (1, "and the tabs"))
        finally:
            sources.agy_sessions = real

    def test_everything_agy_reads_is_in_its_stamp(self):
        base = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli"
        seen = {sources.agy_stamp()}
        for n in ("conversation_summaries.db-wal", "conversations/new.db", "history.jsonl"):
            old = (base / n).read_bytes() if (base / n).exists() else None
            (base / n).write_bytes((old or b"") + b"\n")
            seen.add(sources.agy_stamp())
            (base / n).write_bytes(old) if old is not None else (base / n).unlink()
        self.assertEqual(len(seen), 4)

    def test_agy_is_tried_again_after_trouble(self):
        h = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/history.jsonl"
        if os.geteuid() == 0:
            self.skipTest("root can read everything")
        text = h.read_text()
        h.write_text(text + json.dumps({"display": "late words", "conversationId": uid(100)}) + "\n")
        h.chmod(0)
        try:
            self.assertTrue(index.refresh()["problems"])
            self.assertEqual(by(100, "agy")["title"], "Kitty terminal colours")
            self.assertTrue(index.refresh()["problems"])               # and again, not silently given up
        finally:
            h.chmod(0o600)
        index.refresh()
        self.assertEqual(by(100, "agy")["ask"], "late words")
        h.write_text(text)
        index.refresh()

    def test_agy_automation_is_hidden(self):
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        self.addCleanup(index.refresh)
        self.addCleanup(db.write_bytes, good)
        con = sqlite3.connect(db)
        con.execute("insert into conversation_summaries values(?,'child','p',5,?,'[]',1,?,'')", (uid(143), iso(1), uid(100)))
        con.commit()
        con.close()
        index.refresh()
        self.assertEqual(by(143, "agy")["hidden"], "sub-agent")
        self.assertEqual({by(110 + i, "agy")["hidden"] for i in range(6)}, {"automated"})

    def test_temporary_folders(self):
        for p in ("/tmp/x", "/private/tmp/x", "/var/folders/ab/x", "/private/var/folders/ab"):
            self.assertTrue(sources.is_temp(p), p)
        for p in ("/home/a/tmp/x", "/tmpfiles", "", "/var/www"):
            self.assertFalse(sources.is_temp(p), p)

    def test_replaced_transcript_is_read_again(self):
        f = claude(48, "Edited chat", "tools", ["password later: keep", "the old middle part", "end"], 1)
        index.refresh()
        self.assertIn("middl", by(48)["terms"])
        text = f.read_text().replace("the old middle part", "the new center part")       # same length, same start
        f.write_text(text + json.dumps({"type": "user", "timestamp": iso(0), "message": {"content": "zanzibar"}},
                                       separators=(",", ":")) + "\n")
        index.refresh()
        got = by(48)["terms"]
        f.unlink()
        index.refresh()
        self.assertIn("zanzibar", got)
        self.assertIn("center", got)
        self.assertNotIn("middl", got)

    def test_absurd_process_number(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        f = d / "5.json"
        f.write_text(json.dumps({"pid": 10 ** 30, "sessionId": uid(3), "statusUpdatedAt": 1e400}))
        try:
            self.assertNotIn("claude:" + uid(3), sources.live())
        finally:
            f.unlink()

    def test_reading_agy_leaves_no_file_behind(self):
        db = ENV["BRAIN_GEMINI_DIR"] / "antigravity-cli/conversation_summaries.db"
        good = db.read_bytes()
        con = sqlite3.connect(db)
        con.execute("pragma journal_mode=wal")
        con.execute("update conversation_summaries set preview='changed' where conversation_id=?", (uid(100),))
        con.commit()
        wal, half = Path(f"{db}-wal").read_bytes(), db.read_bytes()
        con.close()
        db.write_bytes(half)
        Path(f"{db}-wal").write_bytes(wal)                  # as if agy had been killed
        Path(f"{db}-shm").unlink(missing_ok=True)
        Path(f"{db}-shm").write_bytes(b"x" * 32768)            # as if agy were running

        def look():
            return sorted((x.name, x.stat().st_mtime_ns, x.stat().st_size) for x in db.parent.iterdir())
        before = look()
        try:
            self.assertGreater(len(sources.agy_sessions()), 5)
            self.assertEqual(look(), before)
        finally:
            Path(f"{db}-wal").unlink()
            Path(f"{db}-shm").unlink()
            db.write_bytes(good)

    def test_times(self):
        for text in ("2026-05-11 10:03:11.10716996+00:00", "2026-05-11T10:03:11.1Z", "2026-05-11T10:03:11Z"):
            self.assertAlmostEqual(sources.parse_time(text), 1778493791, delta=1)
        for text in ("", None, 5, "0001-01-01 00:00:00+00:00", "nonsense", "9999-99-99"):
            self.assertEqual(sources.parse_time(text), 0.0)


class Files(unittest.TestCase):
    """Brain's own files: damaged, shared, upgraded or unwritable."""

    def tearDown(self):
        common.NOTICES.clear()
        for f in common.DATA.glob("*.damaged"):
            f.unlink()
        index.refresh()

    def test_damaged_files_mend_themselves(self):
        for junk in (b"garbage" * 500, b""):
            common.INDEX_DB.write_bytes(junk)
            self.assertTrue(engine().search("x") or True)
            index.refresh()
            self.assertTrue(engine().search("barn marmalade").hits)
        with sqlite3.connect(common.INDEX_DB) as c:
            c.execute("drop table notes")
        index.refresh()
        self.assertTrue(engine().search("barn marmalade").hits)
        size = common.INDEX_DB.stat().st_size                # damage in the middle of the file
        with open(common.INDEX_DB, "r+b") as h:
            h.seek(4096)
            h.write(os.urandom(size - 8192))
        index.refresh()
        self.assertTrue(engine().search("barn marmalade").hits)

    def test_damaged_nicknames_are_kept_and_reported(self):
        index.set_nick("harbour", "claude:" + uid(3))
        old = common.STATE_DB.read_bytes()
        common.STATE_DB.write_bytes(b"garbage" * 500)
        self.assertEqual(index.load_state()[0], {})
        self.assertIn("nicknames", common.NOTICES[0])
        self.assertTrue(Path(f"{common.STATE_DB}.damaged").exists())
        common.STATE_DB.write_bytes(old)
        self.assertIn("harbour", index.load_state()[0])
        index.drop_nick("harbour")

    def test_partly_damaged_nicknames_mend_without_touching_the_index(self):
        for n in range(300):
            index.set_nick(f"berry {n}", "claude:" + uid(3))
        good = common.INDEX_DB.stat().st_ino
        size = common.STATE_DB.stat().st_size
        with open(common.STATE_DB, "r+b") as h:
            h.seek(4096)
            h.write(b"\xff" * (size - 4096))
        self.assertIsNotNone(index.refresh())
        index.load_state()
        index.set_nick("harbour", "claude:" + uid(3))
        self.assertIn("harbour", index.load_state()[0])
        self.assertEqual(common.INDEX_DB.stat().st_ino, good)            # the healthy file stayed
        index.drop_nick("harbour")

    def test_many_brains_mend_at_once(self):
        code = ("import sys; sys.path.insert(0, %r); from brainlib import index\n"
                "index.load_state(); index.set_nick('fruit ' + sys.argv[1], 'k'); index.refresh()" % str(ROOT))
        for _ in range(3):
            common.STATE_DB.write_bytes(b"garbage" * 5000)
            ps = [subprocess.Popen([sys.executable, "-c", code, f"n{i}"], stderr=subprocess.PIPE, text=True) for i in range(6)]
            for p in ps:
                _, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 0, err)
            self.assertEqual(len(index.load_state()[0]), 6)               # nobody's nickname was lost
            for n in range(6):
                index.drop_nick(f"fruit n{n}")

    def test_a_file_replaced_while_it_is_opened(self):
        """Another Brain mends the file at the worst moments: its new, healthy one must stay."""
        index.set_nick("plum", "k1")
        good = common.STATE_DB.read_bytes()
        self.addCleanup(index.drop_nick, "plum")
        real, aside = sqlite3.connect, common.DATA / "aside"

        def replaced():
            os.replace(common.STATE_DB, aside)
            common.STATE_DB.write_bytes(good)

        def connect(*a, **k):
            con = real(*a, **k)
            if todo:
                todo.pop()
                replaced()
            return con
        before = set(common.DATA.glob("*.damaged*"))
        todo = [1]
        common.STATE_DB.write_bytes(b"garbage" * 5000)
        sqlite3.connect = connect
        try:
            self.assertIn("plum", index.load_state()[0])
        finally:
            sqlite3.connect = real
        self.assertEqual(set(common.DATA.glob("*.damaged*")), before)
        # and replaced after it was opened, in the middle of the work: what was written is not lost
        todo = [1]

        def work(con):
            with con:
                if todo:
                    todo.pop()
                    replaced()
                con.execute("insert or replace into nick values('pear', 'k2')")
        index._with_state(work)
        self.addCleanup(index.drop_nick, "pear")
        self.assertEqual({"plum", "pear"} - set(index.load_state()[0]), set())
        aside.unlink()

    def test_only_the_damaged_file_itself_is_moved(self):
        f = common.DATA / "probe.db"
        f.write_text("old")
        seen = common.file_id(f)
        os.replace(f, common.DATA / "elsewhere")
        f.write_text("the new, healthy one")
        common.set_aside(f, seen)
        self.assertEqual(f.read_text(), "the new, healthy one")
        common.set_aside(f, None)
        self.assertTrue(f.exists())
        f.unlink()
        (common.DATA / "elsewhere").unlink()

    def test_home_that_cannot_lock_files(self):
        def cannot(*a):
            raise OSError(37, "No locks available")
        real, common.system.fcntl.flock = common.system.fcntl.flock, cannot
        try:
            self.assertGreater(index.refresh()["sessions"], 5)
        finally:
            common.system.fcntl.flock = real

    def test_busy_or_full_is_not_damaged(self):
        for e in (sqlite3.OperationalError("database is locked"), sqlite3.OperationalError("database or disk is full"),
                  sqlite3.DataError("x"), sqlite3.NotSupportedError("x"), sqlite3.IntegrityError("x")):
            self.assertFalse(common.damaged(e))
        self.assertTrue(common.damaged(sqlite3.DatabaseError("file is not a database")))

    def test_killed_during_a_large_first_index(self):
        base = TMP / "large"
        d = base / "claude/projects/-large"
        d.mkdir(parents=True)
        for n in range(900):
            (d / f"{n:08x}-0000-4000-8000-000000000000.jsonl").write_text("".join(
                json.dumps({"type": "user", "cwd": str(WORK), "message": {"content": f"quince {n} {i} " + "word " * 60}},
                           separators=(",", ":")) + "\n" for i in range(20)))
        env = {**os.environ, "BRAIN_DATA": str(base / "data"), "BRAIN_CLAUDE_DIR": str(base / "claude")}
        for sig in (signal.SIGKILL, signal.SIGTERM):
            p = subprocess.Popen([ROOT / "bin/brain", "index"], env=env, stdout=subprocess.DEVNULL)
            time.sleep(0.5)
            p.send_signal(sig)
            p.wait()
        t0 = time.time()
        r = subprocess.run([ROOT / "bin/brain", "find", "quince"], env=env, capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(time.time() - t0, 25)

    def test_a_long_update_elsewhere_does_not_hang_this_one(self):
        index.PATIENCE, old = 0.3, index.PATIENCE
        try:
            with open(common.DATA / "index.lock", "w") as h:
                fcntl.flock(h, fcntl.LOCK_EX)
                got = index.refresh()
            self.assertIn("updating", got["problems"][0])
            self.assertGreater(got["sessions"], 5)
        finally:
            index.PATIENCE = old

    def test_leftovers_of_a_killed_run_go_away(self):
        d = common.DATA / "tmp-copy-old"
        d.mkdir()
        (d / "x.db").write_text("private")
        index.refresh()
        self.assertFalse(d.exists())

    def test_works_without_worker_processes(self):
        def broken(*a, **k):
            raise OSError(28, "No space left on device")
        real, index.ProcessPoolExecutor = index.ProcessPoolExecutor, broken
        common.INDEX_DB.unlink()
        limit = sources.PARSER_VERSION
        try:
            files = sources.claude_files
            self.assertGreater(len(files()), 3)
            self.assertGreater(index.refresh()["sessions"], 5)
        finally:
            index.ProcessPoolExecutor = real
            self.assertEqual(limit, sources.PARSER_VERSION)

    def test_nicknames_survive_an_upgrade(self):
        common.STATE_DB.unlink(missing_ok=True)
        with sqlite3.connect(common.STATE_DB) as c:         # as version 0.8 wrote it
            c.executescript("create table nick(name primary key, key); create table picks(at, words, key);"
                            "insert into nick values('harbour', 'claude:" + uid(3) + "'); insert into picks values(1,'a b','k')")
        nicks, picks, _ = index.load_state()
        self.assertEqual((nicks["harbour"], len(picks)), ("claude:" + uid(3), 1))
        common.STATE_DB.unlink()

    def test_many_first_starts_at_once(self):
        for round_ in range(4):
            env = {**os.environ, "BRAIN_DATA": str(TMP / f"many{round_}")}
            ps = [subprocess.Popen([ROOT / "bin/brain", "find", "barn", "marmalade"], env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True) for _ in range(5)]
            for p in ps:
                out, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 0, err)
                self.assertIn("Marmalade", out)

    def test_unwritable_folder_is_explained(self):
        env = {**os.environ, "BRAIN_DATA": "/proc/nowhere"}
        r = subprocess.run([ROOT / "bin/brain", "find", "x"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("brain: "))
        self.assertNotIn("Traceback", r.stderr)

    def test_shrunk_and_unreadable_chat_is_kept(self):
        if os.geteuid() == 0:
            self.skipTest("root can read everything")
        f = claude(58, "Shrunk", "tools", ["cinnamon", "nutmeg"], 1)
        index.refresh()
        f.write_text(f.read_text()[:-40])
        f.chmod(0)
        try:
            index.refresh()
            self.assertEqual(by(58)["title"], "Shrunk")
        finally:
            f.chmod(0o600)
            f.unlink()

    def test_unreadable_chat_keeps_what_was_known(self):
        if os.geteuid() == 0:
            self.skipTest("root can read everything")
        f = claude(47, "Locked away", "tools", ["cinnamon"], 1)
        index.refresh()
        with open(f, "a") as h:
            h.write("\n")
        f.chmod(0)
        try:
            self.assertTrue(index.refresh()["problems"])
            self.assertEqual(by(47)["title"], "Locked away")
        finally:
            f.chmod(0o600)
            f.unlink()


class Commands(unittest.TestCase):
    def brain(self, *a, **k):
        return subprocess.run([ROOT / "bin/brain", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL, **k)

    def test_getting_out_of_a_question_starts_nothing(self):
        """Every question, every way out: nothing may be started or sent."""
        f = claude(130, "Web shop login", "studio", ["fix login session expiry", "go on"], 1)
        g = claude(131, "Robot arm paint", "gone_robotics", ["paint"], 2, missing=True)
        index.refresh()
        asked = {("new", "claude", "in", "pottery-co", "login", "session", "expiry"): "to learn from it first",
                 ("web", "shop", "login,", "billing"): "to it?", ("pottery", "kiln"): "to open",
                 ("robot", "arm", "paint"): "Choice", ("quantum", "chess"): "to open"}
        try:
            for args, question in asked.items():
                outs = ["\x03", "\x04", "\x1b\r", "q\r", "no\r", "9\r", "x\r"] + ([] if args[0] == "new" else ["\r"])
                for out in outs:
                    p = Pty(*args)
                    p.until(question)
                    p.send(out)
                    p.exit_code()
                    self.assertFalse(p.out.exists(), (args, out))
            p = Pty("web", "shop", "login,", "billing")          # through one question into the next
            p.until("to it?")
            p.send("3\r")
            p.pump(0.6)
            p.send("\x03")
            p.exit_code()
            p = Pty(*next(iter(asked)))                            # and a plain Enter does start it
            p.until("just start")
            p.send("\r")
            self.assertIn("login session expiry", " ".join(p.result()))
            p.exit_code()
        finally:
            f.unlink()
            g.unlink()
            index.refresh()

    def test_ctrl_c_just_before_a_question_listens(self):
        code = ("import builtins, os, signal, sys; sys.path.insert(0, %r); from brainlib import cli, system\n"
                "real = system.select.select\n"
                "def late(*a):\n"
                "    signal.raise_signal(signal.SIGINT)\n"
                "    return real(*a)\n"
                "system.select.select = late\n"
                "print('GOT', cli.ask('Q? '), flush=True)" % str(ROOT))
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, [sys.executable, "-c", code])
        seen, end = b"", time.time() + 10
        try:
            while b"GOT" not in seen and time.time() < end:
                if select.select([fd], [], [], 0.2)[0]:
                    seen += os.read(fd, 4096)
        except OSError:
            pass
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)
        self.assertIn(b"GOT None", seen)

    def test_ids_must_be_unambiguous(self):
        e = engine(show_all=True)
        from brainlib import cli
        self.assertIsNone(cli.by_id(e, "00000"))
        self.assertIsNone(cli.by_id(e, "0"))
        self.assertIsNone(cli.by_id(e, uid(3)[:3]))
        self.assertEqual(cli.by_id(e, uid(3)[:8])["id"], uid(3))

    def test_open_but_unknown_session_is_listed(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        f = d / "4.json"
        f.write_text(json.dumps({"pid": pid, "sessionId": uid(999), "procStart": start}))
        self.assertIn("just started", self.brain("status").stdout)
        f.unlink()

    def test_broken_settings_are_named(self):
        common.ensure_dirs()
        common.SETTINGS.write_text("{ broken")
        r = self.brain("animation", "off")
        common.SETTINGS.unlink()
        self.assertIn("config.json", r.stderr)

    def test_damaged_nicknames_are_announced(self):
        old = common.STATE_DB.read_bytes() if common.STATE_DB.exists() else b""
        common.STATE_DB.write_bytes(b"garbage" * 500)
        self.assertIn("nicknames file was damaged", self.brain("names").stderr)
        for f in common.DATA.glob("*.damaged*"):
            f.unlink()
        if old:
            common.STATE_DB.write_bytes(old)

    def test_teaching_happens_once_at_a_time(self):
        with open(common.DATA / "teach.lock", "w") as h:
            fcntl.flock(h, fcntl.LOCK_EX)
            os.environ["BRAIN_OLLAMA"] = "http://127.0.0.1:9"
            try:
                self.assertEqual(index.learn_meaning(), 0)            # not even asked
            finally:
                os.environ.pop("BRAIN_OLLAMA")

    def test_private_folders(self):
        index.set_nick("harbour", "claude:" + uid(3))
        launch.brief(by(3))
        self.assertEqual(common.DATA.stat().st_mode & 0o777, 0o700)
        for f in (common.INDEX_DB, common.STATE_DB, *(common.DATA / "handoff").glob("*")):
            self.assertEqual(f.stat().st_mode & 0o077, 0, f)
        index.drop_nick("harbour")

    def test_started_tools_do_not_think_they_are_nested(self):
        os.environ["CLAUDECODE"] = "1"
        try:
            self.assertNotIn("CLAUDECODE", launch._env(launch.new("claude", "x y")))
        finally:
            del os.environ["CLAUDECODE"]

    def test_mistyped_commands_never_search(self):
        for a in (["permissions", "off"], ["animation"], ["animation", "maybe"], ["meaning"], ["name", "x"], ["--nope"],
                  ["uninstall", "--force"], ["timelapse", "--fast"], ["find"], ["unname"]):
            r = self.brain(*a)
            self.assertEqual((r.returncode, r.stdout), (2, ""), a)
        self.assertIn(__import__("brainlib").__version__, self.brain("--version").stdout)
        self.assertIn(__import__("brainlib").__version__, (ROOT / "pyproject.toml").read_text())

    def test_uninstall_without_a_terminal_removes_nothing(self):
        r = self.brain("uninstall")
        self.assertIn("Nothing removed", r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        self.assertTrue(common.INDEX_DB.exists())

    def test_cut_off_pipe(self):
        r = subprocess.run(f"{ROOT}/bin/brain help | head -1", shell=True, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")

    def test_odd_bytes_as_arguments(self):
        r = subprocess.run([str(ROOT / "bin/brain").encode(), b"find", b"\xff\xfe barn"], capture_output=True)
        self.assertNotIn(b"Traceback", r.stderr)


class Surprises(unittest.TestCase):
    def test_an_unexpected_error_is_explained(self):
        code = ("import sys; sys.path.insert(0, %r); from brainlib import cli, index\n"
                "def boom(*a, **k): raise ZeroDivisionError('oops')\n"
                "index.refresh = boom; sys.exit(cli.main(['find', 'x']))" % str(ROOT))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("ZeroDivisionError", r.stderr)
        self.assertIn("nothing was changed or sent", r.stderr)

    def test_moved_brain_folder_can_be_installed_again(self):
        import shutil
        home = TMP / "moved"
        for name in ("one", "two"):
            (home / name).mkdir(parents=True)
            shutil.copytree(ROOT / "bin", home / name / "bin")
            shutil.copytree(ROOT / "brainlib", home / name / "brainlib")
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}, "HOME": str(home), "PATH": "/nowhere"}

        def install(name):
            return subprocess.run([sys.executable, home / name / "bin/brain", "install"], env=env, capture_output=True, text=True)
        self.assertEqual(install("one").returncode, 0)
        link = home / ".local/bin/brain"
        shutil.rmtree(home / "one")                              # the link now points nowhere
        r = install("two")
        self.assertEqual((r.returncode, link.resolve()), (0, (home / "two/bin/brain").resolve()), r.stdout)
        other = home / "other/bin/brain"                         # a different program that happens to be called brain
        other.parent.mkdir(parents=True)
        other.write_text("x")
        link.unlink()
        link.symlink_to(other)
        r = install("two")
        self.assertEqual((r.returncode, link.resolve()), (1, other.resolve()), r.stdout)
        link.unlink()
        link.write_text("somebody else's program")
        r = install("two")
        self.assertEqual((r.returncode, link.read_text()), (1, "somebody else's program"))


class FullInstall(unittest.TestCase):
    """Install, reinstall and uninstall in homes with awkward names, against a stand-in GNOME."""
    GS = '''#!{py}
import json, os, sys
f = os.environ["GS_FILE"]
d = json.load(open(f)) if os.path.exists(f) else {{}}
a = sys.argv[1:]
if a[0] == "list-recursively":
    sys.exit()
k = a[1] + " " + a[2]
if a[0] == "get":
    print(d.get(k, "@as []" if k.endswith("custom-keybindings") else "\'\'"))
elif a[0] == "set":
    d[k] = a[3] if a[3].startswith("[") else repr(a[3])
elif a[0] == "reset":
    d.pop(k, None)
json.dump(d, open(f, "w"))
'''

    def test_shortcut_used_by_something_else_is_left_alone(self):
        home = TMP / "homes/busy"
        bin_dir = home / "tools"
        bin_dir.mkdir(parents=True)
        for tool, text in (("gsettings", self.GS.format(py=sys.executable)), ("kitty", "#!/bin/sh\n")):
            (bin_dir / tool).write_text(text)
            (bin_dir / tool).chmod(0o755)
        path = setup.BASE + "custom0/"
        k = f"{setup.SCHEMA}.custom-keybinding:{path} "
        before = {f"{setup.SCHEMA} custom-keybindings": str([path]), k + "binding": "'<Alt><Primary>B'",
                  k + "command": "'other'", k + "name": "'Bookmarks'"}
        (home / "gs.json").write_text(json.dumps(before))
        env = {x: v for x, v in os.environ.items() if not x.startswith("BRAIN_")}
        env.update(PYTHONDONTWRITEBYTECODE="1", HOME=str(home), GS_FILE=str(home / "gs.json"), PATH=f"{bin_dir}:/usr/bin:/bin")
        r = subprocess.run([ROOT / "bin/brain", "install"], env=env, capture_output=True, text=True)
        self.assertIn("already used by: Bookmarks", r.stdout)
        self.assertEqual(json.loads((home / "gs.json").read_text()), before)
        before[k + "binding"] = "'<Super>B'"                        # a shortcut of their own, on other keys
        (home / "gs.json").write_text(json.dumps(before))
        self.assertEqual(subprocess.run([ROOT / "bin/brain", "install"], env=env, capture_output=True).returncode, 0)
        after = json.loads((home / "gs.json").read_text())
        for x in (k + "binding", k + "command", k + "name"):
            self.assertEqual(after[x], before[x])

    def test_awkward_homes(self):
        for name in ("plain", "ann smith", "josé", "o'neil $HOME", "100%"):
            home = TMP / "homes" / name
            bin_dir = home / "tools"
            bin_dir.mkdir(parents=True)
            for tool, text in (("gsettings", self.GS.format(py=sys.executable)), ("kitty", "#!/bin/sh\n")):
                (bin_dir / tool).write_text(text)
                (bin_dir / tool).chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}
            env.update(PYTHONDONTWRITEBYTECODE="1", HOME=str(home), GS_FILE=str(home / "gs.json"), PATH=f"{bin_dir}:/usr/bin:/bin")

            def run(*a):
                r = subprocess.run([ROOT / "bin/brain", *a], env=env, capture_output=True, text=True)
                self.assertNotIn("Traceback", r.stderr, name)
                return r
            self.assertEqual(run("install").returncode, 0, name)
            self.assertEqual(run("install").returncode, 0, name)
            saved = json.loads((home / "gs.json").read_text())
            command = next(v for k, v in saved.items() if k.endswith(" command"))
            import ast
            import shlex
            self.assertEqual(shlex.split(ast.literal_eval(command))[-2:], [str(home / ".local/bin/brain"), "--window"])
            self.assertEqual(sum(k.endswith(" command") for k in saved), 1, name)
            self.assertIn("ok    shortcut Ctrl+Alt+B", run("doctor").stdout, name)
            data = home / ".local/share/brain"
            for extra in ("meaning.db", "state.db.damaged", "state.db.damaged-2"):
                (data / extra).write_text("x")
            (data / "handoff").mkdir(exist_ok=True)
            (data / "handoff/claude-1.md").write_text("x")
            self.assertEqual(run("uninstall", "--yes").returncode, 0, name)
            left = [str(p.relative_to(home)) for p in home.rglob("*") if p.is_file() and "tools" not in p.parts]
            self.assertEqual(left, ["gs.json"], name)
            self.assertFalse([k for k in json.loads((home / "gs.json").read_text()) if k.endswith(" command")], name)


class Unsure(unittest.TestCase):
    """When Brain is not certain, it asks. Each case here once opened or sent the wrong thing."""

    def add(self, n, title, folder="studio", **k):
        f = claude(n, title, folder, [f"about {title}", "go on"], 1, **k)
        self.addCleanup(index.refresh)
        self.addCleanup(f.unlink)

    def forget(self):
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")

    def certain(self, text, n, key="claude"):
        r = engine().search(text)
        self.assertEqual(r.hits[0].s["id"], uid(n), text)
        return search.say(r.q, r.hits[0].s)

    def test_exact_titles_say_nothing(self):
        titles = ("Payments: fix refunds", "Search - show recent items", "Audit logs then review alerts", "Plan and test rollout",
                  "Node.js 20. Update packages", "Create report", "Cover letter Acme", "Cart")
        for n, title in enumerate(titles, 70):
            self.add(n, title)
        index.refresh()
        for n, title in enumerate(titles, 70):
            for typed in (title, title.lower(), title.upper()):
                self.assertEqual(self.certain(typed, n), ("", True), typed)
        self.assertEqual(self.certain("Payments: fix refunds, add tests", 70), ("add tests", True))
        self.assertEqual(self.certain("Payments: fix refunds: heating", 70), ("heating", False))
        self.assertEqual(self.certain("cart, make it faster", 77), ("make it faster", True))

    def test_what_follows_a_comma_arrives_word_for_word(self):
        for n, title in ((78, "Password reset"), (79, "Fix login redirect")):
            self.add(n, title, "shopfront")
        index.refresh()
        self.assertEqual(self.certain("password reset emails, make the link expire", 78), ("make the link expire", True))
        self.assertEqual(self.certain("shopfront login, fix the redirect", 79), ("fix the redirect", True))
        self.assertEqual(self.certain("fix login redirect", 79), ("", True))
        self.assertEqual(self.certain("fix the login", 79), ("fix the login", False))

    def test_full_title_comes_first(self):
        """Whatever separators and instructions are in a title: typing it opens its chat and says nothing."""
        titles = ("Find duplicates and remove them", "Load data and plot results", "Show page: fix totals", "Switch theme then restart app",
                  "Payouts", "Payouts: fix rounding", "Basket page", "Basket page, add tests", "Heating, part two (continued)",
                  "Why is it slow?", "Learning C++", "\u0939\u093f\u0928\u094d\u0926\u0940", "Go live: now")
        for n, t in enumerate(titles):
            self.add(270 + n, t)
        index.refresh()
        e = engine()
        for n, t in enumerate(titles):
            for text in (t, t.upper(), "open " + t):
                r = e.search(text)
                self.assertEqual((r.verdict, r.hits[0].s["id"], search.say(r.q, r.hits[0].s)), ("clear", uid(270 + n), ("", True)), text)
            r = e.search(t + ", delete the old table")
            self.assertEqual((r.hits[0].s["id"], search.say(r.q, r.hits[0].s)[0]), (uid(270 + n), "delete the old table"), t)

    def test_noun_phrases_are_asked_about(self):
        self.add(290, "Avatar page")
        index.refresh()
        for rest in ("upload form", "reset button", "sort order", "train times", "rebuild time", "redo button"):
            r = engine().search("avatar page, " + rest)
            self.assertEqual(search.say(r.q, r.hits[0].s), (rest, False))
        for rest in ("rebuild the form", "redo the button", "upload the form"):
            self.assertTrue(search.certain(rest), rest)

    def test_nickname_with_capitals_opens_directly(self):
        for nick in ("GitHub", "WebShop", "iPhone app", "go live: now", "show case, v2"):
            index.set_nick(nick, "claude:" + uid(3))
            for text in (nick, nick.lower(), nick + ", add a till"):
                r = engine().search(text)
                self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(3)), text)
            index.drop_nick(nick)

    def test_a_nickname_is_not_taken_silently(self):
        index.set_nick("jamjar", "claude:" + uid(3))
        try:
            p = Pty("--window")
            p.until("recent")
            p.send("night owl")
            p.until("opens without")
            p.send("\x1b[B\x0e")
            p.until("NICKNAME")
            p.send("jamjar\r")
            p.until("Enter again")
            self.assertEqual(index.load_state()[0]["jamjar"], "claude:" + uid(3))
            p.send("\r")
            p.until("Saved")
            self.assertNotEqual(index.load_state()[0]["jamjar"], "claude:" + uid(3))
            p.close()
            r = subprocess.run([ROOT / "bin/brain", "name", uid(3), "jamjar"], capture_output=True, text=True)
            self.assertIn("(before: ", r.stdout)
        finally:
            index.drop_nick("jamjar")

    def test_nickname_is_a_whole_word(self):
        index.set_nick("new test", "claude:" + uid(3))
        try:
            self.assertIsNone(engine().new_chat("new test"))
            self.assertIsNotNone(engine().new_chat("new claude testing ground"))
            self.assertEqual(engine()._nick(search.parse("new tests"), "new tests") and engine().search("new tests").verdict, "close")
        finally:
            index.drop_nick("new test")

    def test_get_back_to(self):
        self.add(291, "Walnut table")
        index.refresh()
        r = engine().search("let's get back to the walnut table")
        self.assertEqual((r.hits[0].s["id"], search.say(r.q, r.hits[0].s)[0]), (uid(291), ""))

    def test_same_beginning_is_not_the_same_message(self):
        self.assertNotEqual(sources._mark("please make the button blue"), sources._mark("please make the button red"))

    def test_politeness(self):
        self.add(264, "Wedding website")
        self.add(265, "Weather in the morning")
        index.refresh()
        for text, message in (("Good morning, please continue with the wedding website", ""),
                              ("Hi Claude, open the wedding website and change the font", "change the font"),
                              ("Thank you so much. now open the wedding website, add photos", "add photos"),
                              ("Sorry for the inconvenience, could you please open the wedding website", ""),
                              ("Hello! wedding website", ""), ("hey there - wedding website: add a map", "add a map")):
            r = engine().search(text)
            self.assertEqual((r.hits[0].s["id"], search.say(r.q, r.hits[0].s)[0]), (uid(264), message), text)
        self.assertEqual(engine().search("weather in the morning").hits[0].s["id"], uid(265))
        self.assertEqual(search.parse("good morning").where, "good morning")

    def test_signs_tell_languages_apart(self):
        self.add(266, "Image resizer", "C++")
        self.add(267, "Enemy waves", "C#")
        index.refresh()
        self.assertEqual(engine().search("c++").hits[0].s["id"], uid(266))
        self.assertEqual(engine().search("C#").hits[0].s["id"], uid(267))
        ss = index.load()[0]
        self.assertEqual(search.new_folder("in C# add enemies", ss), (str(WORK / "C#"), "add enemies"))
        self.assertEqual(search.new_folder("in c++ add tests", ss), (str(WORK / "C++"), "add tests"))

    def test_typo_in_a_nickname_asks(self):
        index.set_nick("kasse", "claude:" + uid(3))
        r = engine().search("kase, add a till")
        self.assertEqual((r.hits[0].s["id"], r.verdict), (uid(3), "close"))
        self.assertEqual(engine().search("kasse, add a till").verdict, "clear")
        index.drop_nick("kasse")

    def test_start_a_new_chat_in_words(self):
        for text, want in (("start a new chat in pottery-co fix it", ("", "in pottery-co fix it")), ("please open a new codex chess", ("codex", "chess")),
                           ("create a new session about bees", ("", "bees"))):
            self.assertEqual(search.parse_new(text), want)
        self.assertIsNone(search.parse_new("start the new page"))

    def test_capitals_inside_names(self):
        for n, title in ((240, "GitHub Actions release"), (241, "PyTorch training loop"), (242, "WhatsApp bot replies"), (243, "web shop colours")):
            self.add(n, title)
        self.add(244, "Oven rota", "MyBakery")
        index.refresh()
        e = engine()
        for text, n in (("github", 240), ("GitHub", 240), ("git hub actions", 240), ("pytorch", 241), ("whatsapp bot", 242),
                        ("WhatsApp", 242), ("WebShop colours", 243), ("mybakery", 244), ("MyBakery", 244), ("my bakery rota", 244)):
            r = e.search(text)
            self.assertEqual(r.hits[0].s["id"], uid(n), text)
        for text in ("github", "GitHub", "pytorch", "whatsapp bot"):
            self.assertEqual(e.search(text).verdict, "clear", text)

    def test_nickname_that_starts_with_new(self):
        index.set_nick("new test server", "claude:" + uid(3))
        try:
            app = self.headless("new test server, restart it")
            self.assertIsNone(app.fresh)
            self.assertEqual((app.items()[0]["id"], app.message(app.items()[0])), (uid(3), "restart it"))
        finally:
            index.drop_nick("new test server")
        self.assertIsNotNone(self.headless("new test server page" if False else "new claude test server").fresh)

    def test_nicknames_with_separators(self):
        self.add(245, "Offline sync conflicts")
        self.add(246, "Refactor payment module")
        index.refresh()
        names = ("payments: refunds", "sync and build it", "login, v2", "dr. strange", "read then write")
        for n in names:
            index.set_nick(n, "claude:" + uid(3))
            try:
                for text, message in ((n, ""), ("open " + n, ""), (n + ", add tests", "add tests")):
                    r = engine().search(text)
                    self.assertEqual(r.hits[0].s["id"], uid(3), text)
                    self.assertEqual(search.say(r.q, r.hits[0].s, r.hits[0].nick)[0], message, text)
            finally:
                index.drop_nick(n)

    def test_tab_can_always_send_the_whole_text(self):
        self.add(249, "Review bot")
        index.refresh()
        app = self.headless("review bot")
        seen = []
        for _ in range(3):
            seen.append(app.message(app.items()[0]))
            app.key("key", "tab")
        self.assertEqual(seen, ["", "review bot", ""])

    def test_going_back_is_not_a_message(self):
        for text in ("let's continue the water shader", "let's work on the churn model", "i want to go back to the bakery site"):
            self.assertEqual(search.parse(text).message, "", text)
        self.assertEqual(search.parse("raspberry pi watering and rewrite the script").message, "rewrite the script")

    def test_title_still_works_with_a_nickname(self):
        self.add(65, "Web shop login")
        index.refresh()
        index.set_nick("shop", "claude:" + uid(65))
        try:
            for text in ("web shop login", "shop", "shop login", "open shop"):
                r = engine().search(text)
                self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(65)), text)
        finally:
            index.drop_nick("shop")

    def test_exact_title_comes_first(self):
        for n, title in ((66, "Slow product search is a problem"), (67, "Search is too slow")):
            self.add(n, title)
        index.refresh()
        self.assertEqual(engine().search("search is too slow").hits[0].s["id"], uid(67))

    def test_one_pick_reorders_but_does_not_decide(self):
        words = search.parse("pottery kiln").words
        index.learn(words, "claude:" + uid(2))
        r = engine().search("pottery kiln")
        self.assertEqual((r.hits[0].s["id"], r.verdict), (uid(2), "close"))
        index.learn(words, "claude:" + uid(2))
        self.assertEqual(engine().search("pottery kiln").hits[0].s["id"], uid(2))
        self.forget()

    def headless(self, text):
        """The window's own logic, without a terminal."""
        real = ui.subprocess.Popen
        ui.subprocess.Popen = lambda *a, **k: None
        try:
            app = ui.App(text, window=True)
        finally:
            ui.subprocess.Popen = real
        app.size = (112, 42)
        return app

    def test_what_was_agreed_for_one_is_not_said_to_another(self):
        self.add(65, "Web shop login")
        self.add(68, "Web shop login page")
        index.refresh()
        app = self.headless("web shop login, billing")
        one, two = (next(s for s in app.sessions if s["id"] == uid(n)) for n in (65, 68))
        app.choose(one)
        self.assertEqual(app.mode, "warn")
        app.decided, app.decided_key, app.mode = "billing", one["key"], "type"
        app.choose(two)
        self.assertIsNone(app.plan)                                 # asked again
        self.assertEqual(app.mode, "warn")

    def test_a_number_waits_a_moment(self):
        self.add(65, "Web shop login")
        self.add(68, "Web shop login page")
        index.refresh()
        app = self.headless("web shop")
        app.enter()
        self.assertEqual(app.mode, "choose")
        app.key("text", "2")
        self.assertIsNone(app.plan)
        app.key("text", "n")
        self.assertEqual((app.text, app.plan), ("web shop2n", None))

    def test_just_open_it_says_nothing_on_the_command_line(self):
        self.add(65, "Web shop login")
        index.refresh()
        p = Pty("web", "shop", "login,", "billing")
        p.until("to it?")
        p.send("2\r")
        self.assertEqual(p.result()[1:], ["--resume", uid(65), "TTY"])
        p.exit_code()

    def test_two_nicknames(self):
        self.add(69, "Something else entirely")
        index.refresh()
        index.set_nick("zed", "claude:" + uid(69))
        index.set_nick("review bot", "claude:" + uid(69))
        try:
            app = self.headless("review bot")
            self.assertEqual(app.message(app.items()[0]), "")
        finally:
            index.drop_nick("zed")
            index.drop_nick("review bot")

    def test_exact_nickname_beats_a_tool_name(self):
        index.set_nick("codex", "claude:" + uid(3))
        self.assertEqual(engine().search("codex").hits[0].s["id"], uid(3))
        index.drop_nick("codex")

    def test_number_then_nickname_key(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("pottery kiln\r")
        p.until("Which one?")
        p.send("1\x0e")
        p.until("NICKNAME")
        p.pump(1)
        self.assertFalse(p.out.exists())
        p.close()

    def test_lists_and_loose_words_are_never_said_without_asking(self):
        self.add(65, "Web shop login")
        index.refresh()
        for more in ("billing", "registration", "returns", "reviews", "pricing and checkout", "the checkout", "lighting",
                     "test", "review", "deploy", "mach weiter", "añade un mapa"):
            self.assertEqual(self.certain(f"web shop login, {more}", 65), (more, False), more)
        for more in ("load balancer", "change log", "review queue"):
            self.assertEqual(self.certain(f"web shop login, {more}", 65), (more, False), more)
        for more in ("the glazes are wrong", "the link is still broken", "tests are failing again", "update the docs", "test it", "add tests", "implement sorting", "debug the crash", "don't log passwords", "why is it slow?", "continue",
                     "please move the button", "can u fix it", "go on", "convert it to rust", "now add a map"):
            self.assertEqual(self.certain(f"web shop login, {more}", 65), (more, True), more)
        q = search.parse("stripe checkout please add apple pay")
        self.assertEqual((q.where, q.message, q.sure), ("stripe checkout", "add apple pay", True))

    def test_window_asks_what_to_say(self):
        self.add(65, "Web shop login")
        index.refresh()
        for answer, want in (("1", "billing"), ("2", None), ("3", "new")):
            p = Pty("--window")
            p.until("B R A I N")
            p.send("web shop login, billing\r\r\r")
            p.until("Say “billing” to it?")
            p.pump(0.8)
            self.assertFalse(p.out.exists())
            p.send(answer)
            got = p.result()[1:]
            if want == "new":
                self.assertEqual(got[0], "--name")
            else:
                self.assertEqual([x.strip() for x in got[:3]], ["--resume", uid(65), want or "TTY"])
            p.exit_code()
        p = Pty("web", "shop", "login,", "billing")
        p.until("Say “billing” to it?")
        p.send("\r")
        self.assertEqual(p.exit_code(), 1)
        self.assertFalse(p.out.exists())
        self.forget()

    def test_the_row_under_the_highlight_never_changes(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        order = [s["id"] for s in engine().recent(9)]
        last = next(s for s in reversed(engine().recent(9)) if s["tool"] == "claude" and s["kind"] == "live")
        p = Pty("--window")
        p.until("recent")
        p.pump(1)
        p.send("\x1b[B\x1b[B")
        p.pump(0.5)
        w = d / "6.json"
        w.write_text(json.dumps({"pid": pid, "sessionId": last["id"], "procStart": start, "status": "waiting",
                                 "waitingFor": "input", "statusUpdatedAt": time.time() * 1000}))
        try:
            p.until("is waiting for you", 6)
            p.pump(0.5)
            p.send("\r")
            self.assertIn(order[1], " ".join(p.result()))
        finally:
            w.unlink()
            p.exit_code()

    def test_copy_choice_dies_with_its_row(self):
        for keys in ("\x14\x1b\r2", "\x14\x1b[B\r"):          # Ctrl+T on row 1, then open row 2
            p = Pty("--window")
            p.until("B R A I N")
            p.send("pottery kiln\r")
            p.until("Which one?")
            for k in re.findall(r"\x1b\[B|[\s\S]", keys):
                p.send(k)
                p.pump(0.25)
            got = p.result()
            self.assertEqual(got[1:3], ["--resume", uid(2)], keys)
            self.assertNotIn("--fork-session", got)
            p.exit_code()
            self.forget()

    def test_nicknames_keep_every_letter(self):
        index.set_nick("Plan B", "claude:" + uid(3))
        index.set_nick("plan c", "claude:" + uid(1))
        e = engine()
        self.assertEqual(e.search("plan b").hits[0].s["id"], uid(3))
        self.assertEqual(e.search("open plan c").hits[0].s["id"], uid(1))
        self.assertFalse(e.search("plan the interview prep").verdict == "clear")
        self.assertEqual(index.drop_nick("plan z"), 0)
        index.set_nick("harbour", "claude:" + uid(3))
        self.assertEqual(engine().search("harbour, go on").verdict, "clear")
        self.assertNotIn(uid(3), [h.s["id"] for h in engine().search("harbour in agy").hits])
        self.assertEqual(engine().search("paint the harbour wall at night").verdict, "close")
        for n in ("plan b", "plan c", "harbour"):
            self.assertEqual(index.drop_nick(n), 1)

    def test_tool_names_inside_titles(self):
        self.add(66, "Codex adapter")
        index.refresh()
        self.assertEqual(engine().search("codex adapter").hits[0].s["id"], uid(66))
        self.assertTrue(all(h.s["tool"] == "agy" for h in engine().search("kitty in agy").hits))

    def test_new_without_a_tool(self):
        self.assertEqual(search.parse_new("new fix my mic"), ("", "fix my mic"))
        self.assertEqual(search.parse_new("new in pottery-co fix it"), ("", "in pottery-co fix it"))
        self.assertIsNone(search.parse_new("new customer page"))
        ss = index.load()[0]
        self.assertEqual(search.new_folder("in barn kitchen fix the gate", ss), (str(WORK / "barn_kitchen"), "fix the gate"))
        self.assertEqual(search.new_folder("for barn kitchen", ss), ("", "for barn kitchen"))
        self.assertIsNone(search.parse_new("new session tokens"))
        self.assertEqual(search.parse_new("new chat about bees"), ("", "bees"))
        self.assertEqual(search.new_folder("in barn fix the gate", ss), (str(WORK / "barn_kitchen"), "fix the gate"))
        p = Pty("new", "quantum", "chess")                    # an explicit command is never a search
        self.assertEqual(p.result()[1:3], ["--name", "quantum chess"])
        p.exit_code()

    def test_typing_on_after_a_question_opens_nothing(self):
        for first, more in (("pottery kiln", "night shift"), ("quantum chess", "next move"), ("pottery kiln", "²"), ("pottery kiln", "n"),
                            ("pottery kiln", "2nd player bug")):
            p = Pty("--window")
            p.until("B R A I N")
            p.send(first + "\r")
            p.until("0 ")
            p.send(more)
            p.pump(1.2)
            self.assertFalse(p.out.exists(), (first, more))
            self.assertEqual(os.waitpid(p.pid, os.WNOHANG)[0], 0)
            p.close()

    def test_enter_twice_does_not_choose(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("pottery kiln, delete old rows\r\r\r")
        p.until("Which one?")
        p.pump(3)
        self.assertFalse(p.out.exists())
        p.send("0")                                           # and 0 is a new chat
        self.assertIn("pottery kiln", " ".join(p.result()))
        p.exit_code()

    def test_cancelled_nickname_leaves_the_right_results(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x0e")
        p.until("NICKNAME")
        p.send("robot arm pick")
        p.resize((40, 100))
        p.pump(0.4)
        p.send("\x1b")
        p.until("B R A I N")
        p.pump(0.3)
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])
        p.exit_code()

    def test_direct_command_asks_before_sending_a_whole_sentence(self):
        p = Pty("check", "the", "marmalade", "at", "barn")
        p.until("to it?")
        self.assertFalse(p.out.exists())
        p.send("1\r")
        self.assertEqual(p.result()[1:4], ["--resume", uid(3), "check the marmalade at barn"])
        p.exit_code()
        self.forget()


def app_key(app, sid):
    return next(s["key"] for s in app.sessions if s["id"] == sid)


class Promises(unittest.TestCase):
    """Whatever keys are pressed: what the screen says is what happens."""
    KEYS = ([("key", k) for k in ("up", "down", "left", "right", "enter", "enter", "esc", "tab", "tool", "tool", "nick", "back",
                                  "clear", "f2", "f3", "f4")] + [("text", c) for c in "0123a"])
    TYPED = ("web shop login", "web shop login, add tests", "web shop login, billing", "payments: fix refunds", "review bot",
             "alpha booking, blue button", "new codex in barn fix the gate", "new claude quantum chess", "pottery kiln, delete old rows",
             "robot arm pick, go on", "lantern", "kitty in agy, make it green", "zzzz", "paper kites, continue")

    def setUp(self):
        self.files = [claude(80 + n, title, "studio", ["about " + title, "go on"], 1 + n) for n, title in enumerate(
            ("Web shop login", "Web shop login, add tests", "Payments: fix refunds", "payments refunds", "Review bot",
             "Alpha booking page", "Beta booking page", "Paper kites"))]
        Accounts.refuse(self, self.files[-1])
        index.refresh()

    def tearDown(self):
        for f in self.files:
            f.unlink()
        index.refresh()
        common.SETTINGS.unlink(missing_ok=True)
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")
            c.execute("delete from nick")

    def run_keys(self, seed, app, size):
        import random
        rng = random.Random(seed)
        self.addCleanup(setattr, ui, "HELD", 0.7)
        ui.HELD = seed % 2 * 0.7                         # F4 twice in a row, or one key held down
        plain = lambda: [re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", x) for x in app.lines]
        size[:] = rng.choice(([112, 42], [80, 24], [100, 30], [60, 16], [78, 36]))
        trail = [tuple(size)]
        app.think()
        app.draw()
        for _ in range(rng.randint(4, 40)):
            before, title_row = plain(), None
            if rng.random() < 0.3 or not app.text and rng.random() < 0.4:
                for ch in rng.choice(self.TYPED):
                    app.key("text", ch)
                trail.append("typed " + app.text)
            else:
                k = rng.choice(self.KEYS)
                trail.append(k[1])
                if not app.key(*k):
                    return
                if app.digit and rng.random() < 0.8:
                    app.take_digit()
            if rng.random() < 0.05:
                size[:] = rng.choice(([112, 42], [80, 24], [40, 12], [100, 20]))
                trail.append(tuple(size))
            if app.plan:
                if app.demo:
                    self.assertEqual(app.plan.argv, [], trail)       # it only ever pretends
                else:
                    self.check(app, before, trail)
                return True
            app.draw()
            self.assertLessEqual(len(app.lines), size[1], trail)

    def check(self, app, before, trail):
        argv, screen = [a.strip() for a in app.plan.argv], "\n".join(before)
        why = (trail, before[-20:], argv)
        line = next((x.strip() for x in before if x.strip().startswith(("will say", "opens without", "continues in", "in a copy", "hands this", "over to", "new "))), "")
        if "--resume" in argv or "--conversation" in argv or "resume" in argv or "fork" in argv:
            sid = next(a for a in argv if re.fullmatch(r"[0-9a-f]{8}-.*", a))
            title = next(s["title"] for s in app.sessions if s["id"] == sid)
            screen = re.sub(r"\s+", " ", screen.replace("│", " "))         # as read: long texts are wrapped or cut
            names = [title[:8], app.nick_of.get(app_key(app, sid), title)[:8]]
            self.assertTrue(any(n in screen for n in names), why)
            after = argv[argv.index(sid) + 1:]
            said = [a for a in after if a not in ("--fork-session", "-i")]
            for m in said:                                     # never a word that was not on the screen
                self.assertIn(re.sub(r"\s+", " ", m[:6]).strip(), screen, why)
            if "opens without" in line:
                self.assertEqual(said, [], why)
            copied = "--fork-session" in argv or "fork" in argv
            if line.startswith(("continues in", "in a copy")):
                self.assertTrue(copied, why)
            elif " a copy" not in screen:
                self.assertFalse(copied, why)
            self.assertFalse(line.startswith(("hands this", "over to")), why)
        self.assertEqual("--dangerously-skip-permissions" in argv, "[ ON ]" in screen and "codex" not in argv[0], why)

    def test_random_keys_in_the_demo(self):
        from brainlib import demo
        self.test_random_keys(demo.Demo, 150)

    def test_random_keys(self, kind=ui.App, most=None):
        size, opened = [112, 42], 0
        real = os.get_terminal_size, subprocess.Popen, sys.stdout

        class Quiet:
            def fileno(self):
                return 1

            def write(self, *_):
                return 0

            def flush(self):
                pass
        rounds = int(os.environ.get("BRAIN_ROUNDS", "350"))
        rounds = min(rounds, most) if most else rounds
        first = int(os.environ.get("BRAIN_SEED", "0"))
        sys.stdout = Quiet()
        os.get_terminal_size = lambda *_: os.terminal_size(size)
        ui.subprocess.Popen = lambda *a, **k: None
        try:
            for seed in range(first, first + rounds):
                common.save_setting("copy_on_switch", bool(seed % 3))
                app = kind(window=True)
                app.paint = lambda lines, cursor, app=app: setattr(app, "lines", lines)
                opened += bool(self.run_keys(seed, app, size))
        finally:
            os.get_terminal_size, ui.subprocess.Popen, sys.stdout = real
        self.assertGreater(opened, rounds // 10)


class DaysLater(unittest.TestCase):
    """What only shows after using Brain for a while."""

    def setUp(self):
        self.files = []

    def tearDown(self):
        for f in self.files:
            f.unlink(missing_ok=True)
        index.refresh()
        with sqlite3.connect(common.STATE_DB) as c:
            for t in ("picks", "nick", "nicktime", "handoff", "chain"):
                c.execute(f"delete from {t}")

    def add(self, *a, **k):
        self.files.append((k.pop("make", claude))(*a, **k))
        index.refresh()

    def test_work_goes_on_in_the_newer_chat(self):
        self.add(150, "Basket marmalade", "garden", ["watch the baskets", "add a gate"], 5)
        handed = launch.act(by(150), "to:codex", "add the lantern").argv[-1]
        self.add(151, [handed, "faster please", "good"], 1, folder="garden", make=codex)
        s = by(151, "codex")
        self.assertEqual((s["continues"], s["first"], s["title"]), ("claude:" + uid(150), "add the lantern", "add the lantern"))
        r = engine().search("basket marmalade, now add the second gate")
        self.assertEqual((r.verdict, r.hits[0].s["key"]), ("clear", s["key"]))
        self.assertIn(uid(150), [h.s["id"] for h in r.hits])             # the old one can still be picked
        again = launch.act(s, "to:claude", "and the lights").argv[-1]    # and on, a third time
        self.add(152, "", "garden", [again, "go on"], 0.2)
        self.assertEqual(engine().search("basket marmalade").hits[0].s["id"], uid(152))
        # going back to the first one for new work makes it the latest again
        with open(self.files[0], "a") as h:
            h.write(json.dumps({"type": "user", "timestamp": iso(0), "message": {"content": "back here"}}, separators=(",", ":")) + "\n")
        index.refresh()
        self.assertNotEqual(engine().search("basket marmalade").hits[0].s["id"], uid(151))

    def test_the_old_title_is_still_only_a_title(self):
        self.add(163, "Payments: fix refunds", "studio", ["refunds"], 5)
        text = launch.act(by(163), "to:codex", "use the new api").argv[-1]
        self.add(164, [text, "ok"], 1, folder="studio", make=codex)
        r = engine().search("payments: fix refunds")
        self.assertEqual(r.hits[0].s["id"], uid(164))
        self.assertEqual(search.say(r.q, r.hits[0].s), ("", True))
        r = engine().search("payments: fix refunds, add tests")
        self.assertEqual(search.say(r.q, r.hits[0].s), ("add tests", True))

    def test_continuing_a_moved_project_twice(self):
        for n, message in ((153, "paint it"), (154, "")):
            text = launch.act(by(5), "fresh", message).argv[-1]
            self.add(n, "Robot arm pick (continued)", "studio", [text, "go on"], 1 - (n - 153) * 0.5)
        self.assertEqual({by(153)["continues"], by(154)["continues"]}, {"claude:" + uid(5)})
        r = engine().search("robot arm pick, now the gripper")
        self.assertEqual(r.hits[0].s["id"], uid(154))                    # two chats went on from there: newest first,
        self.assertEqual(r.verdict, "close")                             # and which one is meant is asked

    def age(self, table, days):
        """Make what was named or picked so far look older."""
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute(f"update {table} set at=at-?", (days * 86400,))

    def test_choosing_the_old_chat_on_purpose_wins(self):
        self.add(165, "Basket marmalade", "garden", ["watch the baskets"], 5)
        text = launch.act(by(165), "to:codex", "add the lantern").argv[-1]
        self.add(166, [text, "ok"], 1, folder="garden", make=codex)
        old, new = "claude:" + uid(165), "codex:" + uid(166)
        self.assertEqual(engine().search("basket marmalade").hits[0].s["key"], new)
        index.set_nick("docks", old)                                    # named when the newer chat already existed
        r = engine().search("docks, delete the old gate")
        self.assertEqual((r.verdict, r.hits[0].s["key"]), ("clear", old))
        self.age("nicktime", 3)                                         # named before it existed: follows the work
        self.assertEqual(engine().search("docks").hits[0].s["key"], new)
        words = search.parse("basket marmalade").words
        for _ in range(3):
            index.learn(words, old)
        r = engine().search("basket marmalade")
        self.assertEqual((r.verdict, r.hits[0].s["key"]), ("clear", old))        # picked again and again: meant
        self.age("picks", 3)
        self.assertEqual(engine().search("basket marmalade").hits[0].s["key"], new)
        index.set_nick("docks", new)                                    # naming it anew replaces the old meaning
        self.assertEqual(engine().search("docks").hits[0].s["key"], new)

    def test_only_brains_own_handovers_are_believed(self):
        self.add(167, "Tax letters", "studio", ["write the tax letters"], 5)
        real = launch.act(by(167), "to:codex", "x y").argv[-1]
        mark = re.search(r"\.([0-9a-f]{16})\.md", real)[1]
        other = launch.act(by(1), "to:codex", "x y").argv[-1]
        stolen = re.search(r"\.([0-9a-f]{16})\.md", other)[1]
        for n, text in ((168, real.replace(mark, "0" * 16)), (169, real.replace("." + mark, "")), (170, real.replace(mark, stolen)),
                        (171, "hello\n" + real)):
            self.add(n, "Totally unrelated", "bakery_site", [text, "ok"], 0.5)
            self.assertEqual(by(n)["continues"], "", n)
        self.add(172, "Said it later", "bakery_site", ["first something else", real], 0.4)
        self.assertEqual(by(172)["continues"], "")
        r = engine().search("tax letters, add my password")
        self.assertEqual(r.hits[0].s["id"], uid(167))

    def test_circles_and_crowds_of_continuations(self):
        def s(n, *origins, **k):
            return dict(by(1), key=f"claude:{n}", id=str(n), title=f"chat {n}", hidden="", updated=NOW - 1000 + n, created=NOW - 1000 + n,
                        origins=[[f"claude:{o}", f"chat {o}", 1] for o in origins], **k)
        e = search.Engine([s(1, 3, 2), s(2, 1, 3), s(3, 2, 1, 3)], {"loop": "claude:1"})
        self.assertTrue(e.search("loop").hits)
        t0 = time.process_time()
        found = [dict(by(1), key=f"claude:x{n}", id=f"x{n}", parent="", continues=f"claude:x{n - 1}" if n else "", since=NOW - 3000 + n,
                      created=NOW - 3000 + n, title=f"link {n}") for n in range(3000)]
        index._origins(found, {}, NOW)
        got = json.loads(found[-1]["origins"])
        self.assertLessEqual(len(got), index.MOST_ORIGINS)
        self.assertEqual((got[0][1], got[-1][1]), ("link 2998", "link 0"))           # the nearest, and the very first
        search.Engine([s(0, terms={f"w{i}": [1, 0] for i in range(8000)})] + [s(n, 0) for n in range(1, 800)])
        self.assertLess(time.process_time() - t0, 20)
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from chain")

    def hand_over(self, old, n, title="", days=1.0, tool="codex", folder="garden"):
        """Carry `old` on in a new chat, the way Brain does it."""
        text = launch.act(old, "to:" + tool, f"step {n}").argv[-1]
        if tool == "codex":
            self.add(n, [text, "ok"], days, folder=folder, make=codex)
        else:
            self.add(n, title, folder, [text, "ok"], days)
        return by(n, tool)

    def test_copy_of_a_chat_that_continues_another(self):
        self.add(180, "Tram plan", "garden", ["plan the tram"], 5)
        b = self.hand_over(by(180), 181, "Tram plan", 3, "claude")
        index.set_nick("tramline", b["key"])
        self.age("nicktime", 2)
        Accounts.refuse(self, self.files[-1])
        words = json.loads(self.files[-1].read_text().splitlines()[0])["message"]["content"]
        self.add(182, "Tram plan", "garden", [words, "ok", "went on here"], 0.1, forkedFrom={"sessionId": uid(181)})
        r = engine().search("tramline, add a stop")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(182)))
        self.assertEqual({o[0] for o in by(182)["origins"]}, {"claude:" + uid(181), "claude:" + uid(180)})

    def test_deleted_chats_leave_their_name_behind(self):
        self.add(183, "Lighthouse optics", "garden", ["polish the lens"], 6)
        index.set_nick("kiln", "claude:" + uid(183))
        self.age("nicktime", 5)
        b = self.hand_over(by(183), 184, days=3)
        c = self.hand_over(b, 185, days=1)
        for f in (self.files[1], self.files[0]):                    # the middle one is deleted, then the first
            f.unlink()
            index.refresh()
            e = engine()
            self.assertEqual(e.search("lighthouse optics").hits[0].s["key"], c["key"])
            self.assertEqual(e.search("kiln, turn it up").hits[0].s["key"], c["key"])
        self.assertIn(c["id"], [h.s["id"] for h in engine().search("step 184").hits])      # by the middle one's title

    def test_name_of_a_lost_chat_opens_nothing_else(self):
        self.add(186, "Pottery", "garden", ["clay"], 6)
        index.set_nick("kiln", "claude:" + uid(186))
        self.add(187, "Kiln brochure", "studio", ["print it", "go on"], 1)
        self.files[0].unlink()
        index.refresh()
        self.assertNotEqual(engine().search("kiln, turn it up").verdict, "clear")
        out = subprocess.run([ROOT / "bin/brain", "names"], capture_output=True, text=True).stdout
        self.assertIn("no longer exists", out)

    def test_long_chain_keeps_the_first_title(self):
        self.add(200 + 20, "Attic insulation", "garden", ["insulate"], 20)
        s = by(220)
        for n in range(221, 231):
            s = self.hand_over(s, n, days=231 - n)
        self.assertEqual(engine().search("attic insulation").hits[0].s["key"], s["key"])

    def test_habits_change(self):
        for n, title in ((188, "Checkout page east"), (189, "Checkout page west")):
            self.add(n, title, "studio", ["x", "y"], 1)
        words = search.parse("checkout page").words
        for n in (188, 188, *[189] * 6):
            index.learn(words, "claude:" + uid(n))
        r = engine().search("checkout page")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(189)))

    def test_nickname_and_a_copy_made_by_choice(self):
        self.add(247, "Bee hotel", "studio", ["build it"], 3)
        index.set_nick("bees", "claude:" + uid(247))
        self.age("nicktime", 2)
        self.add(248, "Bee hotel", "studio", ["build it", "go on"], 1, forkedFrom={"sessionId": uid(247)})
        self.assertEqual(engine().search("bees").hits[0].s["id"], uid(247))        # both exist: it stays where it was put
        self.assertEqual(by(247)["hidden"], "")
        self.files[0].unlink()
        index.refresh()
        self.assertEqual(engine().search("bees").hits[0].s["id"], uid(248))        # the original is gone: the copy has it

    def sign_in(self, name):
        common.CLAUDE_JSON.write_text(json.dumps({"oauthAccount": {"accountUuid": name, "organizationUuid": "o"}}))
        self.addCleanup(common.CLAUDE_JSON.unlink, True)

    def test_branch_on_the_same_account_is_not_a_replacement(self):
        """Two branches on one account, then a switch and back: the nickname stays with its own branch."""
        def owners(who, *ns):
            self.sign_in(who)
            with sqlite3.connect(common.STATE_DB) as c:
                c.executemany("insert or replace into owner values(?,?)", [("claude:" + uid(n), sources.claude_account()) for n in ns])
            index.refresh()
        self.add(250, "Main road", "studio", ["pave it"], 5)
        index.set_nick("mainline", "claude:" + uid(250))
        self.age("nicktime", 4)
        self.add(251, "Main road", "studio", ["pave it", "try cobbles"], 3, forkedFrom={"sessionId": uid(250)})
        owners("work", 250, 251)
        self.sign_in("personal")
        index.refresh()
        self.assertEqual((by(250)["account"], by(251)["account"], by(250)["hidden"]), ("other", "other", ""))
        self.assertEqual(engine().search("mainline").hits[0].s["id"], uid(250))
        self.add(252, "Main road", "studio", ["pave it", "went on"], 1, forkedFrom={"sessionId": uid(250)})
        owners("personal", 252)
        self.assertEqual(by(250)["hidden"], "continued in a copy")
        self.assertEqual(engine().search("mainline").hits[0].s["id"], uid(252))        # the copy made for this account
        self.sign_in("work")
        index.refresh()
        self.assertEqual(engine().search("mainline").hits[0].s["id"], uid(250))        # and back again

    def test_handing_over_does_not_teach_the_old_chat(self):
        self.add(253, "Basket marmalade", "garden", ["watch the baskets"], 5)
        self.add(254, "Basket colours", "garden", ["paint"], 6)
        before = self.picks()
        for keys in (["\x1b[B", "\x14\x14", "\r"], ["\x1b[B", "\x14", "\r"]):          # to another tool, and as a copy
            p = Pty("--window")
            p.until("B R A I N")
            p.send("basket marmalade, add the lantern")
            for k in keys:
                p.pump(0.4)
                p.send(k)
            p.result()
            p.exit_code()
        self.assertEqual(self.picks(), before)

    def test_renamed_branch_does_not_take_the_title(self):
        for age, more in ((60, 1), (9, 12), (2, 40)):
            self.add(292, "Payments ledger", "garden", ["ledger"], age)
            self.add(293, "Invoice layout", "garden", ["ledger"] + [f"payments ledger {i}" for i in range(more)], 0.1,
                     forkedFrom={"sessionId": uid(292)})
            r = engine().search("payments ledger, delete the old table")
            self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(292)), (age, more))
            for f in self.files[-2:]:
                f.unlink()
            del self.files[-2:]
            index.refresh()

    def test_side_copy_of_a_handed_over_chat(self):
        self.add(258, "Bills", "garden", ["pay the bills"], 9)
        index.set_nick("invoices", "claude:" + uid(258))
        self.age("nicktime", 8)
        c = self.hand_over(by(258), 259, "Bills", 3, "claude")
        words = json.loads(self.files[-1].read_text().splitlines()[0])["message"]["content"]
        self.add(260, "Bills", "garden", [words, "ok", "another way"], 1, forkedFrom={"sessionId": uid(259)})
        self.assertEqual(engine().search("invoices, add the VAT").hits[0].s["key"], c["key"])     # not the side copy
        d = self.hand_over(by(260), 261, days=0.5)                                                  # which may go on by itself
        index.set_nick("sideway", "claude:" + uid(260))
        self.age("nicktime", 1)
        e = engine()
        self.assertEqual(e.search("sideway").hits[0].s["key"], d["key"])
        self.assertEqual(e.search("invoices").hits[0].s["key"], c["key"])
        self.files[1].unlink()
        index.refresh()
        self.assertIn(engine().search("invoices").hits[0].s["id"], (uid(260), uid(261)))          # C is gone: now it is the way

    def test_chats_carried_on_without_a_word_keep_their_name(self):
        self.add(262, "Attic insulation", "garden", ["insulate"], 5)
        text = launch.act(by(262), "to:codex", "").argv[-1]
        self.add(263, [text], 1, folder="garden", make=codex)
        self.assertEqual(by(263, "codex")["title"], "Attic insulation (continued)")

    def test_name_given_between_two_handovers(self):
        self.add(255, "Canal boats", "garden", ["count boats"], 9)
        self.hand_over(by(255), 256, days=6)
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("update handoff set at=at-?", (6 * 86400,))
            c.execute("update chain set since=since-?", (6 * 86400,))
        index.refresh()
        index.set_nick("boats", "claude:" + uid(255))
        self.age("nicktime", 3)
        self.assertEqual(engine().search("boats").hits[0].s["id"], uid(255))           # named after the first one
        self.hand_over(by(255), 257, days=0.1)
        self.assertEqual(engine().search("boats").hits[0].s["id"], uid(257))           # and it moves on with the second

    def test_random_histories(self):
        """Whatever happens to chats: a nickname opens its chat or later work of it, and no name is lost while work exists."""
        import random
        for seed in range(int(os.environ.get("BRAIN_HISTORIES", "14"))):
            rng, n, work, nicks, live = random.Random(seed), 700 + seed * 20, {}, {}, {}
            self.sign_in("work")
            index.refresh()
            for step in range(12):
                what = rng.choice(("new", "new", "hand", "hand", "fork", "delete", "nick", "nick", "use", "switch"))
                now = -0.0001 * (step + 1)
                ids = [k for k in live if live[k].exists()]
                if what == "new" or not ids:
                    self.add(n, f"topic{n} thing", "garden", [f"about topic{n}"], now)
                    work[n], live[n] = {n}, self.files[-1]
                    n += 1
                    continue
                at = rng.choice(ids)
                s = by(at)
                if what == "hand":
                    text = launch.act(s, "to:claude", f"step{n}").argv[-1]
                    self.add(n, f"other{n} name", "garden", [text, "ok"], now)
                    work[n], live[n] = work[at] | {n}, self.files[-1]
                    n += 1
                elif what == "fork":
                    self.add(n, s["title"], "garden", [f"about topic{at}", f"fork{n}"], now, forkedFrom={"sessionId": uid(at)})
                    work[n], live[n] = work[at] | {n}, self.files[-1]
                    n += 1
                elif what == "delete":
                    live[at].unlink()
                elif what == "nick":
                    index.set_nick(f"nick{at}", "claude:" + uid(at))
                    nicks[f"nick{at}"] = at
                elif what == "use":
                    with open(live[at], "a") as h:
                        h.write(json.dumps({"type": "assistant", "timestamp": iso(now), "message": {
                            "content": [{"type": "text", "text": "more"}]}}, separators=(",", ":")) + "\n")
                else:
                    self.sign_in(rng.choice(("work", "personal")))
                index.refresh()
                e = engine()
                for name, k in nicks.items():
                    kin = [x for x in work if k in work[x] and live[x].exists()]
                    r = e.search(name)
                    if kin:
                        self.assertEqual(r.verdict, "clear", (seed, step, name))
                        got = next(x for x in work if uid(x) == r.hits[0].s["id"])
                        self.assertIn(got, kin, (seed, step, name))
                    else:
                        self.assertNotEqual(r.verdict, "clear", (seed, step, name))
            for f in live.values():
                f.unlink(missing_ok=True)
            with sqlite3.connect(common.STATE_DB) as c:
                c.execute("delete from nick")

    def test_only_looking_at_a_chat_is_not_using_it(self):
        self.add(190, "Garden lights", "garden", ["plan the lights"], 5)
        b = self.hand_over(by(190), 191, days=1)
        with open(self.files[0], "a") as h:
            for text in ("<command-name>/exit</command-name><command-args></command-args>", "<local-command-stdout>Bye</local-command-stdout>"):
                h.write(json.dumps({"type": "user", "timestamp": iso(0), "message": {"content": text}}, separators=(",", ":")) + "\n")
        index.refresh()
        self.assertEqual(engine().search("garden lights").hits[0].s["key"], b["key"])

    def test_shared_title_word_asks(self):
        for n, title in ((192, "Login on phones"), (193, "Login for partners"), (194, "Login")):
            self.add(n, title, f"place{n}", ["x"] * (n - 190), 1)
        r = engine().search("login")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(194)))            # called exactly that
        self.files.pop().unlink()
        index.refresh()
        self.assertEqual(engine().search("login, add a test").verdict, "close")

    def test_old_summaries_are_cleared_away(self):
        path = launch.brief(by(1), "0" * 16)
        index.refresh()
        self.assertTrue(path.exists())
        os.utime(path, (NOW - 50 * 86400,) * 2)
        index.refresh()
        self.assertTrue(path.exists())
        os.utime(path, (NOW - 61 * 86400,) * 2)
        index.refresh()
        self.assertFalse(path.exists())

    def test_older_continuation_does_not_replace_the_original(self):
        self.add(173, "Garden plan", "studio", ["plan the garden"], 1)
        text = launch.act(by(173), "to:codex", "x y").argv[-1]
        self.add(174, [text, "ok"], 3, folder="studio", make=codex)          # the original was used after it
        e = engine()
        self.assertEqual(e.next.get("claude:" + uid(173)), None)
        self.assertEqual(e.search("garden plan").hits[0].s["id"], uid(173))

    def test_newest_picks_are_the_ones_kept(self):
        with sqlite3.connect(common.STATE_DB) as c:
            c.executemany("insert into picks values(?,?,?)", [(n, f"w{n}", "k") for n in range(1500)])
        got = index.load_state()[1]
        self.assertEqual((len(got), got[0][2]), (1000, 1499))

    def test_same_words_twice_while_busy(self):
        def queued(text):
            return {"type": "attachment", "timestamp": iso(1), "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": text}}
        def said(text):
            return {"type": "user", "timestamp": iso(1), "message": {"content": text}}
        def reply(text):
            return {"type": "assistant", "timestamp": iso(1), "message": {"content": [{"type": "text", "text": text}]}}
        self.add(175, "Repeats", "studio", ["start"], 1)
        with open(self.files[-1], "a") as h:
            for x in (queued("continue please"), reply("first answer"), said("continue please"), reply("second answer")):
                h.write(json.dumps(x, separators=(",", ":")) + "\n")
        index.refresh()
        self.assertEqual(by(175)["prompts"], 3)
        self.assertEqual([a for _, a in index.turns_of("claude:" + uid(175))][-2:], ["first answer", "second answer"])

    def test_nickname_follows_the_copy(self):
        self.add(155, "Room planner", "studio", ["plan the rooms"], 2)
        Accounts.refuse(self, self.files[0])
        index.set_nick("roomy", "claude:" + uid(155))
        self.age("nicktime", 1)
        self.add(156, "Room planner", "studio", ["plan the rooms", "go on"], 0.1, forkedFrom={"sessionId": uid(155)})
        e = engine()
        self.assertEqual(e.search("roomy, now deploy the migration").hits[0].s["id"], uid(156))
        self.assertEqual(e.nicks["roomy"], "claude:" + uid(156))

    def test_brains_own_words_do_not_count(self):
        self.add(157, "Photo sorter", "studio", ["group similar photos"], 3)
        links = index.load_links()
        for n, project in ((158, "bakery_site"), (159, "racing_app")):
            text = launch.build_on(by(157), "cache the api", "codex").argv[-1]
            self.add(n, [text, "go on"], 1, folder=project, make=codex)
            s = by(n, "codex")
            self.assertEqual((s["title"], s["first"], s["continues"]), ("cache the api", "cache the api", ""))
            for w in ("photo", "similar", "summary", "project"):
                self.assertNotIn(w, s["terms"], w)
        self.assertFalse([x for x in index.load_links() if x not in links and {"bakery_site", "racing_app"} & set(x[:2])
                          and {"similar", "project", "photos"} & set(x[3])])
        self.assertEqual(sources.own_title('This continues an earlier session called "Paper'), "Paper (continued)")
        self.assertEqual(sources.own_words("This continues to fail"), ("This continues to fail", ""))

    def picks(self):
        return len(index.load_state()[1])

    def test_only_real_choices_are_learned(self):
        for keys, more in ((["barn marmalade", "\r"], 0), (["barn marmalade", "\x1b[B", "\r"], 1), (["pottery kiln", "\r", "2"], 1)):
            before = self.picks()
            p = Pty("--window")
            p.until("B R A I N")
            for k in keys:
                p.send(k)
                p.pump(0.4)
            p.result()
            p.exit_code()
            self.assertEqual(self.picks() - before, more, keys)
        before = self.picks()
        p = Pty("barn", "marmalade")
        p.result()
        p.exit_code()
        self.assertEqual(self.picks(), before)

    def test_something_new_is_not_skipped_for_an_old_habit(self):
        self.add(160, "Kiln detection old", "pottery_two", ["kiln"], 30)
        words = search.parse("pottery two kiln").words
        for _ in range(3):
            index.learn(words, "claude:" + uid(160))
        self.assertEqual(engine().search("pottery two kiln").hits[0].s["id"], uid(160))
        self.add(161, "Kiln detection new model", "pottery_two", ["kiln"] * 30, -0.001)
        r = engine().search("pottery two kiln")
        self.assertEqual(r.verdict, "close")
        self.assertIn(uid(161), [h.s["id"] for h in r.hits[:2]])

    def test_escape_stops_an_opening(self):
        for typed in ("barn marmalade, check gate", "new claude quantum chess"):
            before = self.picks()
            p = Pty("--window")
            p.until("B R A I N")
            p.send(typed)
            p.pump(0.4)
            p.send("\r")
            p.until("Esc stops")
            p.send("\x1b")
            p.until("Nothing was opened")
            p.pump(3.2)
            self.assertFalse(p.out.exists(), typed)
            p.send("\r")                                                   # and it can still be opened after all
            p.result()
            p.exit_code()
            self.assertEqual(self.picks(), before)

    def test_leaving_during_an_opening_teaches_nothing(self):
        before = self.picks()
        p = Pty("--window")
        p.until("B R A I N")
        p.send("pottery kiln\r")
        p.until("Which one?")
        p.send("2")
        p.until("Esc stops")
        p.send("\x03")
        p.exit_code()
        self.assertFalse(p.out.exists())
        self.assertEqual(self.picks(), before)

    def test_slow_model_does_not_hold_up_new_sessions(self):
        import socket
        import threading
        srv = socket.create_server(("127.0.0.1", 0))                       # accepts, and never answers
        threading.Thread(target=lambda: [srv.accept() for _ in range(50)], daemon=True).start()
        self.files.append(claude(162, "Zebra crossing", "studio", ["zebra"], 1))
        os.environ["BRAIN_OLLAMA"] = f"http://127.0.0.1:{srv.getsockname()[1]}"
        common.save_setting("meaning", True)
        try:
            p = Pty("--window")
            p.until("recent")
            p.pump(1.5)
            p.send("zebra crossing")
            p.until("▸ 1" if False else "Zebra crossing", 4)
            p.until("opens without", 2)
            p.send("\x03")
            p.exit_code()
        finally:
            os.environ.pop("BRAIN_OLLAMA")
            common.SETTINGS.unlink()
            srv.close()


class Remembered(unittest.TestCase):
    """Things people type from memory: nearly a title, or the wrong project."""

    def setUp(self):
        self.files = []

    def tearDown(self):
        for f in self.files:
            f.unlink()
        index.refresh()

    def add(self, *a, **k):
        self.files.append(claude(*a, **k))

    def test_a_title_remembered_not_quite_right_is_not_an_order(self):
        self.add(370, "Merge main into develop and fix conflicts", "shop_floor", ["go"], 1)
        self.add(371, "Fix the build and add tests", "shop_floor", ["go"], 2)
        self.add(372, "Refactor checkout flow and add tests", "shop_floor", ["go"], 3)
        self.add(373, "Fix memory leak", "crypto_dash", ["go"], 1)
        index.refresh()
        for text, n in (("merge main and fix conflicts", 370), ("merge main and fix conflict", 370), ("fix build and add tests", 371),
                        ("refactor checkout and add tests", 372), ("crypto dash: fix memory leak", 373)):
            r = engine().search(text)
            s = next(h.s for h in r.hits if h.s["id"] == uid(n))
            said, sure = search.say(r.q, s)
            self.assertFalse(said and sure, text)
        for text, n, message in (("merge main, delete the old branch", 370, "delete the old branch"), ("crypto dash, check the graph", 373, "check the graph"),
                                 ("Fix the build and add tests, add tests for the parser", 371, "add tests for the parser")):
            r = engine().search(text)
            self.assertEqual((r.hits[0].s["id"], search.say(r.q, r.hits[0].s)), (uid(n), (message, True)), text)
        p = Pty("merge", "main", "and", "fix", "conflicts")             # typed after the command
        p.pump(2)
        self.assertFalse(p.out.exists())
        p.send("\x03")
        p.exit_code()

    def test_another_project_named_is_asked_about(self):
        self.add(374, "Fix order bug", "pizza_bot", ["go"], 1)
        for n in range(375, 379):
            self.add(n, f"Stock page {n}", "acme_shop", ["go"], 2)
        index.refresh()
        for text in ("order bug acme, check the db", "acme order bug"):
            self.assertEqual(engine().search(text).verdict, "close", text)
        for text in ("order bug pizza, check the db", "order bug, check the acme db"):
            r = engine().search(text)
            self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(374)), text)

    def test_a_named_project_beats_a_habit(self):
        self.add(380, "Fix login bug", "acme_shop", ["go"], 2)
        self.add(381, "Fix login bug", "gym_tracker", ["go"], 3)
        index.refresh()
        ss, _ = index.load()
        picks = [(frozenset(search.parse("login bug").words), "claude:" + uid(380), 1e9 + n) for n in range(3)]
        e = search.Engine(ss, picks=picks)
        self.assertEqual(e.search("login bug").hits[0].s["id"], uid(380))
        r = e.search("gym login bug")
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("clear", uid(381)))

    def test_a_codex_copy_is_a_side_road(self):
        a = codex(382, ["plan the pond"], 3)
        b = codex(383, ["plan the pond", "try a fountain"], 1, forked_from_id=uid(382))
        self.files += [a, b]
        index.refresh()
        e = search.Engine(index.load()[0], nicks={"pond": "codex:" + uid(382)}, nick_times={"pond": 1})
        self.assertEqual(e.search("pond").hits[0].s["id"], uid(382))
        self.assertIn("codex:" + uid(383), {h.s["key"] for h in e.search("pond").hits})

    def opens(self, e, text):
        """(verdict, title of the first one, message, is that certain)"""
        if e.new_chat(text):
            return "new",
        r = e.search(text)
        return (r.verdict, r.hits[0].s["title"], *search.say(r.q, r.hits[0].s, r.hits[0].nick)) if r.hits else (r.verdict,)

    def test_titles_that_look_like_something_else(self):
        titles = ("Hi-fi shop, add search", "Hello, payments", "Payments", "Learning C++", "Learning C#", "Learning C", "Bakery site",
                  "Bakery site run tests", "Tent shop login", "Thanks page", "Deploy server", "New test server", "New Codex plugin", "New chat",
                  "Create a new session for logged-in users", "Last week", "What is this", "Card", "Now playing screen", "Open the gate plan",
                  "Cart", "Codex, deploy ok")
        for n, title in enumerate(titles, 800):
            self.add(n, title, "studio", [f"question {n}"], n - 799)
        index.refresh()
        e = engine()
        for title in titles:
            for typed in (title, title.lower(), title.upper(), title + "?"):
                got = self.opens(e, typed)
                if title == "New chat" and typed[-1] != "?":
                    self.assertEqual(got, ("new",), typed)
                elif title == "Last week":
                    self.assertEqual(got[:3], ("close", title, ""), typed)      # may mean the chats of last week
                else:
                    self.assertEqual(got, ("clear", title, "", True), typed)
            if title not in ("New chat", "Last week"):
                self.assertEqual(self.opens(e, title + ", explain the last part"), ("clear", title, "explain the last part", True), title)
        for typed, want in (
                ("Thanks for the tent shop login, now deploy the server", ("clear", "Tent shop login", "now deploy the server", True)),
                ("good morning, payments", ("clear", "Payments", "", True)),
                ("bakery site, run tests", ("clear", "Bakery site", "run tests", False)),
                ("cart, run it", ("clear", "Cart", "run it", True)),
                ("please open the bakery site, add bread", ("clear", "Bakery site", "add bread", True)),
                ("now open tent shop login, add photos", ("clear", "Tent shop login", "add photos", True)),
                ("please find duplicates in the tent shop login", ("clear", "Tent shop login", "please find duplicates in the tent shop login", False)),
                ("new test page", ("new",)), ("new codex fix the lamp", ("new",))):
            self.assertEqual(self.opens(e, typed), want, typed)
        self.assertFalse(self.opens(e, "tent shop, login: the button is broken")[3])

    def test_a_word_the_chat_does_not_have_is_not_ignored(self):
        titles = ("Letter to Anna", "Review PR #1234", "Staging deploy script", "Homework sheet 4", "Garden layout 2025", "Trip to Porto",
                  "Translate letter to German, make it polite")
        for n, title in enumerate(titles, 840):
            self.add(n, title, "studio", ["go"], n - 839)
        index.refresh()
        e = engine()
        for typed in ("letter to maria, make it short", "pr 99, merge it", "review pr 1235, check the tests", "review pr 123, check the tests",
                      "production deploy script, run it", "homework sheet 5, solve it", "garden layout 2026, add a pond", "trip to lisbon"):
            got = self.opens(e, typed)
            self.assertIn(got[0], ("close", "weak", "none"), (typed, got))
        got = self.opens(e, "translate mail to german, make it polite")
        self.assertFalse(got[0] == "clear" and got[3], got)
        for typed, title in (("letter to anna, make it short", 0), ("pr 1234, merge it", 1), ("stagin deploy script, run it", 2), ("porto trip", 5),
                             ("thanks, the garden layout 2025, add a pond", 4)):
            self.assertEqual(self.opens(e, typed)[:2], ("clear", titles[title]), typed)
        p = Pty("--window")
        p.until("recent")
        p.send("review pr 1235, check the tests\r")
        p.until("Which one?")
        self.assertFalse(p.out.exists())
        p.close()

    def test_nothing_of_a_message_is_lost(self):
        titles = ("Footer redesign", "Checkout page", "Checkout slow", "Mobile menu", "Compare heat pumps", "Compare heat pumps and list prices",
                  "Refactor payment module and write tests", "Why is the search slow", "Rename variables, clean up imports, and run linter",
                  "New Claude skill for invoices")
        for n, title in enumerate(titles, 850):
            self.add(n, title, "studio", ["go"], n - 849)
        index.refresh()
        e = engine()
        for typed, title, message, sure in (
                ("fix the footer, then deploy it", 0, "fix the footer, then deploy it", False),
                ("footer redesign, then deploy it", 0, "then deploy it", None),
                ("checkout page and run `npm test` and tell me what fails", 1, "run `npm test` and tell me what fails", True),
                ("checkout page and deploy, then check the logs", 1, "deploy, then check the logs", None),
                ("checkout slow — add an index", 2, "add an index", True), ("checkout slow – add an index", 2, "add an index", True),
                ("mobile menu can you make it work", 3, "can you make it work", False),
                ("mobile menu, 👍", 3, "👍", False),
                ("Compare heat pumps and list prices and open a pull request", 5, "open a pull request", False),
                ("Compare heat pumps and list prices with a chart", 5, "with a chart", False),
                ("Refactor payment module and write tests and open a pull request", 6, "open a pull request", False),
                ("why is the search slow? add an index", 7, "add an index", True), ("why is the search slow? why?", 7, "why?", False)):
            got = self.opens(e, typed)
            self.assertEqual((got[1:3], got[3] if sure is not None else None), ((titles[title], message), sure), typed)
        got = self.opens(e, "open rename variables, clean up imports and run lint")
        self.assertFalse(got[0] == "clear" and got[2] and got[3], got)
        self.assertEqual(self.opens(e, "new claude skill for invoice")[:2], ("close", titles[9]))
        for typed in ("new claude lamp", "new codex fix the invoices", "new claude"):
            self.assertEqual(self.opens(e, typed), ("new",), typed)

    def test_what_belongs_to_the_name_and_what_does_not(self):
        titles = ("Set up CI and deploy to staging", "Search and sort lists", "Import and export dialog", "Refactor payment module and write tests",
                  "Compare heat pumps", "Compare heat pumps and list prices", "Meal plan", "Meal plan update script for school", "Checkout page",
                  "Wedding website", "Chess clock", "New Claude skill for invoices", "Release notes v2.1", "Deploy server")
        for n, title in enumerate(titles, 870):
            self.add(n, title, "studio", ["go"], n - 869)
        index.refresh()
        e = engine()
        for typed, title, message, sure in (
                ("set up ci and deploy, fix the badge", 0, "fix the badge", True), ("search and sort, make it faster", 1, "make it faster", True),
                ("import and export, add csv", 2, "add csv", True),
                ("Refactor payment module and write tests with pytest", 3, "with pytest", False),
                ("compare heat pumps list prices", 5, "", True), ("meal plan update scrip for school", 7, "", True),
                ("meal plan update script for school, add pizza", 7, "add pizza", True),
                ("checkout page, ::before is broken", 8, "::before is broken", True), ("checkout page .env file is missing", 8, ".env file is missing", False),
                ("checkout page `npm test` fails", 8, "`npm test` fails", False), ("checkout page 👍", 8, "👍", False),
                ("checkout page please open a PR", 8, "open a PR", False),
                ("let's continue the wedding website, add photos", 9, "add photos", True),
                ("can you continue the chess clock, add a pause", 10, "add a pause", True),
                ("release notes 2.1, add the date", 12, "add the date", True), ("server and deploy, then check the logs", 13, "deploy, then check the logs", None)):
            got = self.opens(e, typed)
            self.assertEqual((got[1:3], got[3] if sure is not None else None), ((titles[title], message), sure), (typed, got))
            if sure:
                self.assertEqual(got[0], "clear", typed)
        self.assertEqual(self.opens(e, "new claude skill for invoice, add tax")[:3], ("close", titles[11], "add tax"))
        p = Pty("search", "and", "sort,", "make", "it", "faster")
        self.assertEqual(p.result()[1:4], ["--resume", uid(871), "make it faster"])
        p.exit_code()

    def test_a_whole_first_message_pasted_again(self):
        text = "Please look at the tide table, " + "and draw each of the lighthouse rooms with all of their windows " * 6 + ", then stop"
        self.add(862, "", "studio", [text, "ok"], 1)
        index.refresh()
        got = self.opens(engine(), text)
        self.assertTrue(got[1].endswith("…"), got)
        self.assertEqual(got[2:], (text, False))
        e = search.Engine(index.load()[0], nicks={"c": "claude:" + uid(862)})
        self.assertEqual(self.opens(e, "c, go on")[2:], ("go on", True))
        self.assertEqual(self.opens(e, "c")[2:], ("", True))

    def test_a_title_is_not_outvoted(self):
        self.add(830, "Login page", "studio", ["hello"], 40)
        self.add(831, "Login page redesign", "studio", ["purple ribbon with gold lace around the velvet cushion"] * 30, 0.1)
        index.refresh()
        ss, _ = index.load()
        words = frozenset(search.parse("login page").words)
        for picks in ([], [(words, "claude:" + uid(831), 2e9 + n) for n in range(4)]):
            r = search.Engine(ss, picks=picks).search("login page, put a purple ribbon with gold lace around the velvet cushion")
            self.assertEqual(r.hits[0].s["id"], uid(830))
            self.assertIn(r.verdict, ("clear", "close"))

    def test_nicknames_beside_titles(self):
        self.add(832, "Card", "studio", ["go"], 1)
        self.add(833, "Something else", "studio", ["go"], 1)
        index.refresh()
        ss, _ = index.load()
        e = search.Engine(ss, nicks={"cart": "claude:" + uid(833), "codex deploy ok": "claude:" + uid(833)})
        self.assertEqual(self.opens(e, "card"), ("clear", "Card", "", True))
        self.assertEqual(self.opens(e, "codex, deploy ok"), ("clear", "Something else", "", True))
        r = e.search("cartt")                       # a typo
        self.assertEqual((r.verdict, r.hits[0].s["id"]), ("close", uid(833)))
        self.assertEqual(e.blend(r, [("claude:" + uid(832), 0.9)]).hits[0].s["id"], uid(833))

    def test_small_words(self):
        self.assertEqual(search.parse_new("new chat about gdpr"), ("", "gdpr"))
        for text in ("say hello", "tell me where we stopped"):
            self.assertEqual((search.parse("night owl, " + text).message, search.parse("night owl, " + text).sure), (text, True))


class Terminal(unittest.TestCase):
    """The tool that runs inside the window."""

    def test_the_terminal_comes_back_as_it_was(self):
        code = """
import os, sys, termios
sys.path.insert(0, sys.argv[1])
from brainlib import system
before = termios.tcgetattr(0)
tool = "stty raw -echo; kill -STOP $$; echo went-on; kill -TSTP $$; echo again; exit 3"
got = system.run_in_window(["/bin/sh", "-c", tool], "/", dict(os.environ))
print("code", got[0], "same", termios.tcgetattr(0) == before, "ours", os.tcgetpgrp(0) == os.getpgrp(), "end")
"""
        import pty
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, [sys.executable, "-c", code, str(ROOT)])
        seen, end = b"", time.time() + 20
        try:
            while b"end" not in seen and time.time() < end:
                if select.select([fd], [], [], 0.2)[0]:
                    seen += os.read(fd, 4096)
        except OSError:
            pass
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)
        self.assertIn(b"went-on", seen)
        self.assertIn(b"again", seen)
        self.assertIn(b"code 3 same True ours True", seen)


class Awkward(unittest.TestCase):
    def test_narrow_and_tall_does_not_freeze(self):
        p = Pty("--window", size=(45, 16))
        p.pump(1)
        p.send("\x1b[B")
        p.pump(0.5)
        p.send("\x03")
        self.assertEqual(p.exit_code(3), 0)
        for n in (-3, 0, 1, 2):
            self.assertLessEqual(len(ui.wrap("日本 語 word " * 9, n, 3)), 3)

    def test_large_paste(self):
        p = Pty("--window")
        p.until("B R A I N")
        text = "barn marmalade, " + "and also this part " * 3000
        t0 = time.time()
        p.type_long("\x1b[200~" + text + "\x1b[201~")
        p.until("will say", 10)
        p.send("\x03")
        self.assertEqual(p.exit_code(3), 0)
        self.assertLess(time.time() - t0, 9)

    def test_typing_before_the_window_is_ready(self):
        for _ in range(3):
            p = Pty("--window")
            for ch in "barn marmalade, check gate":
                os.write(p.fd, ch.encode())
                p.pump(0.02)
            p.until("will say: “check gate”")
            p.pump(0.3)
            p.send("\r")
            self.assertEqual(p.result()[1:4], ["--resume", uid(3), "check gate"])
            p.exit_code()

    def test_stalled_paste_never_presses_enter(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("\x1b[200~barn marmalade, delete the old rows")
        p.pump(2.2)
        p.send("\r\nbut NOT the ones from this year\rreally")
        p.pump(2)
        p.send("\r")                                              # looks like a key, may still be the paste
        p.pump(1.2)
        self.assertFalse(p.out.exists())
        p.send(" not\x1b[201~")
        p.pump(0.4)
        p.send("\r")
        said = " ".join(p.result()[3:])
        for part in ("delete the old rows", "but NOT the ones", "really", " not"):
            self.assertIn(part, said)
        p.exit_code()
        k = ui.Keys()                                             # and if the end never comes, Enter works the second time
        k.feed(b"\x1b[200~abc")
        k.last -= 5
        self.assertEqual(k.idle(), [("text", "abc")])
        self.assertEqual(k.feed(b"\r"), [("text", "\n")])
        for _ in range(3):
            k.last -= 5
            self.assertEqual(k.idle(), [])                          # waiting longer changes nothing
        k.pressed -= 1
        self.assertEqual(k.feed(b"\r"), [("key", "enter")])
        self.assertEqual(k.feed(b"x"), [("text", "x")])
        k = ui.Keys()                                             # the end marker in two pieces, after a stall
        k.feed(b"\x1b[200~abc")
        k.last -= 5
        k.idle()
        self.assertEqual(k.feed(b"def\x1b[20"), [("text", "def")])
        self.assertEqual(k.feed(b"1~\r"), [("key", "enter")])

    def test_blank_floods_are_quick(self):
        t = time.process_time()
        for text in (" " * 1_000_000, "I worked on something similar before, " * 20_000, "\n" * 500_000 + "x"):
            sources.own_words(text)
            sources.own_title(text)
        self.assertLess(time.process_time() - t, 1)

    def test_paste_that_never_ends(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("\x1b[200~barn marmalade")
        p.until("opens without", 6)
        p.send("\x03")
        self.assertEqual(p.exit_code(3), 0)

    def test_terminal_that_does_not_tell_its_size(self):
        p = Pty("--window", size=(0, 0))
        p.until("F4 switch")
        p.close()

    def test_without_any_input(self):
        r = subprocess.run(f"{ROOT}/bin/brain barn marmalade <&-", shell=True, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Marmalade", r.stdout)

    def test_absurd_settings_file(self):
        common.ensure_dirs()
        common.SETTINGS.write_text("[" * 100_000)
        try:
            self.assertFalse(common.settings()["skip_permissions"])
            self.assertRaises(ValueError, common.save_setting, "animation", True)
        finally:
            common.SETTINGS.unlink()

    def test_tabs_become_spaces(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("\x1b[200~barn marmalade, add\ta column\x1b[201~")
        p.until("will say: “add a column”")
        p.close()

    def test_many_scripts(self):
        titles = {"दुकान लॉगिन पेज": "लॉगिन", "修复登录页面错误": "登录", "ログイン画面の修正": "画面", "แก้ไขหน้าเข้าสู่ระบบ": "หน้า",
                  "로그인 페이지 수정": "로그인", "إصلاح صفحة الدخول": "الدخول", "தமிழ் பக்கம்": "தமிழ்", "Café réservé": "réservé",
                  "Исправить вход": "вход"}
        files = [claude(100 + n, t, f"lang{n}", [t], 1) for n, t in enumerate(titles)]
        index.refresh()
        e = engine()
        try:
            for n, (title, part) in enumerate(titles.items()):
                self.assertEqual(e.search(title).hits[0].s["id"], uid(100 + n), title)
                self.assertIn(uid(100 + n), [h.s["id"] for h in e.search(part).hits[:2]], part)
                self.assertEqual(e.search(title).q.message, "")
        finally:
            for f in files:
                f.unlink()
            index.refresh()

    def test_only_codex_installed(self):
        saved = {k: os.environ[k] for k in ("BRAIN_CLAUDE_BIN", "BRAIN_AGY_BIN")}
        os.environ.update({k: "/nowhere" for k in saved})
        try:
            self.assertEqual(launch.new("", "fix it").argv[0], str(ENV["BRAIN_CODEX_BIN"]))
        finally:
            os.environ.update(saved)

    def test_mixed_scripts_and_accents(self):
        f = claude(120, "修复登录bug", "tools", ["x y"], 1)
        g = claude(121, "Mu" + chr(0x308) + "ller invoice", "tools", ["x y"], 1)
        index.refresh()
        try:
            self.assertEqual(engine().search("登录bug").hits[0].s["id"], uid(120))
            self.assertIn(uid(120), [h.s["id"] for h in engine().search("bug").hits])
            self.assertEqual(engine().search("müller").hits[0].s["id"], uid(121))
        finally:
            f.unlink()
            g.unlink()
            index.refresh()

    def test_chinese_prefixes(self):
        f = claude(67, "登录页面设计", "tools", ["做一个登录页面设计"], 1)
        index.refresh()
        self.assertEqual(engine().search("登录").hits[0].s["id"], uid(67))
        f.unlink()
        index.refresh()

    def test_nothing_matches_stays_after_the_sessions_are_read(self):
        p = Pty("--window")
        p.send("qqzzxx vvkkjj\r")
        p.until("Press 0")
        p.pump(2.5)                                          # by now the sessions were read again
        p.send("0")                                          # still an answer, not a letter
        self.assertIn("qqzzxx vvkkjj", p.result())
        p.exit_code()

    def test_enter_before_the_sessions_are_read(self):
        f = claude(69, "Newsletter signup", "tools", ["newsletter"], 1)              # made since the last start
        p = Pty("--window")
        p.send("newsletter signup\r")
        p.until("Newsletter signup")
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(69)])
        p.exit_code()
        f.unlink()
        index.refresh()

    def test_new_sessions_appear_even_if_a_row_was_chosen_early(self):
        f = claude(68, "Zeppelin hangar", "tools", ["zeppelin"], 1)      # not indexed yet
        p = Pty("--window")
        p.until("recent")
        p.send("\x1b[B")
        p.pump(2)
        p.send("zeppelin")
        p.until("Zeppelin hangar")
        p.close()
        f.unlink()
        index.refresh()

    def test_card_in_a_normal_terminal(self):
        for rows in (24, 30, 34, 42):
            p = Pty("--window", size=(rows, 80))
            p.until("B R A I N")
            p.send("barn marmalade")
            p.until("opens without")
            p.send("\x1b[B")
            p.until("you asked")
            p.until("it ended")
            p.close()

    def test_one_endless_word(self):
        p = Pty("--window")
        p.until("B R A I N")
        text = "\x1b[200~fix " + "x" * 50_000 + " end\x1b[201~"
        p.type_long(text)
        p.pump(1)
        t0 = time.time()
        p.send("\x17\x17\x17")
        p.until("explore your brain", 4)
        self.assertLess(time.time() - t0, 4)
        p.close()

    def test_long_paste_arrives_whole(self):
        body = " ".join(f"word{n}" for n in range(3000))
        p = Pty("--window")
        p.until("B R A I N")
        p.type_long("\x1b[200~barn marmalade, fix this: " + body + "\x1b[201~")
        p.pump(1)
        p.send("\r")
        p.pump(1)
        if not p.out.exists():
            p.send("1")
        self.assertIn("fix this: " + body, p.result())
        p.exit_code()

    def test_small_window_still_shows_the_choices(self):
        p = Pty("--window", size=(12, 80))
        p.until("F4 switch")
        p.send("robot arm pick\r")
        p.until("new chat that reads the old one first")
        p.until("Robot arm pick")
        p.close()

    def test_first_run_with_nothing_at_all(self):
        env = {k: str(TMP / "void" / k) for k in ENV if k.endswith("_DIR") or k in ("BRAIN_NOTES", "BRAIN_DATA", "BRAIN_CONFIG")}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            p = Pty("--window")
            p.until("No sessions found yet")
            p.close()
            p = Pty("hello", "there")
            p.until("No sessions found")
            self.assertEqual(p.exit_code(), 1)
        finally:
            os.environ.update({k: v for k, v in old.items() if v})

    def test_no_color(self):
        os.environ["NO_COLOR"] = "1"
        try:
            p = Pty("--window")
            p.until("explore your brain")
            self.assertNotIn("\x1b[38;2;", p.seen)
            p.close()
        finally:
            del os.environ["NO_COLOR"]

    def test_own_settings_that_skip_prompts_are_mentioned(self):
        common.save_setting("claude_args", ["--permission-mode", "acceptEdits"])
        self.assertTrue(launch.own_bypass())
        p = Pty("--window")
        p.until("your own Claude settings skip")
        p.close()
        common.SETTINGS.unlink()
        self.assertFalse(launch.own_bypass())


class Accounts(unittest.TestCase):
    """A chat started on another Claude account is refused until it continues in a copy."""

    def refuse(self, f):
        with open(f, "a") as h:
            h.write(json.dumps({"type": "assistant", "timestamp": iso(0.5), "isApiErrorMessage": True,
                                "apiError": "stored_login_refused", "message": {"content": [
                                    {"type": "text", "text": "Nothing was sent: this session can't continue"}]}},
                               separators=(",", ":")) + "\n")

    def test_refused_chat_offers_a_copy(self):
        f = claude(20, "Lantern festival", "tools", ["plan the lantern route"], 1, reply="Route is ready.")
        self.refuse(f)
        index.refresh()
        s = by(20)
        self.assertEqual((s["account"], s["last"]), ("other", "Route is ready."))
        self.assertEqual(launch.check(s, {}).problem, "account")
        common.save_setting("copy_on_switch", False)
        self.addCleanup(common.save_setting, "copy_on_switch", True)
        p = Pty("--window")
        p.until("B R A I N")
        p.send("lantern festival, add a map\r")
        p.until("belongs to another Claude account")
        self.assertFalse(p.out.exists())
        p.send("c")
        self.assertEqual(p.result()[1:5], ["--resume", uid(20), "--fork-session", "add a map"])
        p.exit_code()
        # once the copy has carried on, the refused original steps aside
        g = claude(21, "Lantern festival", "tools", ["plan the lantern route", "add a map"], 0.1,
                   forkedFrom={"sessionId": uid(20), "messageUuid": "x"})
        index.refresh()
        self.assertEqual(by(20)["hidden"], "continued in a copy")
        self.assertEqual((by(21)["hidden"], by(21)["account"]), ("", ""))
        # back on the first account it answers again, so it is a normal chat again
        with open(f, "a") as h:
            h.write(json.dumps({"type": "assistant", "timestamp": iso(0), "message": {
                "content": [{"type": "text", "text": "Welcome back."}]}}, separators=(",", ":")) + "\n")
        index.refresh()
        self.assertEqual((by(20)["hidden"], by(20)["account"]), ("", ""))
        f.unlink()
        g.unlink()
        index.refresh()
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")

    def test_always_in_a_copy(self):
        """One Enter is enough, and the screen says it is a copy. Who wants to be asked can be, until "always"."""
        f = claude(20, "Lantern festival", "tools", ["plan the lantern route"], 1, reply="Route is ready.")
        self.refuse(f)
        index.refresh()
        run = lambda *a: subprocess.run([ROOT / "bin/brain", "accounts", *a], capture_output=True, text=True).stdout
        copy = ["--resume", uid(20), "--fork-session", "add a map"]
        try:
            self.assertIn("without asking", run())                # as it comes
            p = Pty("--window")
            p.until("B R A I N")
            p.send("lantern festival, add a map")
            p.until("in a copy on this account: “add a map”")
            p.send("\r")
            self.assertEqual(p.result()[1:5], copy)
            p.exit_code()
            p = Pty("lantern festival, add a map")
            p.until("goes on in a copy, on the account you use now")
            self.assertEqual(p.result()[1:5], copy)
            p.exit_code()
            self.assertIn("asks before", run("ask"))
            for _ in range(2):                                 # a copy once is not a copy always
                p = Pty("--window")
                p.until("B R A I N")
                p.send("lantern festival, add a map\r")
                p.until("don't ask again")
                p.send("c")
                self.assertEqual(p.result()[1:5], copy)
                p.exit_code()
                self.assertFalse(common.settings()["copy_on_switch"])
            p = Pty("--window")
            p.until("B R A I N")
            p.send("lantern festival, add a map\r")
            p.until("don't ask again")
            p.send("a")
            self.assertEqual(p.result()[1:5], copy)
            p.exit_code()
            self.assertIn("without asking", run())
            p = Pty("--window")
            p.until("B R A I N")
            p.send("lantern festival, add a map\r")           # no question now
            self.assertEqual(p.result()[1:5], copy)
            p.exit_code()
            running = {"claude:" + uid(20): os.getpid()}
            self.assertEqual(launch.check(by(20), running).go, "fork")   # a copy is safe while the original is open
            self.assertIn("asks before", run("ask"))
            self.assertEqual(launch.check(by(20), {}).go, "")
            p = Pty("lantern festival, add a map")             # the same question on the command line
            p.until("Choice")
            p.send("a\r")
            self.assertEqual(p.result()[1:5], copy)
            p.exit_code()
            self.assertTrue(common.settings()["copy_on_switch"])
        finally:
            common.save_setting("copy_on_switch", True)
            f.unlink()
            index.refresh()
            with sqlite3.connect(common.STATE_DB) as c:
                c.execute("delete from picks")

    def test_escape_lets_go_step_by_step(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x1b[B\x14")
        p.until("continues in a copy")
        p.send("\x1b")
        p.until("opens without")                              # words kept, choice gone
        p.send("\x1b")
        p.until("explore your brain")
        p.close()

    def test_a_copy_on_the_same_account_hides_nothing(self):
        f = claude(27, "Both useful", "tools", ["one way"], 2)
        g = claude(28, "Both useful", "tools", ["one way", "other way"], 1, forkedFrom={"sessionId": uid(27)})
        index.refresh()
        self.assertEqual((by(27)["hidden"], by(28)["hidden"]), ("", ""))
        f.unlink()
        g.unlink()
        index.refresh()

    def test_which_copy_hides_the_original(self):
        f = claude(23, "Paper boats", "tools", ["fold paper boats"], 5)
        self.refuse(f)                                              # refused half a day ago
        old = claude(24, "Paper boats", "tools", ["fold", "x"], 6, forkedFrom={"sessionId": uid(23)})
        index.refresh()
        self.assertEqual(by(23)["hidden"], "")                      # the original was used after that copy
        gone = claude(25, "Paper boats", "tools", ["fold", "y"], 0.1, forkedFrom={"sessionId": uid(23)}, entrypoint="sdk-cli")
        index.refresh()
        self.assertEqual(by(23)["hidden"], "")                      # a hidden copy hides nothing
        new = claude(26, "Paper boats", "tools", ["fold", "z"], 0.1, forkedFrom={"sessionId": uid(23)})
        index.refresh()
        self.assertEqual(by(23)["hidden"], "continued in a copy")
        for x in (f, old, gone, new):
            x.unlink()
        index.refresh()

    def test_the_chat_says_whose_it_is(self):
        """Asked after every switch, back and forth between three accounts, though Claude never refused yet."""
        def sign_in(name):
            common.CLAUDE_JSON.write_text(json.dumps({"oauthAccount": {"accountUuid": name, "organizationUuid": "o"}}))
            index.refresh()

        def owned(f, name):
            with open(f, "a") as h:
                h.write(json.dumps({"type": "session-owner", "accountUuid": name, "organizationUuid": "o", "via": "x"},
                                   separators=(",", ":")) + "\n")
        files = {n: claude(n, f"Lamp number {n}", "tools", ["build a lamp"], 3) for n in (60, 61, 62, 63)}
        try:
            for n, name in ((60, "ann"), (61, "bob"), (62, "cat")):
                owned(files[n], name)
            for name in ("ann", "bob", "cat", "bob", "ann"):
                sign_in(name)
                for n, mine in ((60, "ann"), (61, "bob"), (62, "cat")):
                    self.assertEqual(launch.check(by(n), {}).problem, "" if mine == name else "account", (name, n))
                self.assertEqual(by(63)["account"], "")              # an older chat, which does not say
            owned(files[60], "bob")                                  # the last one counts
            index.refresh()
            self.assertEqual((by(60)["account"], by(61)["account"]), ("other", "other"))
            owned(files[60], None)                                   # damaged: what was known stays
            index.refresh()
            self.assertEqual(by(60)["account"], "other")
            for name in (b'"ann"', b'"bob"'):
                self.assertNotIn(name, common.INDEX_DB.read_bytes())
        finally:
            common.CLAUDE_JSON.unlink(missing_ok=True)
            for f in files.values():
                f.unlink()
            index.refresh()

    def test_switch_is_known_before_claude_refuses(self):
        def sign_in(name):
            common.CLAUDE_JSON.write_text(json.dumps({"oauthAccount": {"accountUuid": name, "organizationUuid": "o"}}))

        def reply(f, text):
            with open(f, "a") as h:
                h.write(json.dumps({"type": "assistant", "timestamp": iso(-0.0001), "message": {
                    "content": [{"type": "text", "text": text}]}}, separators=(",", ":")) + "\n")
        sign_in("work")
        f = claude(22, "Kite workshop", "tools", ["plan the kite workshop"], 3)
        index.refresh()                                   # first look: nothing is assumed
        self.assertEqual(by(22)["account"], "")
        reply(f, "Ten kites, two hours.")
        index.refresh()                                   # it answered while "work" was signed in
        sign_in("personal")
        index.refresh()
        s = by(22)
        self.assertEqual((s["account"], launch.check(s, {}).problem), ("other", "account"))
        self.assertEqual(by(3)["account"], "")            # chats it knows nothing about are left alone
        sign_in("work")
        index.refresh()
        self.assertEqual(by(22)["account"], "")           # switching back: a normal chat again
        self.refuse(f)
        index.refresh()
        self.assertEqual(by(22)["account"], "")           # an old refusal does not outweigh knowing the owner
        for bad in ("{}", "nonsense", '{"oauthAccount": null}'):
            common.CLAUDE_JSON.write_text(bad)
            index.refresh()
        self.assertNotIn(b"personal", common.STATE_DB.read_bytes())
        common.CLAUDE_JSON.unlink()
        f.unlink()
        index.refresh()

    def test_copy_choice_does_not_stick_to_another_row(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("robot arm pick")                              # its folder is gone
        p.until("opens without")
        p.send("\x14")
        p.until("continues in a copy")
        p.send("\r")
        p.until("gone or was moved")                          # a copy needs the folder too
        self.assertFalse(p.out.exists())
        p.close()
        p = Pty("--window")
        p.until("B R A I N")
        p.send("pottery kiln")
        p.until("opens without")
        p.send("\x14")
        p.until("continues in a copy")
        p.send("\x1b[B")
        p.until("opens without")
        p.close()

    def test_copy_key(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x14")
        p.until("continues in a copy")
        p.send("\r")
        self.assertEqual(p.result()[1:4], ["--resume", uid(3), "--fork-session"])
        p.exit_code()


class Launch(unittest.TestCase):
    def test_commands_have_no_permission_flags(self):
        p = launch.resume(by(1), "--dangerously-skip-permissions")
        self.assertEqual(p.argv[1:], ["--resume", uid(1), " --dangerously-skip-permissions"])
        self.assertEqual(p.cwd, str(WORK / "pottery_co"))
        p = launch.resume(by(100, "agy"), "hi")
        self.assertEqual(p.argv[1:], ["--conversation", uid(100), "-i", " hi"])
        self.assertEqual(launch.resume(by(1)).argv[1:], ["--resume", uid(1)])
        self.assertRaises(launch.LaunchError, launch.resume, by(1), "x" * 200_000)
        c = by(300, "codex")
        self.assertEqual(launch.resume(c, "go on").argv[1:], ["resume", uid(300), "go on"])
        self.assertEqual(launch.resume(c, fork=True).argv[1:], ["fork", uid(300)])
        self.assertEqual(launch.new("codex", "review").argv[1:], [" review"])

    def test_arguments_are_safe(self):
        for text in ("-x", "--help", "review", "update", "-x y z", "--resume other"):
            for p in (launch.resume(by(1), text), launch.new("claude", text), launch.resume(by(300, "codex"), text), launch.new("codex", text)):
                self.assertEqual(p.argv[-1], " " + text)
        self.assertNotIn("\0", launch.resume(by(1), "a\0b c").argv[-1])
        long = "word " * 15_000
        self.assertEqual(launch.resume(by(1), long).argv[-1], long.strip())
        q = search.parse("pottery kiln, " + long)
        self.assertEqual(q.message, long.strip())
        self.assertEqual(launch._env(launch.resume(by(1)))["PWD"], str(WORK / "pottery_co"))

    def test_open_warning_for_every_tool(self):
        for s in (by(1), by(100, "agy"), by(300, "codex")):
            self.assertEqual(launch.check(s, {s["key"]: os.getpid()}).problem, "running", s["tool"])
        both = launch.check(dict(by(1), account="other"), {"claude:" + uid(1): os.getpid()})
        self.assertEqual(both.problem, "account")
        self.assertIn("also open", both.text)
        self.assertEqual(launch.check(dict(by(300, "codex"), ref="/x/archived_sessions/y"), {}).problem, "archived")

    def test_programs_are_found_before_the_folder_changes(self):
        old, here = os.environ["PATH"], os.getcwd()
        os.environ.pop("BRAIN_CLAUDE_BIN")
        home, common.HOME = common.HOME, TMP / "nohome"
        (WORK / "node_bin").mkdir(exist_ok=True)
        (WORK / "node_bin/claude").write_text("#!/bin/sh\n")
        (WORK / "node_bin/claude").chmod(0o755)
        os.chdir(WORK)
        os.environ["PATH"] = "node_bin"
        try:
            self.assertEqual(common.tool_bin("claude"), str(WORK / "node_bin/claude"))
        finally:
            os.environ["PATH"] = old
            os.environ["BRAIN_CLAUDE_BIN"] = str(ENV["BRAIN_CLAUDE_BIN"])
            os.chdir(here)
            common.HOME = home

    def test_checks(self):
        self.assertEqual(launch.check(by(1), {}).problem, "")
        self.assertEqual(launch.check(by(1), {"claude:" + uid(1): os.getpid()}).problem, "running")
        self.assertEqual(launch.check(by(5), {}).problem, "moved")
        self.assertEqual(launch.check(by(200), {}).problem, "note")
        self.assertEqual(launch.check(by(101, "agy"), {}).problem, "app")
        self.assertRegex(launch.act(by(200), "fresh", "go on").argv[-1], re.escape(str(launch.brief(by(200)))[:-3]) + r"\.[0-9a-f]{16}\.md")
        self.assertIn(by(200)["ref"], launch.brief(by(200)).read_text())
        self.assertIn("Bread oven timer (continued)", launch.act(by(200), "fresh").argv)
        self.assertIn("--fork-session", launch.act(by(1), "fork").argv)

    def test_lock_list_with_odd_lines_and_gaps(self):
        class Fake:
            calls = 0

            def __init__(self, *_):
                pass

            def read_text(self):
                Fake.calls += 1
                rest = "2: FLOCK  ADVISORY  WRITE 42 00:33:777 0 EOF\n" if Fake.calls == 2 else ""       # left out of the others
                return "1: FLOCK  ADVISORY  WRITE -1 <none>:0 0 EOF\n1: -> FLOCK ADVISORY WRITE 9 00:33:5 0 EOF\nodd\n" + rest
        real, sources.Path = sources.Path, Fake
        try:
            self.assertEqual(sources._lock_holders(), {777: 42})
        finally:
            sources.Path = real

    def test_running_detection(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        (d / "1.json").write_text(json.dumps({"pid": pid, "sessionId": uid(1), "procStart": start}))
        (d / "2.json").write_text(json.dumps({"pid": pid, "sessionId": uid(2), "procStart": "1"}))
        lock = ENV["BRAIN_GEMINI_DIR"] / f"antigravity-cli/presence/{uid(100)}.lock"
        locks = ENV["BRAIN_CODEX_DIR"] / "thread-writer-locks"
        locks.mkdir(exist_ok=True)
        with open(locks / f"{uid(300)}.lock", "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            self.assertEqual("codex:" + uid(300) in sources.running(), LINUX)       # only Linux tells who holds a lock
        with open(lock, "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            self.assertEqual(set(sources.running()), {"claude:" + uid(1), "agy:" + uid(100)} if LINUX else {"claude:" + uid(1), "claude:" + uid(2)})
        self.assertEqual(set(sources.running()), {"claude:" + uid(1)} if LINUX else {"claude:" + uid(1), "claude:" + uid(2)})
        for f in d.iterdir():
            f.unlink()


class FakeOllama:
    """Stands in for the local model: words with one meaning share a direction."""
    SAME = [{"kiln", "hearth", "furnace", "stove"}, {"jam", "jelly", "marmalade", "preserve"}, {"colour", "color", "paint"}]

    def __enter__(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                vecs = []
                for text in body["input"]:
                    words = {w.lower().rstrip("s") for w in re.findall(r"\w+", text)}
                    vecs.append([1.0 if words & same else 0.0 for same in FakeOllama.SAME] + [0.05] * 300)
                out = json.dumps({"embeddings": vecs}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(out)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        os.environ["BRAIN_OLLAMA"] = f"http://127.0.0.1:{self.server.server_port}"
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


class Meaning(unittest.TestCase):
    def test_finds_by_meaning_but_never_opens(self):
        from brainlib import meaning
        with FakeOllama():
            self.assertGreater(index.learn_meaning(), 3)
            self.assertEqual(index.learn_meaning(), 0)             # nothing new, nothing to do
            m, e = meaning.Memory(), engine()
            r = e.search("preserve")
            self.assertIn(r.verdict, ("none", "weak"))
            r = e.blend(r, m.near("preserve"))
            self.assertEqual((r.hits[0].s["id"], r.verdict, r.hits[0].felt), (uid(3), "close", True))
            clear = e.search("barn marmalade")
            self.assertIs(e.blend(clear, m.near("stove")), clear)
            old = e.before("warm the stove", m.near("warm the stove"), "barn_kitchen")
            self.assertEqual({s["project"] for s in old}, {"pottery_co"})
            self.assertEqual(e.before("warm the stove", m.near("warm the stove"), "pottery_co"), [])

    def test_a_misbehaving_local_server_is_survived(self):
        import socket
        import threading
        from brainlib import meaning
        answers = [b"HTTP/1.0 200 OK\r\n\r\n" + x for x in (b'{"embeddings": []}', b"garbage", b'{"embeddings": [[1e999, 2]]}',
                                                          b'{"embeddings": [[]]}', b'{"embeddings"', b"[" * 9000)] + [
            b"nonsense\r\n\r\n", b"", b"HTTP/1.0 500 Oops\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 999\r\n\r\n{}"]
        srv = socket.create_server(("127.0.0.1", 0))

        def serve():
            for a in answers:
                c, _ = srv.accept()
                c.recv(65536)
                c.sendall(a)
                c.close()
            c, _ = srv.accept()                                  # and one that drips for ever
            c.recv(65536)
            try:
                c.sendall(b"HTTP/1.0 200 OK\r\n\r\n")
                while True:
                    c.sendall(b" ")
                    time.sleep(0.05)
            except OSError:
                pass
        threading.Thread(target=serve, daemon=True).start()
        os.environ["BRAIN_OLLAMA"] = f"http://127.0.0.1:{srv.getsockname()[1]}"
        try:
            for a in answers:
                try:
                    meaning.embed(["x"], timeout=3)
                except OSError:
                    pass
            t0 = time.time()
            self.assertRaises(OSError, meaning.embed, ["x"], 1)
            self.assertLess(time.time() - t0, 3)
        finally:
            os.environ.pop("BRAIN_OLLAMA")
            srv.close()

    def test_never_follows_a_redirect(self):
        import http.server
        import threading
        from brainlib import meaning
        asked = []

        class Away(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/elsewhere")
                self.end_headers()
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Away)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        os.environ["BRAIN_OLLAMA"] = f"http://127.0.0.1:{srv.server_port}"
        try:
            self.assertRaises(OSError, meaning.embed, ["x"], 3)
        finally:
            os.environ.pop("BRAIN_OLLAMA")
            srv.shutdown()
            srv.server_close()
        self.assertEqual(asked, [])

    def test_never_through_a_proxy(self):
        from brainlib import meaning
        saved = {k: os.environ.get(k) for k in ("http_proxy", "no_proxy")}
        os.environ.update(http_proxy="http://127.0.0.1:9", no_proxy="")
        try:
            with FakeOllama():
                self.assertEqual(len(meaning.embed(["x"])), 1)
        finally:
            for k, v in saved.items():
                os.environ.pop(k) if v is None else os.environ.update({k: v})

    def test_only_this_computer(self):
        from brainlib import meaning
        for host in ("http://example.com:11434", "http://127.0.0.1.evil.com", "http://127.0.0.1:1@evil.com", "http://10.0.0.5:11434",
                     "https://127.0.0.1", "ftp://localhost", "http://[bad"):
            os.environ["BRAIN_OLLAMA"] = host
            self.assertRaises(OSError, meaning.address)
        for host in ("http://127.0.0.1:11434", "http://localhost:1", "http://[::1]:11434"):
            os.environ["BRAIN_OLLAMA"] = host
            self.assertEqual(meaning.address(), host)
        old = os.environ.get("BRAIN_OLLAMA")
        for host in ("http://example.com:11434", "http://127.0.0.1.evil.com", "http://10.0.0.5:11434"):
            os.environ["BRAIN_OLLAMA"] = host
            self.assertRaises(OSError, meaning.embed, ["x"])
        os.environ["BRAIN_OLLAMA"] = "http://127.0.0.1:9"
        self.assertIn("not running", meaning.ready())
        os.environ.pop("BRAIN_OLLAMA")
        if old:
            os.environ["BRAIN_OLLAMA"] = old

    def test_window_with_and_without_the_model(self):
        with FakeOllama():
            index.learn_meaning()
            common.save_setting("meaning", True)
            p = Pty("--window")
            p.until("B R A I N")
            p.send("preserve")
            p.until("Marmalade at barn")
            p.send("\r")
            p.until("Which one?")
            self.assertFalse(p.out.exists())
            p.close()
        os.environ["BRAIN_OLLAMA"] = "http://127.0.0.1:9"
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("Search by meaning is off")
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])      # everything else still works
        p.exit_code()
        common.save_setting("meaning", False)
        os.environ.pop("BRAIN_OLLAMA")


class Reuse(unittest.TestCase):
    def test_brief_and_handoff(self):
        path = launch.brief(by(1))
        text = path.read_text()
        for part in ("dull glazes at night", "**Answer:** done", by(1)["ref"]):
            self.assertIn(part, text)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        p = launch.act(by(1), "to:codex", "carry on")
        self.assertEqual((p.argv[0], p.cwd), (str(ENV["BRAIN_CODEX_BIN"]), str(WORK / "pottery_co")))
        self.assertIn(str(path)[:-3] + ".", p.argv[1])
        self.assertTrue(p.argv[1].endswith("Then: carry on"))

    def test_brief_keeps_each_answer(self):
        f = claude(13, "Two problems", "tools", ["why is it slow?"], 2, reply="Cause: no index on orders.")
        with open(f, "a") as h:
            for kind, text in (("user", "and the crash?"), ("assistant", "Looking..."), ("assistant", "Fixed: the pool was closed twice.")):
                content = text if kind == "user" else [{"type": "text", "text": text}]
                h.write(json.dumps({"type": kind, "timestamp": iso(1), "message": {"content": content}}, separators=(",", ":")) + "\n")
        index.refresh()
        text = launch.brief(by(13)).read_text()
        self.assertIn("Cause: no index on orders.", text)
        self.assertIn("**Asked:** and the crash?", text)
        self.assertIn("Fixed: the pool was closed twice.", text)
        self.assertNotIn("Looking...", text)
        f.unlink()
        index.refresh()

    def test_long_brief_is_cut(self):
        f = claude(12, "Very long", "tools", [f"message {i} " + "x" * 600 for i in range(200)], 1)
        index.refresh()
        text = launch.brief(by(12)).read_text()
        self.assertLess(len(text), 42_000)
        self.assertIn("message 0 ", text)
        self.assertIn("message 199 ", text)
        self.assertIn("left out", text)
        f.unlink()
        index.refresh()

    def test_new_chat_learns_from_old_work(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("new codex in barn dull glazes at night")
        p.until("worked on this before")
        p.send("\x1b[B")
        p.until("learning first from pottery_co")
        p.send("\r")
        got = p.result()
        self.assertEqual(got[0], f"cwd={WORK}/barn_kitchen")
        self.assertIn("reuse what fits", " ".join(got))
        p.exit_code()

    def test_hand_over_key(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x14\x14")
        p.until("hands this over to")
        p.send("\r")
        self.assertIn("This continues an earlier session", " ".join(p.result()))
        p.exit_code()


class DemoMode(unittest.TestCase):
    def test_demo_is_made_up_and_opens_nothing(self):
        from brainlib import demo
        ss = demo.sessions()
        self.assertGreater(len(ss), 60)
        self.assertTrue(all(s["created"] < s["updated"] <= time.time() for s in ss))
        p = Pty("demo")
        p.until("infra is waiting for you")
        p.send("web shop password reset")
        p.until("Password reset emails")
        p.send("\x1b[B\r")
        p.until("Demo: Brain would now open")
        self.assertEqual(p.exit_code(), 0)
        self.assertFalse(p.out.exists())

    def test_demo_answers_every_question(self):
        for keys, want in (("login\r1", "Demo: Brain would now"), ("login\r0", "start a new Claude chat"),
                           ("password reset emails, billing\r1", "say “billing”"), ("password reset emails, billing\r3", "start a new"),
                           ("new claude in booking-site login session expires\r", "start a new Claude chat")):
            p = Pty("demo")
            p.until("infra is waiting for you")
            for part in re.split(r"(?<=\r)", keys):
                p.send(part)
                p.pump(0.5)
            p.until(want)
            self.assertEqual(p.exit_code(), 0, keys)
            self.assertFalse(p.out.exists())

    def test_time_lapse(self):
        p = Pty("--window")
        p.until("explore your brain")
        p.send("\x1bOR")
        p.until("most work in")
        p.send("x")
        p.until("explore your brain")
        p.close()

    def test_private_time_lapse_never_shows_a_name(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        w = d / "7.json"
        w.write_text(json.dumps({"pid": pid, "sessionId": uid(3), "procStart": start, "status": "waiting",
                                 "waitingFor": "input", "statusUpdatedAt": time.time() * 1000}))
        common.save_setting("animation", False)
        try:
            p = Pty("timelapse", "--private")
            p.until("sessions")
            everything = p.seen
            for size in ((20, 100), (42, 112), (5, 20), (30, 60), (42, 112)):
                p.resize(size)
                p.pump(0.4)
            everything += p.seen
            p.send("x")                                      # any key ends it, and ends Brain
            self.assertEqual(p.exit_code(), 0)
            shown = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", everything + p.seen)
            for s in index.load()[0]:
                for name in (s["project"], s["title"]):
                    if len(name) > 4:
                        self.assertNotIn(name, shown)
            self.assertIn("bigger", shown)
        finally:
            w.unlink()
            common.SETTINGS.unlink()

    def test_time_lapse_grows(self):
        from brainlib import demo
        app = demo.Demo.__new__(demo.Demo)
        app.engine = search.Engine(demo.sessions())
        sizes = []
        for t in (0, 5, 10, 15):
            app.lapse = float(t)
            _, then, n = app.lapse_now()
            sizes.append((len(then), n, sum(m for m, _ in then.values())))
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(sizes[-1][0], len(demo.WORLD))


class Drawing(unittest.TestCase):
    def test_brain_at_every_size(self):
        for cols, rows in ((30, 7), (47, 9), (78, 24)):
            b = anim.Brain(cols, rows)
            b.poke()
            b.know([(f"p{n}", n * 9, n) for n in range(60)])     # more projects than neurons
            b.live = {"p3"}
            b.focus(["p1", "p2", "p5"], ["p7", "p8"])
            for _ in range(80):
                b.step(1 / 24)
                got = b.render()
                self.assertEqual(len(got), rows)
                self.assertTrue(all(ui.width(re.sub(r"\x1b\[[\d;]*m", "", r)) == cols for r in got))
            self.assertIn("p59", b.home)                         # the busiest are never left out
            self.assertEqual(len(set(b.home.values())), len(b.home))   # one neuron each
            for p in b.home:                                     # every project can be reached
                b.focus([p])
                self.assertEqual(b.path[-1], b.home[p])
            b.focus(["not a project"])
            self.assertEqual((b.path, b.left()), ([], 0.0))

    def test_signal_follows_the_search(self):
        b = anim.Brain(78, 24)
        b.know([(p, 10, 1) for p in ("old", "mid", "new")])
        before = dict(b.home)
        b.focus(["old", "mid", "new"])
        self.assertEqual(list(b.stops.values()), ["old", "mid", "new"])
        self.assertEqual([b.path[i] for i in b.stops], [b.home[p] for p in ("old", "mid", "new")])
        b.step(0.1)
        t = b.path_t
        b.focus(["old", "mid", "new"])
        self.assertEqual(b.path_t, t)                 # same answer: no restart
        for _ in range(40):
            b.step(0.1)
        shown = re.sub(r"\x1b\[[\d;]*m", "", "\n".join(b.render()))
        self.assertTrue(all(p in shown for p in ("old", "mid", "new")), shown)
        b.know([(p, 10, 1) for p in ("old", "mid", "new", "newer")])
        self.assertEqual(before, {k: b.home[k] for k in before})   # projects keep their neuron

    def test_links_can_change_while_the_signal_travels(self):
        names = [f"p{n}" for n in range(14)]
        import random
        for seed in range(40):
            rng = random.Random(seed)
            links = [(a, b, 0.5, []) for a in names for b in names if a < b and rng.random() < 0.25]
            b = anim.Brain(78, 24)
            b.know([(p, 20, 1) for p in names], links)
            b.focus(rng.sample(names, 3))
            b.step(0.5)
            b.render()
            b.know([(p, 20, 1) for p in names + ["new"]], rng.sample(links, len(links) // 2))
            b.step(0.1)
            b.render()                                                # once a crash

    def test_exploring_and_real_links(self):
        b = anim.Brain(78, 24)
        names = [f"p{n}" for n in range(12)]
        b.know([(p, 20, 1) for p in names], [("p1", "p2", 0.9, []), ("p2", "p3", 0.4, []), ("p1", "gone", 1, [])])
        self.assertEqual(len(b.nerves), 2)
        b.move("right")
        seen, todo = {b.pick}, [b.pick]
        while todo:                                    # the arrows can reach every project
            at = todo.pop()
            for turn in ("right", "up", "left", "down"):
                b.pick = at
                b.move(turn)
                b.render()
                if b.pick not in seen:
                    seen.add(b.pick)
                    todo.append(b.pick)
        self.assertEqual(seen, set(names))
        b.need = {"p4"}
        self.assertIn("p4", re.sub(r"\x1b\[[\d;]*m", "", "\n".join(b.render())))
        ends = {frozenset(x) for x in b.nerves}
        for _ in range(200):
            b.step(0.05)
            self.assertTrue(all(frozenset(p[:2]) in ends for p in b.pulses))   # sparks only on real links

    def test_wrap(self):
        self.assertEqual(ui.wrap("aa bb cc", 5, 2), ["aa bb", "cc   "])
        self.assertTrue(all(ui.width(x) <= 6 for x in ui.wrap("x" * 40 + " 日本語日本語 end", 6, 4)))
        self.assertEqual(ui.wrap("", 5, 2), [])

    def test_fit(self):
        for s in ("abc", "日本語テキスト", "e\u0301clair", "x" * 50):
            for n in (1, 2, 5, 20):
                self.assertEqual(ui.width(ui.fit(s, n)), n)

    def test_keys(self):
        k = ui.Keys()
        self.assertEqual(k.feed("aé".encode()[:2]) + k.feed("aé".encode()[2:]), [("text", "a"), ("text", "é")])
        self.assertEqual(k.feed(b"\x1b[A\x1b[200~x\ry\x1b[201~\r"), [("key", "up"), ("text", "x\ny"), ("key", "enter")])
        self.assertEqual(k.feed(b"\x1b") + k.idle(), [("key", "esc")])
        self.assertEqual(k.feed(b"\x1b[99;99z"), [])


class Pty:
    """Run Brain in a real pseudo-terminal."""

    def __init__(self, *args, size=(42, 112), rc=0):
        self.out = TMP / f"out-{time.monotonic_ns()}"
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update(BRAIN_TEST_OUT=str(self.out), BRAIN_TEST_RC=str(rc), TERM="xterm-256color")
            os.chdir(WORK)
            os.execv(ROOT / "bin/brain", ["brain", *args])
        self.resize(size)
        self.seen = ""
        self.letters = codecs.getincrementaldecoder("utf-8")("replace")     # a letter may come in two pieces

    def resize(self, size):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))

    def pump(self, secs=0.05):
        end = time.time() + secs
        while time.time() < end:
            if select.select([self.fd], [], [], 0.02)[0]:
                try:
                    self.seen += self.letters.decode(os.read(self.fd, 65536))
                except OSError:
                    return

    def until(self, text, secs=8):
        end = time.time() + secs
        while time.time() < end:
            self.pump()
            if text in re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", self.seen):
                return
        raise AssertionError(f"never saw {text!r}; got ...{self.seen[-600:]!r}")

    def send(self, s):
        self.seen = ""
        os.write(self.fd, s.encode())

    def type_long(self, text, secs=60):
        """Like a real terminal: it keeps showing what comes while it hands over as much as fits."""
        data, end = text.encode(), time.time() + secs
        os.set_blocking(self.fd, False)
        try:
            while data:
                if time.time() > end:
                    raise AssertionError(f"Brain stopped reading with {len(data)} bytes to go")
                try:
                    data = data[os.write(self.fd, data[:500]):]
                except BlockingIOError:
                    pass
                self.pump(0.001)
        finally:
            os.set_blocking(self.fd, True)

    def result(self, secs=8):
        end = time.time() + secs
        while time.time() < end:
            self.pump()
            if self.out.exists() and self.out.read_text().count("\n") > 1:
                self.pump(0.1)
                return self.out.read_text().splitlines()
        raise AssertionError("nothing was launched; " + repr(self.seen[-600:]))

    def close(self):
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(self.pid, 0)
        os.close(self.fd)

    def exit_code(self, secs=8):
        end = time.time() + secs
        while time.time() < end:
            self.pump()
            pid, st = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(st)
        raise AssertionError("still running; " + repr(self.seen[-300:]))


class Window(unittest.TestCase):
    def test_clear_match_opens_with_message(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade, check the gate")
        p.until("will say: “check the gate”")
        p.send("\r")
        self.assertEqual(p.result(), [f"cwd={WORK}/barn_kitchen", "--resume", uid(3), "check the gate", "TTY"])
        self.assertEqual(p.exit_code(), 0)

    def test_close_match_asks_and_number_picks(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("pottery kiln\r")
        p.until("Which one?")
        self.assertFalse(p.out.exists())
        p.send("2")
        self.assertEqual(p.result()[1:3], ["--resume", uid(2)])
        p.exit_code()
        with sqlite3.connect(common.STATE_DB) as c:
            c.execute("delete from picks")

    def test_weak_match_never_opens(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("quantum chess tournament\r\r\r")
        p.until("new chat")
        p.pump(1)
        self.assertFalse(p.out.exists())
        p.send("\x03")
        self.assertEqual(p.exit_code(), 0)

    def test_moved_folder_warns_first(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("robot arm pick\r")
        p.until("gone or was moved")
        self.assertFalse(p.out.exists())
        p.send("\x1b")
        p.until("robot arm pick")
        p.close()

    def test_tab_nickname_and_animation_keys(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\t")
        p.until("will say: “barn marmalade”")
        p.send("\x0e")
        p.until("NICKNAME")
        p.send("dockyard\r")
        p.until("now always means")
        self.assertEqual(index.load_state()[0]["dockyard"], "claude:" + uid(3))
        p.send("\x1bOQ")
        p.pump(0.5)
        self.assertFalse(common.settings()["animation"])
        p.send("\x1bOQ")
        p.pump(0.5)
        self.assertTrue(common.settings()["animation"])
        p.close()
        index.drop_nick("dockyard")

    def test_explore_then_card_then_open(self):
        p = Pty("--window")
        p.until("explore your brain")
        p.send("\x1b[C")
        p.until("E X P L O R E")
        for _ in range(3):
            p.send("\x1b[D")
            p.pump(0.1)
        p.send("\r")
        p.until("it ended")
        p.until("you asked")
        self.assertFalse(p.out.exists())
        p.send("\x1b")
        p.until("recent")
        p.send("barn marmalade")
        p.until("opens without")
        p.send("\x1b[B")
        p.until("always stay under 300 jars")
        p.send("\r")
        self.assertEqual(p.result()[1:3], ["--resume", uid(3)])
        p.exit_code()

    def test_waiting_session_is_announced(self):
        d = ENV["BRAIN_CLAUDE_DIR"] / "sessions"
        d.mkdir(exist_ok=True)
        pid, start = open_claude()
        f = d / "9.json"
        f.write_text(json.dumps({"pid": pid, "sessionId": uid(3), "procStart": start, "status": "waiting",
                                 "waitingFor": "input needed", "statusUpdatedAt": (time.time() - 300) * 1000}))
        p = Pty("--window")
        p.until("barn_kitchen is waiting for you (input needed)")
        p.send("\x1b[B")
        p.until("waiting for you for 5 min")
        p.close()
        old = json.loads(f.read_text())
        old["statusUpdatedAt"] -= 3 * 86400 * 1000
        f.write_text(json.dumps(old))
        p = Pty("--window")                            # an old question no longer shouts
        p.until("recent")
        self.assertNotIn("is waiting for you", p.seen)
        p.close()
        f.unlink()

    def test_failed_start_stays_visible(self):
        p = Pty("--window", rc=1)
        p.until("B R A I N")
        p.send("barn marmalade\r")
        p.until("stopped right away (exit code 1)")
        p.send("\r")
        self.assertEqual(p.exit_code(), 0)

    def test_new_chat(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("new agy in pottery fix the mic")
        p.until("new agy chat in")
        p.send("\r")
        self.assertEqual(p.result(), [f"cwd={WORK}/pottery_co", "-i", "fix the mic", "TTY"])
        p.exit_code()

    def test_resizing_and_tiny_windows(self):
        p = Pty("--window", size=(42, 112))
        p.until("B R A I N")
        for size in ((5, 20), (1, 1), (2, 200), (60, 30), (12, 80), (38, 112)):
            p.resize(size)
            p.send("x")
            p.pump(0.3)
            self.assertEqual(os.waitpid(p.pid, os.WNOHANG)[0], 0, size)
        self.assertNotIn("Traceback", p.seen)
        p.close()

    def test_paste_does_not_submit(self):
        p = Pty("--window")
        p.until("B R A I N")
        p.send("\x1b[200~barn marmalade\ncheck gate\x1b[201~")
        p.until("will say: “check gate”")
        p.pump(0.8)
        self.assertFalse(p.out.exists())
        p.close()


class Terminal(unittest.TestCase):
    def test_direct(self):
        p = Pty("barn", "marmalade,", "check", "gate")
        self.assertEqual(p.result()[1:], ["--resume", uid(3), "check gate", "TTY"])
        self.assertEqual(p.exit_code(), 0)

    def test_close_asks(self):
        p = Pty("pottery", "kiln")
        p.until("1-2 to open")
        p.send("\r")
        self.assertEqual(p.exit_code(), 1)
        self.assertFalse(p.out.exists())

    def test_pipe_never_opens(self):
        out = TMP / "never"
        r = subprocess.run([ROOT / "bin/brain", "barn marmalade"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env={**os.environ, "BRAIN_TEST_OUT": str(out)})
        self.assertIn("Marmalade", r.stdout)
        self.assertFalse(out.exists())


class Setup(unittest.TestCase):
    def test_every_terminal_gets_a_command(self):
        import shlex
        for name, args in setup.TERMINALS:
            bin_dir = TMP / f"t-{name}"
            bin_dir.mkdir()
            (bin_dir / name).write_text("#!/bin/sh\n")
            (bin_dir / name).chmod(0o755)
            old, os.environ["PATH"] = os.environ["PATH"], str(bin_dir)
            try:
                self.assertEqual(shlex.split(setup.window_command()),
                                 [str(bin_dir / name), *args, str(setup.LINK), "--window"])
                self.assertFalse(setup.has_gnome())
            finally:
                os.environ["PATH"] = old

    def test_fewer_colours_on_apples_terminal(self):
        text = "\x1b[38;2;255;0;51mx\x1b[0m"
        saved = {k: os.environ.get(k) for k in ("TERM_PROGRAM", "COLORTERM", "NO_COLOR")}
        for k in saved:
            os.environ.pop(k, None)
        try:
            self.assertEqual(ui.shade(text), text)
            os.environ["TERM_PROGRAM"] = "Apple_Terminal"
            self.assertEqual(ui.shade(text), "\x1b[38;5;197mx\x1b[0m")
            os.environ["COLORTERM"] = "truecolor"
            self.assertEqual(ui.shade(text), text)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.update({k: v})

    def test_app_entry_quoting(self):
        """Read the Exec line back the way desktops do: unescape the value, then the quoted arguments."""
        real = setup.window_command
        try:
            for path in ("/home/ann smith/b", "/x/$HOME`id`/b", '/x/a"b/b', "/x/a\\b/b", "/x/100%/b", "/plain/b"):
                import shlex
                setup.window_command = lambda path=path: shlex.join(["/usr/bin/kitty", path, "--window"])
                value = re.sub(r"\\(.)", r"\1", setup.desktop_exec())
                args = [re.sub(r"\\(.)", r"\1", a or b).replace("%%", "%") for a, b in
                        re.findall(r'"((?:[^"\\]|\\.)*)"|([^\s"]+)', value)]
                self.assertEqual(args, ["/usr/bin/kitty", path, "--window"])
        finally:
            setup.window_command = real

    def test_accelerators(self):
        self.assertEqual(setup.accel("<Primary><Alt>B"), setup.accel("<Alt><Control>b"))
        self.assertNotEqual(setup.accel("<Alt>b"), setup.accel(setup.SHORTCUT))


if __name__ == "__main__":
    unittest.main()
