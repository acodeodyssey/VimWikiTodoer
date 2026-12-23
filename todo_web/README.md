# todo_web

Full-screen board for the vimwiki todos: the same files and syntax as the popup (`../todo_menu`), nothing new in the wiki.

```
./open.sh                         # starts the server if needed, opens a full-screen app window (F11 leaves full screen)
                                  # Esc closes the window (first it closes a panel/dialog, or leaves a text field);
                                  # the server keeps running, so the next Super+W opens instantly
                                  # is the board window already open, it is only brought to the front (no second window)
TODO_WEB_WINDOW=max ./open.sh     # maximized window instead
../todo_menu/install_shortcuts.sh # also registers Super+W for ./open.sh
python3 server.py                 # server only: http://127.0.0.1:5124/  (log: ~/.cache/todo_web.log)
                                  # after the Python code changed, open.sh restarts a running server; the board warns until then
```

## Terminal version (`tui.py`)

The same board in the terminal (Textual, `pip install --user textual`), same files, same model, no server needed:

```
python3 tui.py                  # tabs Heute / Kanban / Matrix / Woche / Journal / Projekte / GitLab / Claude (alias tdb or tbd)
python3 tui.py --wiki DIR       # another vimwiki folder, e.g. a copy to try things out
```

- **Mouse**: click a tab; double-click a todo (or Enter) → panel with every action as a button (text, ○◔◑◕●, `*` `!` `→`, heute / morgen / Mo / Datum …, steps, → Claude, ⤷ unter Todo, ⤴ ausrücken, Seite …, → GitLab-Issue, in vim, löschen); ＋ in a column adds a todo there (Heute: for today, Woche: for that day, In Arbeit: already started, Matrix: with that quadrant's `*` `!`, Projekte: on that page); the footer keys are clickable too.
- **Keys**: ←/→ or h/l column, ↑/↓ or j/k todo, 1–8 tabs, Strg+K search, Enter panel, Space next progress, x done, i `*`, u `!`, d date (`fr`, `+3`, `26.11.`, empty = none), s step, `<` / `>` into the column left/right (Kanban: status, Matrix: quadrant, Woche: day / Pool), Entf delete, c → Claude, v vim at that line, a new todo, z undo, `[` `]` week, r reload, ? help, q quit.
- **Journal**: notes per day, newest first (diary, `=== DD.MM.YYYY ===` blocks, meeting logs), and the log of the last 30 days (ticked off + history.wiki). The filter field (`/`) narrows both by page or words; the note field at the bottom (`n`) writes to Tagesnotiz or a page.
- **Strg+K** (or `/` outside Journal/GitLab): type to jump to a tab or project page, open a todo's panel, find a line in any page (incl. diary and history; Enter opens vim there), or create a todo (in the last used page) / a diary note from the text.
- **GitLab**: your open issues and MRs (zugewiesen + Review, von mir, Entscheidung nötig, ganze Gruppe), filter by kind, project and text (`/`), ↻ reloads. Enter / click on one: open in the browser, ＋ Todo (editable, pick the page), copy link, hide the project („ausgeblendet“ shows them again). Form on the right creates an issue (asks first); from a todo's panel „→ GitLab-Issue“ fills it and appends the new link to that todo. Same config and token as the board.
- **Claude** tab (8): all Claude-Warteschlangen by project (● läuft / ○ wartet, numbered in queue order, steps below), ▶ starten for the highlighted task's page, ↑ ↓ (or K / J) to reorder; „Von Claude“ and the other `-> Claude:` todos; numbers on top. **w** (anywhere) or „＋ Warteschlange“ in the panel queues a todo like on the board (tells a running session, else starts one; asks first). In the panel of a queued task: ↑ früher, ↓ später, aus der Warteschlange.
- **Mouse**: one click highlights, a double click opens the panel. **Drag and drop**: drag a todo onto another column (Kanban: status, Matrix: `*` `!`, Woche: day / Pool, Heute: today / Erledigt heute, Claude-Warteschlangen: queue it) or onto the right seven eighths of another todo to make it its step (the left eighth, or empty space in the column, moves it into the column); a label shows what the drop will do, z undoes it.
- **→ Claude** works like on the board (marks `-> Claude:` and starts Claude Code in the project's workspace, tmux pane or terminal); if it can't start, the task goes to the clipboard. Projekte has ▶ Claude-Aufträge and ▶ Claude.
- **Transparency**: the TUI leaves its background to the terminal, so WezTerm's `window_background_opacity` shows through (tiles, tabs, gaps); dialogs, fields, buttons and the footer stay solid. `TODO_TUI_OPAQUE=1 tdb` paints everything in the theme colour. `TODO_TUI_PLAIN=1` removes the bar behind the tabs.
- **in vim** (v, the panel's button, Projekte, a search hit): inside tmux it opens as a popup over the board (85 %, rounded border in the theme's accent colour, file name as title; `$EDITOR` at that line), the board keeps running and shows your edits when you close it. Outside tmux it takes the whole terminal as before.
- Undo (z) covers changes made in this TUI; vim edits show up within ~2 s, done todos are auto-archived like on the board.
- Look: bento grid (tiles of different sizes, title in the border, small number tiles on Heute / Journal / Woche) in the colours of Wada Sanzo's combination no. 262 (Eugenia Red #da525d, Ivory Buff #ebd3a2, Citrine #b09f36, Cossack Green #437742); **f** (or Strg+K „farben …“, or Textual's own Strg+P theme list) picks another combination for everything (see „One colour theme everywhere“): all 228 with 3–4 colours (`wada_colors.json`, from github.com/mattdesl/dictionary-of-colour-combinations, MIT), each turned into a readable dark theme (darkest colour → background, lightest → text, red-ish → overdue, green-ish → done). The choice is kept in `~/.config/todo_web/theme.json` (shared).
- Speed: tabs are built when first opened (start ~0.5 s incl. Python, first opening of a tab ~0.2–0.4 s once, then switching < 10 ms); only the visible tab is redrawn, one widget per list (a change incl. writing ~25 ms); no animations.
- Not (yet) in the TUI: the GitLab state chips on cards, the heat map / review in Journal, gemma (✦) functions, Tagesstart, Eingang.

## One colour theme everywhere (`theme.py`)

Pick **Phosphor grün** / **Phosphor bernstein** (monochrome, old terminal screen: every colour is one phosphor in different brightness) or a colour combination from Sanzo Wada's *Dictionary of Color Combinations* (the 228 with 3–4 colours) in the TUI (**f**, Strg+K „farben“, Strg+P) or on the board (**◐ Farben** top right, or Strg+K „Farben“). The choice (`~/.config/todo_web/theme.json`) applies to:

| where | how |
|---|---|
| TUI | own Textual theme; follows a choice made on the board within ~2 s |
| board | `/theme.css` overrides the colour variables of `style.css`; follows a choice made in the TUI within ~2 s |
| popup (`todo_menu`, Super+D) | colours at start |
| tmux | `~/.config/todo_web/theme.tmux` (status bar, borders, popups), loaded by the last line of `~/.tmux.conf`, reloaded on every choice |
| vim / nvim | `~/.vim/colors/wada.vim`, loaded at the end of `~/.vimrc` (`termguicolors`, `colorscheme wada`); a running vim takes a new choice when it gets the focus back |
| WezTerm | `~/.config/todo_web/theme_wezterm.lua` (colours + ANSI palette), loaded in `wezterm.lua`, which reloads by itself |

Each combination becomes a readable dark palette: darkest colour → background, lightest → text, reddish → overdue/errors, greenish → done, the boldest other one → accent; text colours are lightened to contrast ≥ 4.5 where needed. The generated files are rewritten on every choice: don't edit them. Backups of the three dotfiles from before: `*.bak-2026-12-02`. Environment for tests: `TODO_THEME_DIR`, `TODO_THEME_VIM`, `TODO_THEME_NO_TMUX=1`.

## Views

Five tabs: **Heute**, **Übersicht** (switch Projekte | Kanban | Matrix, remembers the last one), **Woche**, **Journal** and **GitLab**. **Strg+K** anywhere: jump to a view or project, find a todo, or type text to create a todo / diary note.

| view | what you do with the mouse |
|---|---|
| **Heute** | three columns: **Zu tun** (overdue, today, in progress, `!` without date; ＋ or double-click adds a todo for today, dropping a card here sets today), **Termine** of the day as a timeline (the running one highlighted) with **Erledigt heute** below (drop a card there to tick it off), and **Notizen heute** with a note field. ☀ Tagesstart and ✦ Vorschläge at the top. On a portrait monitor (or a window narrower than 1200 px) it switches to two columns: Zu tun on the left, Termine, Erledigt heute and Notizen heute stacked on the right. |
| **Kanban** | columns Offen ○ / In Arbeit ◔◑◕ / Wartet → / Erledigt ●; dragging changes the checkbox (or `→`). Optional one row per file. „→ History" in the Erledigt column. |
| **Matrix** | important × urgent; dragging sets `*` and `!`. Open todos only. |
| **Woche** | Pool (no date) + Mo–So, ‹ › for other weeks; dragging sets or removes `@DD.MM.`. **Double-click** free space in a day (or the pool) for a new todo on that day: Enter adds it and closes the field, Esc cancels; file = the filtered one, else the capture bar's. Overdue todos show up red under today. |
| **Projekte** | one card per wiki page (open, overdue, next date, „von Claude", last note, progress). Click: todos by section, Ideen/Notizen, add a todo (goes under `== Todos ==`) or a note, ✦ ideas from the notes, open in vim. |
| **Journal** | **Notizen** on top, per day, newest first (diary pages, `=== DD.MM.YYYY ===` blocks, meeting logs like `== 27.10 ==`) with that day's meetings; below the **Log** of finished todos: ticked off but not yet archived, then history.wiki per day. Notes are always shown in full; the log shows 30 days („ältere anzeigen" for more). The right column (scrolls on its own) holds the review: **activity heat map** (26 weeks of finished todos, archived or not; click a day to jump to its notes or log), this week / last 30 days, „→ History" for done todos not archived yet, finished per project (4 weeks), the overdue list (☀ einsortieren opens Tagesstart) and the ✦ weekly review by gemma. Filter by page, switch Notizen / Termine / Log, full-text search across all pages. Note input. |
| **GitLab** | your open issues and MRs: assigned + review requests, created by you, „Entscheidung nötig", or the whole group; filter by kind, project, label, text; ↻ reloads. **＋ Todo** per item. Form on the right: **create an issue** (project, title, description, labels, assign to me, optionally also as todo). The ⟶ **GitLab-Issue** button in a todo's side panel fills the form and appends the new issue's link to that todo. |

Everywhere:
- **Rückgängig**: every change shows a short message with *Rückgängig* (7 s). It puts the file(s) back, unless they were changed elsewhere meanwhile.
- **☀ Tagesstart** (Woche, and once a day by itself when something is overdue): today's meetings, overdue todos with *heute / morgen / next Monday / ohne Datum / ●* (also for all at once), what is planned today, and ✦ gemma suggestions.
- **📥 Eingang** (Kanban, when the inbox page has open todos): sort the todos of `Quick Notes` one by one: edit, pick a page, date and `*` `!`, then *einsortieren* (moves it with its steps into that page's `== Todos ==`), *● erledigt*, *bleibt hier* or *löschen*.
- **Kanban „Offen"** shows `!`, `*` and this week's dates first; the rest is folded into „+ N weitere".
- **Progress** has three steps: ○ offen → ◑ in Arbeit → ● erledigt.
- **Done todos are archived automatically** to history.wiki 7 days after they were ticked off (`auto_archive_days` in the config, 0 = off).
- **Click a card** → side panel: edit text (Enter saves), `*` `!` `→`, progress ○◔◑◕●, date, steps (indented todos below it) incl. ✦ split, ◎ focus, open in vim.
- **Click the circle** on a card → next progress step.
- **Delete**: „löschen“ in the side panel (takes its steps along), ✕ next to a step in the panel (on hover). Undo as always.
- **Todo as a step of another todo**: drag a card onto the **right half** of another card (it shows „⤷ als Schritt“; the left half is the column as before), or „⤷ unter Todo …“ in the side panel (search, also other pages). Its own steps move along, one level deeper. „⤴ ausrücken“ in the panel of a step makes it a todo of its own again, right below its former parent.
- **New todos**: double-click free space (or ＋) in Kanban „Offen", double-click a day in Woche, or the field on a project page. Same syntax as the popup (`*`, `!`, `@fr`, `@+3`, `@26.11.`); starting with `@llm …` lets gemma turn free text into a todo (check, then Enter). The file picker remembers the last file.
- **✦ Tag planen** (in Woche): gemma suggests todos for today from all files, knowing today's meetings; the checked ones get today's date.
- A project page also shows „Wartet auf deine Entscheidung" (STATUS.md) and „Gerade offen" (PLANNING.md) when its workspace has them; „Von Claude" todos are on the page and in Kanban.
- **Fokus**: one todo full screen, 25/5 min timer, steps, note to the project.
- Saving in vim updates the board within ~2 s. Every write first re-finds the todo on disk; if it changed meanwhile you get a message instead of a wrong edit.

## Projects, Steckbrief and agents

A **project** is a `=== Name ===` heading inside `== Projekte ==` in `index.wiki` with exactly one page linked below it. Its **Steckbrief** is a block of vimwiki definition lines right under the page title (edit in vim or with „bearbeiten" on the project page; nothing else on the page is touched):

```
= DEMO =
Workspace:: ~/workspace/demo_ws
Dokumente:: ~/workspace/demo_ws/docs/studie
GitLab:: group/project
Board:: https://…
Agent:: claude (Devcontainer, demo_ws/CLAUDE.md)
Stichworte:: DEMO, Robotik
```

Projekte tab: projects first (✓ per filled field; „Seite anlegen" for a listed page that doesn't exist yet), then the other pages. A project page shows the Steckbrief with **VS Code**, **Terminal**, **Dokumente**, **GitLab**, **Board**, the agent guides found in the workspace (CLAUDE.md, AGENTS.md, PLANNING.md, STATUS.md) and the most recently changed documents (click opens them; only files inside the Dokumente folders can be opened).

- **Briefing kopieren** (project page, and „Briefing" in a todo's panel): Markdown with task, steps, Steckbrief, open todos, ideas, last notes and recent documents, for any agent or AI tool.
- **→ Claude** (todo panel), one click: the todo becomes `- [ ] -> Claude: …` (Kanban: Wartet →) and **Claude Code starts working on exactly this task** (in your attached tmux session, e.g. in Guake: a new pane in the window „claude", Guake drops down; without tmux a terminal window) in the project's workspace, with the briefing as context. If a running devcontainer contains the workspace, Claude runs inside it (`docker exec`, wiki at `/vimwiki`); otherwise on the host (`Agent:: claude (Host)` forces that). Claude asks before changing things, ticks the task with ` ✓time` and writes questions under `== Von Claude ==`. **▶ Claude-Aufträge (n)** on the project page starts one session for all open tasks; **▶ Claude** next to it opens a free Claude session in the workspace (same place: devcontainer or host, tmux or terminal) with the project briefing as context, which waits for your instructions and changes nothing in the wiki. If Claude can't be started, the instruction is put on the clipboard instead. Nothing starts by itself.
- **Claude-Warteschlange** (one per project): „＋ Warteschlange“ on a card (on hover) or in a todo's panel marks it `-> Claude:` and moves it (with its steps) to the end of `== Claude-Warteschlange ==` on its page (created after `== Todos ==` if missing; editable in vim, order = priority). „↑ früher“ / „↓ später“ / „aus der Warteschlange“ in the panel of a queued task. **▶ starten** on the queue block of the project page opens one Claude session for the whole queue: Claude shows a plan (order, what runs in parallel, order of each task's steps, what gets bigger) and waits for your OK, that is the only approval; then it works through, independent tasks in parallel as subagents (own git worktree each when they change code), ticks every step as soon as it is done, puts questions under `== Von Claude ==` and carries on with the others. While it runs the block shows „● läuft“ and a newly queued task is typed straight into that session („Neu in der Warteschlange: …“, tmux only); when it is done it re-reads the queue anyway. If no session runs, „＋ Warteschlange“ starts one right away (still plan first, then your OK). Tasks put into the section in vim wait for ▶ starten or the next „＋ Warteschlange“; nothing starts in the background. The session counts as running while its tmux pane still runs Claude.
- A task with steps (→ Claude or the queue): Claude first picks a sensible order for the steps and ticks each one right away.
- **Steps**: „▸ 1/3 Schritte" on a card unfolds the steps (tick them, „+ Schritt" adds one). In the side panel one field below the steps with three buttons: **＋** (or Enter) adds the text as a step, **✦ zerlegen** lets gemma split the todo (or add what is still missing), **✦ los** treats the text as an instruction („hake alles zur Literatur ab", „verschieb auf Freitag und mach es dringend"): gemma proposes new / ticked / reopened / removed steps and changes to text, date, `*` `!` or done; you confirm per item, everything applied is one undo step.

## Calendar (Outlook) and GitLab: `~/.config/todo_web/config.json`

Created on first start, readable only by you (600). Changes apply without restarting.

```json
{
  "calendar": ["https://…/calendar.ics"],
  "gitlab_url": "https://gitlab.example.com",
  "gitlab_token": "…",
  "gitlab_group": "group/project",
  "gitlab_hide_projects": [],
  "auto_archive_days": 7,
  "inbox": "Quick Notes"
}
```

- **calendar**: ICS links or paths to exported `.ics` files, several allowed. Outlook on the web: Settings → Calendar → Shared calendars → *Publish a calendar* → pick the calendar, „Can view all details" → copy the **ICS** link. Anyone with that link can read the calendar: keep it in this file only. Read only; recurring meetings, exceptions, moved/cancelled occurrences and Windows time zones are handled (`ical.py`). Links are re-fetched every 10 min, files when they change.
  Shows up in **Woche** (meetings at the top of each day; dashed = tentative/free, faded = over), as **next meeting** in the top bar (click → Woche), and ✦ Tag planen tells gemma how full today is.
- **gitlab_token**: a personal access token with scope `read_api` (GitLab → avatar → Edit profile → Access tokens). It is only ever sent to `gitlab_url`. Falls back to the `GITLAB_TOKEN` environment variable.
  `gitlab_hide_projects`: projects (or whole groups) never shown, e.g. `["other/resources/hardware"]`; set with the „ausblenden" button in the GitLab tab, undo via „N ausgeblendet".
  The GitLab tab lists your open issues and merge requests (assigned to you, review requested, or „Entscheidung nötig" in `gitlab_group`); **＋ Todo** writes `- [ ] Title [[url|project#1]]` into the file chosen in the capture bar. Cards with such a link show the live state (`demo_decision#1 · offen`), orange when GitLab says closed/merged but the todo is still open. GitLab is only written to when you press „Issue anlegen" in the GitLab tab; that needs write permission on the token (fine-grained: *Work Item: Create*; classic: scope `api`).

## Safety

The server listens on 127.0.0.1 only, rejects other host names (DNS rebinding), and every write needs the `X-Todo-Web` header from a local origin, so other web pages can't change your wiki through your browser. gemma is only called when you press a ✦ button or type `@llm`.

Other settings (environment): `TODO_WEB_PORT` (5124), `TODO_WEB_CONFIG`, `TODO_TZ`, plus the `TODO_LLM_*` ones from `../todo_menu/llm.py`.

Tests: `python3 -m pytest tests` (and `../todo_menu/tests`).
