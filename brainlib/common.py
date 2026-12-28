"""Paths, settings and text helpers. Everything Brain writes lives in DATA or CONFIG."""
import json
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path

from . import system


def _p(env, default):
    return Path(os.environ.get(env) or default)


HOME = Path.home()
DATA = _p("BRAIN_DATA", HOME / ".local/share/brain")
CONFIG = _p("BRAIN_CONFIG", HOME / ".config/brain")
_custom = os.environ.get("BRAIN_CLAUDE_DIR") or os.environ.get("CLAUDE_CONFIG_DIR")
CLAUDE_DIR = Path(_custom) if _custom else HOME / ".claude"
# Where Claude Code keeps who is signed in: beside ~/.claude, or inside a custom folder.
CLAUDE_JSON = CLAUDE_DIR / ".claude.json" if _custom else HOME / ".claude.json"
GEMINI_DIR = _p("BRAIN_GEMINI_DIR", HOME / ".gemini")
CODEX_DIR = Path(os.environ.get("BRAIN_CODEX_DIR") or os.environ.get("CODEX_HOME") or HOME / ".codex")
TOOLS = ("claude", "agy", "codex")
INDEX_DB = DATA / "index.db"      # rebuildable
STATE_DB = DATA / "state.db"      # nicknames and learned picks
SETTINGS = CONFIG / "config.json"

DEFAULTS = {
    "animation": True,
    "default_tool": "claude",
    # Open Claude and agy without permission prompts. Off unless the person turns it on
    # (F4 in the window, or `brain permissions skip`).
    "skip_permissions": False,
    # A chat of another Claude account: go on in a copy without asking. Off unless the person chooses
    # "always" when asked, or `brain accounts copy`: the copy sends the earlier messages with the new account.
    "copy_on_switch": False,
    # Extra arguments for each tool.
    "claude_args": [],
    "agy_args": [],
    "codex_args": [],
    "meaning": False,                 # search by meaning, needs Ollama: `brain meaning on`
    # Optional folder of Markdown session notes, for sessions whose transcript is gone.
    "notes_dir": "",
}


def ensure_dirs():
    for d in (DATA, CONFIG):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)


# What a session id may look like. Ids become command-line arguments and file names, and they come from
# file names and databases that anybody could have made, so nothing else is ever accepted.
_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,127}")


def good_id(sid):
    return isinstance(sid, str) and bool(_ID.fullmatch(sid))


def at_keyboard():
    """Is a person there to answer questions?"""
    return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())


NOTICES = []                       # things the person should hear about once


def file_id(path):
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


def set_aside(path, seen):
    """Move a damaged database out of the way; it is kept as <name>.damaged.

    `seen`: file_id() of the file that was found damaged. When several Brains notice at the same
    moment, the first one moves it and the others must leave its replacement alone.
    """
    with open(DATA / "mend.lock", "w") as handle:
        system.lock(handle, wait=True)
        if seen is None or file_id(path) != seen:
            return
        kept, n = f"{path}.damaged", 1
        while os.path.exists(kept):
            n += 1
            kept = f"{path}.damaged-{n}"
        for extra in ("-journal", "-wal", "-shm"):      # first: the next one of that name belongs to the new file
            system.remove(f"{path}{extra}")
        system.replace(path, kept)
    if Path(path) == STATE_DB:
        NOTICES.append(f"Your nicknames file was damaged, so a new one was started. The old one is {kept}")


def damaged(e):
    """Is this a broken file, rather than a busy one or a full disk?"""
    return type(e) is sqlite3.DatabaseError


class Connection(sqlite3.Connection):
    file = None                    # file_id() of the very file that was opened


def _open(path):
    """Open a database and be sure which file that is: another Brain may be replacing a damaged one."""
    while True:
        before = file_id(path)
        con = sqlite3.connect(path, timeout=20, factory=Connection)
        con.file = file_id(path)
        if con.file == before:                      # a new file is there only from the second time on
            return con
        con.close()


def mended(path, connect, work):
    """Run `work(connection)`. If exactly this file turns out to be damaged, start a new one.
    If another Brain replaced the file meanwhile, the work is done again in the new one."""
    for tries_left in (2, 1, 0):
        con = connect()
        try:
            got = work(con)
            if con.file == file_id(path) or not tries_left:
                return got
        except sqlite3.DatabaseError as e:
            if not tries_left or not damaged(e) and con.file == file_id(path):
                raise
            broken = damaged(e)
        else:
            broken = False
        finally:
            con.close()
        if broken:
            set_aside(path, con.file)


def database(path, version, tables, keep=False, _again=3):
    """Open one of Brain's own databases, creating, upgrading or replacing it as needed.

    `tables`: {name: columns}. Several Brains may do this at the same moment. With `keep`, tables
    that exist are never dropped: use it for anything that cannot be rebuilt.
    """
    ensure_dirs()
    con = _open(path)
    try:
        con.row_factory = sqlite3.Row

        def fine():
            there = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
            return con.execute("pragma user_version").fetchone()[0] == version and there.issuperset(tables)
        if not fine():
            con.isolation_level = None
            con.execute("begin immediate")          # one creates it, the others wait here
            if not fine():
                for name, columns in tables.items():
                    if not keep:
                        con.execute(f"drop table if exists {name}")
                    con.execute(f"create table if not exists {name}({columns})")
                con.execute(f"pragma user_version={version}")
            con.execute("commit")
            con.isolation_level = ""
        os.chmod(path, 0o600)
        return con
    except sqlite3.Error as e:
        con.close()
        if _again and (damaged(e) or con.file != file_id(path)):
            if damaged(e):
                set_aside(path, con.file)
            return database(path, version, tables, keep, _again - 1)
        raise


def settings():
    out = json.loads(json.dumps(DEFAULTS))
    try:
        got = json.loads(SETTINGS.read_text(encoding="utf-8"))
        out.update({k: v for k, v in got.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    except (OSError, ValueError, AttributeError, RecursionError):
        pass
    return out


def save_setting(key, value):
    ensure_dirs()
    try:
        cur = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        cur = {}
    except (ValueError, RecursionError) as e:
        raise ValueError(f"{SETTINGS} is not a valid settings file ({e})") from None
    if not isinstance(cur, dict):
        raise ValueError(f"{SETTINGS} is not a valid settings file")
    cur[key] = value
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
    system.replace(tmp, SETTINGS)


def notes_dir():
    path = os.environ.get("BRAIN_NOTES") or settings()["notes_dir"]
    return Path(path).expanduser() if path else None


def slashed(path):
    """A path written with / on every system, for taking apart and for showing."""
    return path.replace("\\", "/") if system.WINDOWS else path


def below_home(path):
    """The part of a folder below the home folder: "" for home itself, None if it is somewhere else."""
    path, home = slashed(path).rstrip("/"), slashed(str(HOME))
    same = (lambda x: x.lower()) if system.WINDOWS else (lambda x: x)           # c:\\Users and C:\\Users are one folder
    if same(path) == same(home):
        return ""
    return path[len(home):] if same(path).startswith(same(home) + "/") else None


def tool_bin(tool):
    """Absolute path of claude / agy / codex / antigravity, or None. Aliases are never used."""
    env = os.environ.get(f"BRAIN_{tool.upper()}_BIN")
    if env:
        return os.path.abspath(env) if os.access(env, os.X_OK) else None
    local = HOME / ".local/bin" / (tool + ".exe" * system.WINDOWS)
    found = str(local) if os.access(local, os.X_OK) else system.find(tool)
    return os.path.abspath(found) if found else None      # before any change of folder


_PASS = r"(?:password|passwd|pwd|passphrase)"
_KEYWORD = (r"(?:password|passwd|pwd|passphrase|(?:secret|api|access|private|auth|account|shared|encryption)[ _-]?key"
            r"|secret|token|credentials?)")
_Q = r"\\{0,2}[\"']"                  # a quote, also when it is escaped inside a shell command
_QUOTED = r"(?:\\{1,2}\"[^\"\\\n]{1,4000}\\{1,2}\"|\\{0,2}\"(?:[^\"\\\n]|\\.){1,4000}\"|\\{0,2}'(?:[^'\\\n]|\\.){1,4000}')"
_START = r"(?<![\w-])"
_CODE = r"(?!\d{1,7}\b|[\w.]{1,80}\()"   # max_tokens=4096 and token = next(tokens) are not secrets
SECRETS = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]{0,40}-----|\Z)", re.S), "[secret]"),
    # scheme://user:password@host
    (re.compile(r"(\b[a-zA-Z][\w+.-]{1,20}://[^\s:/@\"']{0,100}:)[^\s/\"']{1,300}@"), r"\1[secret]@"),
    (re.compile(r"((?:hooks\.slack\.com/(?:services|workflows)|discord(?:app)?\.com/api/webhooks)/)[^\s\"']+"), r"\1[secret]"),
    (re.compile(r"(?i)\b(authorization" + _Q + r"?\s{0,3}[=:]\s{0,3}" + r"(?:" + _Q + r")?(?:basic|bearer|token|digest)\s+)[^\s\"',;]+"), r"\1[secret]"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{16,}"), r"\1[secret]"),
    (re.compile(r"(?i)\b((?:set-)?cookie(?:" + _Q + r")?\s{0,3}[:=]\s{0,3}(?:" + _Q + r")?)(?=[^\s=;]{1,80}=)[^\n\"']+"), r"\1[secret]"),
    (re.compile(r"((?:^|\s)(?:-u|--user)[\s=]\s{0,2}(?:" + _Q + r")?[^\s:\"']{1,100}:)[^\s\"']{2,}"), r"\1[secret]"),
    # STRIPE_KEY=..., AZURE_OPENAI_KEY: "..."; not PRIMARY_KEY=id
    (re.compile(r"(\b[A-Z][A-Z0-9_]{0,60}_KEY(?:" + _Q + r")?\s{0,3}[=:]\s{0,3}(?:" + _Q + r")?)(?=[^\s\"',]{0,200}\d)[^\s\"',]{12,}"), r"\1[secret]"),
    # DB_PASS=..., pass=...; "pass: ..." only when it looks like one, since tests pass too
    (re.compile(r"(?i)((?:\b|_)pass(?:" + _Q + r")?\s{0,3}(?:=>|:=|=)\s{0,3})(?:" + _QUOTED + r"|[^\s\"',]{3,})"), r"\1[secret]"),
    (re.compile(r"(?i)((?:\b|_)pass\s{0,3}:\s{0,3})(?=[^\s\"',;)]{0,200}\d)[^\s\"',;)]{6,}"), r"\1[secret]"),
    (re.compile(r"(\b(?:mysql\w{0,10}|mariadb\w{0,10}|sshpass|docker login|redis-cli)\b[^\n]{0,120}?\s-[pa]\s?)(?:" + _QUOTED + r"|[^\s\"'-][^\s\"']{2,})"), r"\1[secret]"),
    # Telegram bots
    (re.compile(r"(?<![\w:])(bot)?\d{8,10}:[A-Za-z0-9_-]{34,36}(?![\w-])"), r"\1[secret]"),
    (re.compile(r"(?i)([?&](?:key|sig|signature|code|auth|sas|x-amz-signature|x-amz-credential)=)[^\s&\"'#]{6,}"), r"\1[secret]"),
    # keys that can be recognised by how they start
    (re.compile(_START + r"(?:sk-(?:ant-|proj-|or-)?[A-Za-z0-9_\-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}"
                r"|github_pat_\w{20,}|glpat-[\w\-]{15,}|(?:sk|rk|pk)_(?:live|test)_\w{10,}|whsec_\w{16,}|gsk_\w{20,}|xai-[\w\-]{20,}|GOCSPX-[\w\-]{20,}"
                r"|xox[abeprs]-[\w\-]{10,}|xapp-[\w\-]{10,}|AIza[\w\-]{30,}|ya29\.[\w\-]{20,}|hf_[A-Za-z0-9]{20,}"
                r"|npm_[A-Za-z0-9]{30,}|pypi-[\w\-]{30,}|dop_v1_\w{30,}|SG\.[\w\-]{16,}\.[\w\-]{16,}"
                r"|eyJ[\w-]{10,4000}\.[\w-]{10,8000}\.[\w-]{10,})"), "[secret]"),
    # NAME=value and "name": "value", whatever the name is prefixed with (DB_PASSWORD, client_secret...)
    (re.compile(r"(?i)(" + _KEYWORD + r"[\w\-]{0,30}(?:" + _Q + r")?\s{0,3}(?:=>|:=|=|:)\s{0,3})" + _QUOTED), r"\1[secret]"),
    (re.compile(r"(?i)(" + _PASS + r"[\w\-]{0,30}(?:" + _Q + r")?\s{0,3}(?:=>|:=|=)\s{0,3})[^\s\"',]{3,}"), r"\1[secret]"),
    (re.compile(r"(?i)(" + _KEYWORD + r"[\w\-]{0,30}(?:" + _Q + r")?\s{0,3}(?:=>|:=|=)\s{0,3})" + _CODE + r"(?!\[secret)[^\s\"',]{3,}"), r"\1[secret]"),
    (re.compile(r"(?i)(" + _PASS + r"(?:" + _Q + r")?\s{0,3}:\s{0,3})(?!\[secret)[^\s\"',]{4,}"), r"\1[secret]"),
    # "token: abc123..." but not "token: the refresh one"
    (re.compile(r"(?i)(" + _KEYWORD + r"[\w\-]{0,30}\s{0,3}:\s{0,3})" + _CODE + r"(?=[^\s\"',;)]{0,400}\d)[^\s\"',;)]{8,}"), r"\1[secret]"),
    (re.compile(r"(?i)(--?" + _KEYWORD + r"[\s=]\s{0,2})(?!\[secret)(?:" + _QUOTED + r"|[^\s\"']{3,})"), r"\1[secret]"),
]
STEMS = {}
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_HALF = re.compile(r"[\ud800-\udfff]")


# One quick look that rules out most text before the careful patterns above are tried.
_MAYBE = re.compile(r"(?i)pass|pwd|secret|key|token|credential|bearer|authorization|://|[sr]k[-_]|pk_|AKIA|ASIA|gh[pousr]_"
                    r"|github_pat|gsk_|xai-|GOCSPX|mysql|mariadb|docker login|redis-cli|discord|[?&](?:sig|code|auth|sas|x-amz)|\d{8}:|cookie|-u\s|--user|slack|glpat|whsec|xox|xapp|AIza|ya29|hf_|npm_|pypi-|dop_v1|SG\.|eyJ")


def redact(text):
    """Blank out the usual ways secrets are written. Best effort: it cannot know every format."""
    if not _MAYBE.search(text):
        return text
    for pat, repl in SECRETS:
        text = pat.sub(repl, text)
    # the end of a key whose beginning was cut off
    end = text.find("PRIVATE KEY")
    if end >= 0:
        dash = text.rfind("-----END", 0, end)
        start = dash
        while start > 0 and (text[start - 1].isalnum() or text[start - 1] in "+/= \n\r"):
            start -= 1
        if dash > start:
            text = text[:start] + "[secret]" + text[text.find("-----", end) + 5:]
    return text


def whole(text):
    """Text that can always be stored and printed: a str, without halves of cut-off emoji."""
    return _HALF.sub("\ufffd", text) if isinstance(text, str) else ""


def clean(text):
    """Drop control characters, so stored text can never drive the terminal."""
    return CONTROL.sub(" ", whole(text))


def plain(text):
    """One safe line for showing on screen."""
    return clean(text).replace("\n", " ").replace("\t", " ")


def one_line(text, limit=200):
    text = re.sub(r"\s+", " ", clean(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


STOP = set("""
a an the of to in on at for from with by and or but if is are was were be been am do did does done
i me my we us our you u ur your it its this that these those there here what whats which who when
where why how can could would should will wanna want need let lets get got gonna please pls plz hey hi
hello ok okay cool now again back just some any all about abt into as so then than also too not no yes
open resume continue goto go show find switch load start session sessions chat conversation thread
work working worked doing thing things stuff one last latest previous recent earlier today yesterday
week ago day days month check fix run make tell see look using use used
""".split())

def _marks():
    """The signs that belong to the letter before them (Hindi vowels, accents...), as a character class."""
    out = []
    for lo, hi in ((0x300, 0x1D00), (0x1DC0, 0x1E00), (0x20D0, 0x2100), (0x302A, 0x309B), (0xA66F, 0xABF0)):
        for n in range(lo, hi):
            if unicodedata.category(chr(n))[0] == "M":
                if out and out[-1][1] == n - 1:
                    out[-1][1] = n
                else:
                    out.append([n, n])
    return "".join(f"{chr(a)}-{chr(b)}" for a, b in out)


_WORD = re.compile(rf"(?:[^\W_][{_marks()}\u200c\u200d]*)+")
# Written without spaces: found by every two letters that follow each other.
_RUN = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z][a-z])")


def stem(w):
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for end in ("ing", "ion", "ed", "e"):     # annotate, annotated, annotating, annotation
        if w.endswith(end) and len(w) - len(end) >= 5:
            w = w[:-len(end)]
            if end in ("ing", "ed") and w[-1] == w[-2] and w[-1] not in "sz":
                w = w[:-1]                    # labelling -> label
            break
    return w


def nick_words(text):
    """A nickname as it is stored and looked for: every word counts, even a single letter."""
    return " ".join(w.lower() for w in _WORD.findall(unicodedata.normalize("NFC", whole(text))))


def here():
    """The current folder, or home if it has been deleted meanwhile."""
    try:
        return os.getcwd()
    except OSError:
        return str(HOME)


_INNER = re.compile(r"\b\w*[a-z0-9][A-Z][a-z]\w*")


def symbols(text):
    """Names that are told apart only by their signs."""
    return re.sub(r"(?i)(?<!\w)([cfj])#", r"\1sharp ", re.sub(r"(?i)(?<!\w)c\+\+", "cpp ", text)) if "#" in text or "++" in text else text


def tokens(text, keep_stop=False, seen=None):
    """Words reduced to their stems. `seen` collects how each stem was really written."""
    text = re.sub(r"(?i)\buse[\s_-]+case", "usecase", text)
    out = []
    if not text.isascii():
        text = unicodedata.normalize("NFC", text)          # é is one letter, however it was typed
        text = _RUN.sub(lambda m: " " + " ".join(m[0][i:i + 2] for i in range(max(1, len(m[0]) - 1))) + " ", text)
    # "GitHub" is found as github, and as git and hub
    text = symbols(text)
    whole_names = " ".join(_INNER.findall(text))
    for w in _WORD.findall(_CAMEL.sub(" ", text) + " " + whole_names):
        w = w.lower().replace("\u200c", "").replace("\u200d", "")
        if len(w) > 32 or (len(w) == 1 and w.isascii() and not w.isdigit()):
            continue
        if keep_stop or w not in STOP:
            if keep_stop:
                t = w
            else:
                t = STEMS.get(w)
                if t is None:
                    t = STEMS[w] = stem(w)
            if seen is not None:
                seen[t][w] += 1
            out.append(t)
    return out
