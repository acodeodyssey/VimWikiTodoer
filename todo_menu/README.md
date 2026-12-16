# todo_menu

Quick capture popup for the Vimwiki todos (the full board is `../todo_web`, hotkey **Super+Shift+D**). Same files: every page linked from `index.wiki`.

```
python3 todo_menu.py        # capture (default)      hotkey Super+D
python3 todo_menu.py note   # quick note
python3 todo_menu.py list   # today: overdue + due today
./install_shortcuts.sh      # Super+Shift+D → board, Super+D → this popup (optional args: BOARD_KEY ADD_KEY)
```

Tab cycles **capture → note → today**. Esc closes (capture stays open after Enter, so you can add several todos).

| key          | today                                           | capture                   |
|--------------|-------------------------------------------------|---------------------------|
| typing       | filters the list                                | the todo text             |
| ← / →        | category (`All` + every page)                   | target page               |
| ↑ / ↓        | move                                            | –                         |
| Enter        | toggle done/open                                | add the todo              |
| Space        | progress ○ → ◑ → ● (*)                          | types a space             |
| Alt+i / Alt+u | `*` important / `!` urgent on/off              | same, for the new todo    |
| Alt+← / Alt+→ | date: → no date / overdue → today → +1 day; ← −1 day, from today → no date | same |
| Alt+m        | menu: show/hide done, history, `→` delegated, gemma | menu                  |

(*) Space acts on the selected todo when the filter is empty or right after ↑/↓. Once you type, it's a normal space again. Ctrl+Enter adds the typed text even if it matches a todo. Older files may still contain ◔ / ◕: they count as in progress, the next step is ●.

**History:** done todos go to `history.wiki` (menu → *move done todos to history*, or automatically after 7 days via the board), under the day they were moved, with their done time and a link back. `history.wiki` and the index are never shown as pages.

## Notes

The `note` tab (Tab twice) saves one line per Enter, with the time:

- **Tagesnotiz** (first entry, ←/→): today's vimwiki diary page `diary/YYYY-MM-DD.wiki` (`<Leader>w<Leader>w` in vim).
- **a project file:** under `== Notizen ==`, in today's `=== DD.MM.YYYY ===` block, newest day on top. Section and block are created when missing.

The list shows what you noted there today. Project pages are meant to look like this:

```
= DEMO =
links to PLANNING.md / STATUS.md / board
== Todos ==
== Von Claude ==     ← written by Claude in ~/workspace/demo_ws (rule in its CLAUDE.md)
== Ideen ==
== Notizen ==
```

## Markers ("circle method")

Everything is plain vimwiki text:

| shown | in the file        | meaning           |
|-------|--------------------|-------------------|
| ○ ◔ ◑ ◕ ● | `[ ]` `[.]` `[o]` `[O]` `[x]` | progress (vimwiki's own checkbox states) |
| `*`   | `- [ ] * text`     | important         |
| `!`   | `- [ ] ! text`     | urgent            |
| `→`   | `- [ ] -> Name: text` | delegated      |
| `Do 26.11.` | `- [ ] text @26.11.` | planned for that day (optional) |
| `✓ 14:32` | `- [x] text ✓23.11.2026 14:32` | done time: added when you tick a todo off, removed when you reopen it (popup, web view; also kept in history.wiki) |

Markers can be combined in any order (`- [ ] * ! -> Name: text @26.11.`). In the popup you can also type `@heute`, `@morgen`, `@übermorgen`, a weekday (`@fr`, `@freitag`: the next one, today's weekday = next week), `@+3` or `@26.11`; they are stored as a fixed `@DD.MM.`. A year is only written when it isn't the nearest one (`@05.01.2028`).

## gemma (optional, only on request)

Runs on the ollama server `localhost` (`gemma4:12b`). Nothing is sent unless you ask, and nothing is written without ⏎ on a suggestion list (↑↓, Space on/off, ⏎ take over, Esc discard). If the server is down you get a message and everything else works as usual.

| how | what |
|-----|------|
| type `@llm text` (or menu → gemma input on) + Enter | free text → todo: `@llm bis donnerstag folien fertig, dringend` becomes `! Folien fertig @26.11.` in the entry, with a fitting file chosen. Check / edit, then ⏎ adds it. |
| menu → plan my day | suggests up to 5 open todos from **all** files for today; the ☑ ones get today's date |
| menu → split the selected todo | 3–5 steps, inserted indented below it |
| menu → new todos from the notes | reads the current project file (begin + end, ~5000 chars) and suggests new todos |

Settings: `TODO_LLM_URL`, `TODO_LLM_MODEL`, `TODO_LLM_TIMEOUT`, `TODO_SEARCH_URL` (SearXNG,
default `http://localhost:8888`, `""` = off: "Aufgabe erledigen" and memo_server's questions may search the web first).

Add mode starts on the last category you used (`~/.cache/todo_menu_last`). Only one popup can be open at a time.

Tests: `python3 -m pytest tests` (gemma is mocked there).
