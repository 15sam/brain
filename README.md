# Brain

**Find any past AI coding chat by typing a few words, and carry on where you left off.** Brain is one terminal window over all your Claude Code, Codex and Antigravity (`agy`) sessions, drawn as a living brain.

![Brain finding a session](docs/demo.gif)

Say what you want to work on:

    password reset emails, make the link expire
    └─ finds the session ┘  └── is sent to it ─┘

Try it without touching anything of yours: `brain demo`

## What it does
- **Finds the session** from a few words, across every tool, typos included. A clear match opens. A close call asks. A weak match never opens by itself.
- **"You've worked on this before."** Type `new claude in booking-site login session expires`, and it points to the old project where you solved it. Pick it, and the new chat learns from that work first.
- **Nicknames.** Ctrl+N gives a chat a name of your own. It opens by that name, and when you carry the work on in another chat, the name goes along.
- **Where was I?** Go through sessions with ↑ ↓ to see what you last asked, how it ended and which files changed.
- **Red means it needs you.** A Claude Code session waiting for your answer pulses red.
- **Hands work over.** Ctrl+T continues a session in another tool, with a summary carried along. From then on its old name leads to the newest chat; the old one stays in the list.
- **Switched accounts?** Claude Code ties a chat to the account that started it and refuses it on another. Brain carries it on in a copy, on the account you use now, message included: just press Enter. The copy sends the chat's earlier messages with that account. The window says so before you press Enter, and `brain accounts ask` makes it ask first.
- **Watch it grow.** F3, or `brain timelapse`, replays your history. Add `--private` to hide project names.

## When Brain asks
What you type after a comma, colon, full stop, question mark or dash, or after "then", "please" or "and" plus a verb, is said to the session,
word for word. If Brain can't tell whether it is meant as a
message ("web shop login, billing"), it shows it first: **1** says it, **2** just opens the session, **3** starts a new chat.
After "Which one?", a number picks a row and **0** starts a new chat. A new chat opens in the project you name (`new claude in web-shop ...`),
else in your home folder from the Ctrl+Alt+B window, or in the current folder from a terminal. Tab changes what will be said at any time.

## Set up
You need Python 3.10 or newer, and Claude Code, Codex or Antigravity already in use. No account, no API key.

Runs on Linux, macOS and Windows.

**Linux** (Ubuntu, Debian)

    sudo apt install pipx git
    pipx ensurepath

**macOS**, with [Homebrew](https://brew.sh)

    brew install python pipx git
    pipx ensurepath

**Windows** 10 or 11, in PowerShell

    winget install Python.Python.3.14 Git.Git Microsoft.WindowsTerminal
    # open a new PowerShell window, then:
    py -m pip install --user pipx
    py -m pipx ensurepath

Use Brain in Windows Terminal: the older console of Windows 10 lacks some of the characters it draws with. If you use Claude Code inside WSL,
follow the Linux steps there instead: Brain sees the sessions of the side it is installed on.

**Then, on every system,** close the terminal, open a new one, and run:

    pipx install git+https://github.com/15sam/brain
    brain install
    brain

If pipx says that others can change your home folder, run `chmod g-w,o-w ~` and try again.

No pipx? Run Brain from its folder:

    git clone https://github.com/15sam/brain
    brain/bin/brain install          # on Windows: pipx install .\brain, then brain install

It finds your sessions by itself. On Windows and on GNOME (standard Ubuntu), Ctrl+Alt+B opens it. Elsewhere, type `brain` or bind your own key.
Run `brain doctor` if anything looks wrong.

- **Update:** `pipx reinstall brain4sess`
- **Remove:** `brain uninstall`, then `pipx uninstall brain4sess`

**Search by meaning** (optional): with [Ollama](https://ollama.com), `ollama pull embeddinggemma` (about 620 MB), then `brain meaning on`.
"The room is too bright in the evening" then finds "Dim the lights at sunset". Meaning only suggests; it never opens a session by itself.

On macOS and Windows, Brain can't tell whether a Codex or agy session is already open.

## What the brain shows
- Every neuron is one of your projects. Bigger: more messages. Brighter: used recently. In a small window, the smallest projects are left out.
- Green: a session is open there. Red: one is waiting for your answer (for up to two days).
- Teal lines join projects that talk about the same things. Cyan sparks run along them. ← → walks through them.
- Gold signal: the search. It visits the runner-up projects, weakest first, and ends at the winner.
- Amber: a close call, or old work like what you are starting.

## Your data
- Brain **only reads** your tools' session files. It never changes, moves or deletes them.
- To notice when you switch Claude accounts, it keeps a fingerprint (not the name or email) of the account each chat belongs to.
- Its index stays on your computer, in `~/.local/share/brain`. Passwords, keys and tokens in the usual formats (`password=...`, `ghp_...`) are blanked out of messages, titles and file names before they are stored. A password in an ordinary sentence, or in a folder name, is not recognised.
- Brain itself makes no internet connections. Search by meaning talks only to Ollama on the same computer.
- Handing a session to another tool gives that tool a summary of it, and the place of the full transcript in case it needs more. The tool's own privacy rules then apply. The transcript itself is not filtered.
- **Permission prompts stay on unless you switch them off.** To switch them off, press F4, wait a second, and press F4 again to confirm. One press switches them back on. The bottom of the window always shows the state. Switched off, Claude and agy open with `--dangerously-skip-permissions` and act without asking. Codex is not affected.
- To pass other flags, set `claude_args`, `agy_args` or `codex_args` in `~/.config/brain/config.json`.
- New chats use Claude Code unless you name a tool, or whichever tool you have. Set `default_tool` in the same file to change it.
- `brain uninstall` removes everything it made, except a kitty settings file you changed yourself.

## Development
- [docs/TESTING.md](docs/TESTING.md) is a 15-minute check to do by hand on a new computer.
- `tests/run.sh` runs all tests on Linux and macOS, with made-up sessions and stand-in tools. Do not clone into /tmp for this: Brain hides sessions there.
- `python3 tests/new_computer.py` installs, finds, opens, sends and uninstalls like a new user would, also on Windows (`pip install pywinpty` first).
- `.github/workflows/test.yml` runs these on GitHub's Linux, macOS and Windows machines, when started by hand.
- `tests/random_keys.sh` presses thousands of random keys and compares what the screen said with what was opened.
- `python3 tests/requests.py -v` measures accuracy on your own sessions, from a private list you write.
- `python3 tools/make_video.py demo.mp4` films the demo.

## Contributing
Bug reports, ideas and pull requests are welcome: open an [issue](https://github.com/15sam/brain/issues). Please leave private project names out of
screenshots and output. For a change, run `tests/run.sh` first and add a test for what you fixed.

## Licence
MIT, see [LICENSE](LICENSE).
