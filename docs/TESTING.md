# Testing Brain on your computer

About 15 minutes. Brain only reads your session files. **Before sending a screenshot or any output, check it for private project names.**

Write down for each line: works, or what happened instead.

## 1. Start
| # | Do this | Should happen |
|---|---|---|
| 1 | `brain --version` | Prints a version |
| 2 | `brain demo` | A moving brain in colour, with made-up projects. Esc leaves |
| 3 | `brain install` | Says how many sessions it found |
| 4 | `brain doctor` | No problems you can't explain |
| 5 | `brain` | Your own recent sessions are listed |
| 6 | Ctrl+Alt+B (Windows, and GNOME on Linux) | The same window opens |

## 2. Find a session
| # | Do this | Should happen |
|---|---|---|
| 7 | Type two or three words about an old chat | It is at or near the top |
| 8 | The same with a small typo | Still found |
| 9 | Press Enter on it | **That** chat opens, in its own folder, with its history |
| 10 | Type the full title of a chat, Enter | It opens, and nothing is sent to it |
| 11 | Type nonsense like `qqzzxx`, Enter | "Nothing matches". Nothing opens |

## 3. Send a message along
| # | Do this | Should happen |
|---|---|---|
| 12 | `<words of a chat>, tell me where we stopped` | The line under the box shows what will be sent |
| 13 | Press Enter | That chat opens and gets exactly that message |
| 14 | Paste a long text with several lines | It all arrives in the box, and nothing opens by itself |

## 4. Keys
| # | Do this | Should happen |
|---|---|---|
| 15 | ↑ ↓ | Moves through the chats and shows where you left off |
| 16 | Ctrl+N, a name, Enter. Then type that name | The nickname finds the chat |
| 17 | Ctrl+T on a chat | Offers a copy, or another tool you have |
| 18 | F4 (fn+F4 on a MacBook), wait a second, F4 again. Then F4 once more | It asks first, then the switch at the bottom turns ON, then OFF. Leave it OFF |
| 19 | F3 | Your history replays. Any key ends it |
| 20 | Make the window small, then large | The picture adjusts |

## 5. Only if it applies to you
| # | Do this | Should happen |
|---|---|---|
| 21 | Hand a chat to another tool with Ctrl+T, Enter | The other tool opens and knows what the chat was about |
| 22 | Sign in to a second Claude account, open an old chat | The line above the list says "in a copy", Enter opens it, and the copy knows the conversation. After `brain accounts ask` it asks first |
| 23 | Leave Claude Code waiting for an answer, open Brain | That project is red |

## Afterwards
`brain uninstall` then `pipx uninstall brain4sess` removes everything. Your sessions stay as they are.

Please report: your system and terminal app, the numbers that failed, and what you saw.
The most serious failure is the **wrong chat** opening, or a message you did not mean to send.
