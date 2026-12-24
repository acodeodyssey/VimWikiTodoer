# Integration: from the design to the real wiki

Status: plan. The screens in `design/` are clickable but use made-up data. This file says what connects them
to the wiki through the existing board server (`todo_web/server.py`, `todo_web/model.py`).

## Rules for this repo

No private details in the repo, its history, issues or commit messages: no host names, addresses, network or
access set-up, tokens, user names, real page names or real notes. Such settings go into
`~/.config/todo_web/` (as for the board, outside the repo). Examples and tests use made-up pages.

## Merging

Everything new lives in `todo_mobile/`. Changes to shared files stay small and in their own commits:

- `todo_web/server.py`: serve the phone app, configurable access, two routes for whole pages
- `todo_web/model.py`: read and save a whole page

Merge open work on `main` first, then update this branch before touching those two files.

## What the server already has

A todo is addressed by `ref = {file, line, text}`, all three from `/api/state`. If it changed on disk meanwhile the
server answers 409: reload the state and show a message, do not retry blindly.
Writes need the header `X-Todo-Web: 1`. When a write changed something, the answer carries `undo`; its id goes to `/api/undo`.

| Screen | Action | Route |
|---|---|---|
| Heute, Todos | load all todos and page names | `GET /api/state` |
| Heute | next event | `GET /api/calendar?start=…&end=…` |
| all | notice changes made elsewhere (poll) | `GET /api/version` |
| all | tick, progress, text, date, `*`, `!` | `POST /api/todo/update` `{ref, changes}` |
| Neues Todo | add | `POST /api/todo/add` `{file, text}` |
| Todo bearbeiten | add a step | `POST /api/todo/subtasks` `{ref, steps}` |
| Todo bearbeiten | tick a step (a step is a todo with `parent`) | `POST /api/todo/update` |
| Todo bearbeiten | delete, with its steps | `POST /api/todo/delete` `{ref}` |
| Wiki | search | `GET /api/search?q=…` |
| Wiki-Seite | text sections (without todos) | `GET /api/project?name=…` |
| Journal | read / add a note | `GET /api/journal`, `POST /api/note` `{target, text}` |
| toast | Rückgängig | `POST /api/undo` `{id}` |

`changes` takes `status` (`" "`, `"."`, `"o"`, `"O"`, `"x"`), `important`, `urgent`, `delegated`, `body` and
`date` (`YYYY-MM-DD` or `null`). For a new todo the markers and the date are part of `text`, for example
`* ! Kartons bestellen @28.12.`

## What is missing

1. **Whole page as text** (Seite bearbeiten, and the jump into Ideen / Notizen).
   - `GET /api/page?name=…` → `{text, version}`
   - `POST /api/page` `{name, text, version}` → 409 if the page changed since it was read, so an edit in vim or a
     synced change is never overwritten. Wrap it in `@undoable`.
   - Only pages from `files_by_name()`; never build a path from the name.
   - The jump needs line numbers, which `/api/project` does not return. Take them from the page text, as the
     prototype does.
2. **Access from the phone.** The server only listens on this machine and rejects other host names and origins
   (`only_local`). Keep that as the default. Another host name and an access token come from the local config, and
   without a token the server must refuse to start for anything but local use. The token is checked on reads too,
   compared in constant time, and never put in a URL or a log.
3. **Limits for the phone.** Some routes start programs on the computer or create issues (`/api/open`,
   `/api/project/open`, `/api/claude/…`, `/api/gitlab/issue`, `/api/close`). Allow phone sessions only the routes in
   the table plus the two above, as a list of allowed routes, not of blocked ones.
4. **Home screen app.** Web manifest, icon, `env(safe-area-inset-*)` in place of the fixed top and bottom padding.
5. **Theme.** Load `/theme.css` and use its variables in place of the fixed colours, so the phone follows the
   theme chosen on the computer.

## Order

1. Turn `design/logic.html` and the screens into plain HTML/CSS/JS in `todo_mobile/static/`, reading `/api/state`; try it
   locally in a narrow browser window against a copy of a wiki.
2. Todo writes with conflict message and undo.
3. Page text: routes, tests, then the edit screen.
4. Access and allowed routes, with tests that a request without a token gets nothing.
5. Home screen app, then a test on the phone: keyboard, date picker, jump into a section.

Without a connection the app shows a message and saves nothing. Working offline is a later topic: it needs a way to
merge edits made in two places.

## Before every push

    git diff main | grep -niE '([0-9]{1,3}\.){3}[0-9]{1,3}|/home/|token *[=:]|passw|https?://'

Every hit must be an example or a public address. Also search for your own host, network and page names.
