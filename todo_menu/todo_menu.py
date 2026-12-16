#!/usr/bin/env python3
"""rofi-style popup for Vimwiki TODOs, built on ../todo_helper.py.

    todo_menu.py list   browse todos:  ←/→ category, ↑/↓ move, Enter toggle, Alt+←/→ date
    todo_menu.py add    new todo:      type text, ←/→ category, Enter add (stays open, Esc closes)
    todo_menu.py note   quick note:    type text, ←/→ where (Tagesnotiz = vimwiki diary), Enter save
"""
import argparse
import fcntl
import os
import re
import subprocess
import sys
import threading
from collections import namedtuple
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import todo_helper as th
import llm

ALL = "All"
DIARY = "Tagesnotiz"  # note mode: today's vimwiki diary page
HISTORY_NAME = "history"  # history.wiki in the vimwiki dir: archived done todos, never shown
LAST_CATEGORY_FILE = Path.home() / ".cache" / "todo_menu_last"
LOCK_FILE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "todo_menu.lock"

# Gruvbox, matching todo_helper.GRUVBOX_COLORS
BG = "#282828"
BG_ALT = "#3c3836"
FG = "#ebdbb2"
DIM = "#928374"
YELLOW = "#d79921"
GREEN = "#b8bb26"
RED = "#fb4934"
PURPLE = "#d3869b"
AQUA = "#8ec07c"
try:  # the shared colour theme (chosen in the todo TUI or the board; ../todo_web/theme.py)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "todo_web"))
    import theme as _theme
    _p = _theme.palette()
    BG, BG_ALT, FG, DIM = _p["bg"], _p["panel"], _p["text"], _p["dim"]
    YELLOW, GREEN, RED, PURPLE, AQUA = _p["accent"], _p["success"], _p["error"], _p["extra"], _p["info"]
except Exception:  # noqa: BLE001 - no theme: the gruvbox colours above
    pass
FONT = ("Hack", 12)


# ── Model (no Tk, unit-testable) ───────────────────────────────────────────────

def category_name(file_path):
    rel = os.path.relpath(file_path, th.VIMWIKI_DIR)
    return rel[:-5] if rel.endswith(".wiki") else rel


def history_file():
    return os.path.join(th.VIMWIKI_DIR, HISTORY_NAME + ".wiki")


def diary_file(day):
    return os.path.join(th.VIMWIKI_DIR, "diary", f"{day:%Y-%m-%d}.wiki")


def wiki_files():
    """Every file linked from index.wiki that exists, without duplicates
    (not the index or the diary index, they are only link lists, and not the history)."""
    skip = (th.INDEX_FILE, history_file(), os.path.join(th.VIMWIKI_DIR, "diary", "diary.wiki"))
    files = []
    for path in th.find_linked_files():
        if path not in files and path not in skip and os.path.isfile(path):
            files.append(path)
    return files


def load_todos(files):
    todos = []
    for path in files:
        todos.extend(th.load_todos_from_file(path)[0])
    return todos


MODES = ["add", "note", "list"]  # Tab cycles: capture, note, today
PROGRESS = [" ", ".", "o", "O", "x"]  # vimwiki listsyms: empty → quarter → half → three-quarters → done
CIRCLES = "○◔◑◕●"
VIEWS = ["all", "urgent", "important", "delegated", "progress", "due", "week", "undated"]
VIEW_BADGE = {"all": "", "urgent": " · !", "important": " · *", "delegated": " · →", "progress": " · ◑",
              "due": " · bis heute", "week": " · Woche", "undated": " · ohne @"}
VIEW_NAMES = {"all": "all", "urgent": "! urgent", "important": "* important", "delegated": "→ delegated",
              "progress": "◑ in progress", "due": "due by today", "week": "this week", "undated": "no date"}
# sort order of open todos: grouped by day (default), urgent first, important first, or only category / newest
SORTS = ["date", "urgent", "important", "newest"]
SORT_BADGE = {"date": "", "urgent": " · sort !", "important": " · sort *", "newest": " · sort new"}
SORT_NAMES = {"date": "by day (overdue, today, …, no date)", "urgent": "! first, then *",
              "important": "* first, then !", "newest": "newest first"}
IMPORTANT = "*"
URGENT = "!"
DELEGATED = "->"
MARKERS = ("important", "urgent", "delegated")
LLM_PREFIX = "@llm"
CHECKBOX_RE = re.compile(r"^(\s*-\s\[)([ .oOxX])(\]\s)(.*?)(\r?\n?)$")


def is_done(status):
    return status in "xX"


def circle(status):
    return CIRCLES[-1] if is_done(status) else CIRCLES[PROGRESS.index(status)]


def next_status(status):
    """Three steps: ○ open → ◑ in progress → ● done → ○. (◔ / ◕ from older files count as in progress.)"""
    if is_done(status):
        return " "
    return "o" if status == " " else "x"


Markers = namedtuple("Markers", "important urgent delegated body")


def parse_markers(text):
    """'* ! -> Name: x' → Markers(important, urgent, delegated, 'Name: x'); any order."""
    found = dict.fromkeys(MARKERS, False)
    words = text.split(" ")
    while words:
        which = {IMPORTANT: "important", URGENT: "urgent", DELEGATED: "delegated", "→": "delegated"}.get(words[0])
        if which is None or found[which]:
            break
        found[which] = True
        words.pop(0)
    return Markers(**found, body=" ".join(words))


def compose(important, urgent, delegated, body):
    markers = [m for m, on in ((IMPORTANT, important), (URGENT, urgent), (DELEGATED, delegated)) if on]
    return " ".join(markers + [body])


# ── Dates: an optional "@26.11." anywhere in the todo (written at the end) ──────

WEEKDAY_ABBR = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WEEKDAY_WORDS = {"mo": 0, "montag": 0, "di": 1, "dienstag": 1, "mi": 2, "mittwoch": 2, "do": 3,
                 "donnerstag": 3, "fr": 4, "freitag": 4, "sa": 5, "samstag": 5, "so": 6, "sonntag": 6}
DATE_RE = re.compile(r"(?<!\S)@(\d{1,2})\.(\d{1,2})(?:\.(\d{4})?)?(?!\S)")
RELATIVE_RE = re.compile(r"(?<!\S)@(\+\d{1,3}|[^\W\d_]+)(?!\S)")


def infer_year(day, month, today):
    """DD.MM. without a year → the nearest such date (@05.01. written in December is next January)."""
    best = None
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((candidate - today).days) < abs((best - today).days):
            best = candidate
    return best


def _match_date(match, today):
    day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
    try:
        return date(int(year), month, day) if year else infer_year(day, month, today)
    except ValueError:
        return None


def split_date(text, today=None):
    """'review PR @26.11.' → (date(…, 11, 26), 'review PR'); no valid date → (None, text)."""
    today = today or date.today()
    found = []

    def drop(match):
        parsed = _match_date(match, today)
        if parsed is None:
            return match.group(0)
        found.append(parsed)
        return ""

    rest = DATE_RE.sub(drop, text)
    return (found[-1], " ".join(rest.split())) if found else (None, text)


def todo_date(todo, today=None):
    return split_date(todo[3], today)[0]


def date_token(day, today=None):
    """'@26.11.', with the year only when it isn't the obvious one."""
    today = today or date.today()
    short = f"@{day.day:02d}.{day.month:02d}."
    return short if infer_year(day.day, day.month, today) == day else f"{short}{day.year}"


def set_date(text, day, today=None):
    """Replace / add (at the end) / with day=None remove the @date of a todo text."""
    today = today or date.today()
    rest = DATE_RE.sub(lambda m: "" if _match_date(m, today) else m.group(0), text)
    rest = re.sub(r"[ \t]{2,}", " ", rest).rstrip()
    return f"{rest} {date_token(day, today)}" if day else rest


def relative_date(word, today):
    word = word.lower()
    if word.startswith("+"):
        return today + timedelta(days=int(word[1:]))
    if word == "heute":
        return today
    if word == "morgen":
        return today + timedelta(days=1)
    if word in ("übermorgen", "uebermorgen"):
        return today + timedelta(days=2)
    if word in WEEKDAY_WORDS:  # the next such day; today's weekday means next week
        return today + timedelta(days=(WEEKDAY_WORDS[word] - today.weekday()) % 7 or 7)
    return None


def normalize_dates(text, today=None):
    """What you type in the popup → what is stored: @heute @morgen @fr @+3 @26.11 → @DD.MM."""
    today = today or date.today()

    def relative(match):
        day = relative_date(match.group(1), today)
        return date_token(day, today) if day else match.group(0)

    def absolute(match):
        day = _match_date(match, today)
        return date_token(day, today) if day else match.group(0)

    return DATE_RE.sub(absolute, RELATIVE_RE.sub(relative, text))


def shifted(day, step, today):
    """Alt+→: no date / overdue → today, else one day later. Alt+←: one day earlier, from today → no date."""
    if step > 0:
        return today if day is None or day < today else day + timedelta(days=1)
    return None if day is None or day <= today else day - timedelta(days=1)


def week_end(today):
    return today + timedelta(days=6 - today.weekday())


def day_label(day, today):
    delta = (day - today).days
    relative = {-1: "gestern", 0: "heute", 1: "morgen"}.get(delta)
    if relative:
        return relative
    label = f"{WEEKDAY_ABBR[day.weekday()]} {day.day:02d}.{day.month:02d}."
    return label if day.year == today.year else f"{label}{day.year}"


def date_group(day, today):
    """→ (rank, header) for the day-sorted list: overdue, every day up to the end of next week, later, undated."""
    if day is None:
        return 3, "ohne Datum"
    if day < today:
        return 0, "überfällig"
    if day <= week_end(today) + timedelta(days=7):
        full = f"{WEEKDAY_ABBR[day.weekday()]} {day.day:02d}.{day.month:02d}."
        relative = {0: "heute", 1: "morgen"}.get((day - today).days)
        return 1, f"{relative} · {full}" if relative else full
    return 2, "später"


# ── File edits ─────────────────────────────────────────────────────────────────

TODOS_HEADING_RE = re.compile(r"^==\s*Todos\s*==\s*$")
TOP_HEADING_RE = re.compile(r"^\s*={1,2}[^=]")  # '= Title =' or '== Section =='


def append_todo(file_path, text):
    """New todo at the end of the '== Todos ==' section if the page has one, else at the end of the file."""
    with open(file_path) as handle:
        lines = handle.readlines()
    section = next((i for i, line in enumerate(lines) if TODOS_HEADING_RE.match(line)), None)
    if section is None:
        with open(file_path, "a") as handle:
            handle.write(f"\n- [ ] {text}\n")
        return
    end = section + 1
    while end < len(lines) and not TOP_HEADING_RE.match(lines[end]):
        end += 1
    while end > section + 1 and not lines[end - 1].strip():
        end -= 1
    if end > 0 and not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    lines.insert(end, f"- [ ] {text}\n")
    with open(file_path, "w") as handle:
        handle.writelines(lines)


# ── done time: '✓23.11.2026 14:32' at the end of a done todo ───────────────────

DONE_RE = re.compile(r"(?<!\S)✓(\d{2})\.(\d{2})\.(\d{4}) (\d{2}):(\d{2})(?!\S)")


def split_done(text):
    """'paper ✓23.11.2026 14:32' → (datetime(2026, 11, 23, 14, 32), 'paper'); no stamp → (None, text)."""
    found = []

    def drop(match):
        day, month, year, hour, minute = map(int, match.groups())
        try:
            found.append(datetime(year, month, day, hour, minute))
        except ValueError:
            return match.group(0)
        return ""

    rest = DONE_RE.sub(drop, text)
    return (found[-1], " ".join(rest.split())) if found else (None, text)


def done_stamp(moment):
    return f"✓{moment:%d.%m.%Y %H:%M}"


def stamp_done(old_status, new_status, old_text, new_text, now=None):
    """The text to write: becoming done adds the time, becoming open removes it, editing keeps it."""
    old_at = split_done(old_text)[0]
    new_at, bare = split_done(new_text)
    if not is_done(new_status):
        return bare if new_at else new_text
    if new_at:
        return new_text
    if old_at:  # text edited while done: keep the original time
        return f"{bare} {done_stamp(old_at)}"
    if not is_done(old_status):  # just ticked off
        return f"{new_text.rstrip()} {done_stamp(now or datetime.now())}"
    return new_text  # done before stamps existed: don't invent a time


def rewrite_todo(todo, status=None, text=None, now=None):
    """Change the checkbox and/or text of one todo line, keeping indentation.
    Ticking a todo off appends the done time, reopening it removes it again."""
    file_path, line_idx, _, _ = todo
    lines = th.load_todos_from_file(file_path)[1]
    match = CHECKBOX_RE.match(lines[line_idx])
    if not match:
        return
    head, old_status, mid, old_text, eol = match.groups()
    new_status = old_status if status is None else status
    new_text = stamp_done(old_status, new_status, old_text, old_text if text is None else text, now)
    lines[line_idx] = f"{head}{new_status}{mid}{new_text}{eol}"
    with open(file_path, "w") as handle:
        handle.writelines(lines)


def fresh(todo):
    """The same todo re-read from disk (the file may have changed meanwhile); None if it is gone."""
    file_path, line_idx, _, text = todo
    current = th.load_todos_from_file(file_path)[0]
    for candidate in current:
        if candidate[1] == line_idx and candidate[3] == text:
            return candidate
    return next((c for c in current if c[3] == text), None)


def insert_subtasks(todo, steps):
    """Indented '- [ ]' steps below a todo (after children it already has)."""
    file_path, line_idx, _, _ = todo
    lines = th.load_todos_from_file(file_path)[1]
    indent = re.match(r"[ \t]*", lines[line_idx]).group(0)
    if not lines[line_idx].endswith("\n"):
        lines[line_idx] += "\n"
    pos = line_idx + 1
    while pos < len(lines) and lines[pos].strip() and \
            len(lines[pos]) - len(lines[pos].lstrip()) > len(indent):
        pos += 1
    lines[pos:pos] = [f"{indent}    - [ ] {step}\n" for step in steps]
    with open(file_path, "w") as handle:
        handle.writelines(lines)


def _cut_done(todos):
    """→ ({file: lines without the done todo lines}, [(file, line_idx, text) removed, in file order])."""
    by_file = {}
    for file_path, line_idx, status, _ in todos:
        if is_done(status):
            by_file.setdefault(file_path, []).append(line_idx)
    contents, removed = {}, []
    for file_path, indices in by_file.items():
        lines = th.load_todos_from_file(file_path)[1]
        for idx in sorted(set(indices), reverse=True):
            match = CHECKBOX_RE.match(lines[idx]) if idx < len(lines) else None
            if match and is_done(match.group(2)):  # file may have changed meanwhile
                removed.append((file_path, idx, match.group(4)))
                del lines[idx]
        contents[file_path] = lines
    return contents, sorted(removed)


def _write(contents):
    for file_path, lines in contents.items():
        with open(file_path, "w") as handle:
            handle.writelines(lines)


def delete_done(todos):
    """Remove completed todo lines (one write per file). Returns how many were deleted."""
    contents, removed = _cut_done(todos)
    _write(contents)
    return len(removed)


def archive_done(todos, today=None):
    """Move completed todo lines to history.wiki under today's heading, each with a link back
    to its file. The history is written first: if anything fails, nothing is lost."""
    today = today or date.today()
    contents, removed = _cut_done(todos)
    if not removed:
        return 0
    path = history_file()
    try:
        with open(path) as handle:
            old = handle.read()
    except FileNotFoundError:
        old = "= History =\n"
    heading = f"== {today:%d.%m.%Y} =="
    headings = re.findall(r"(?m)^==[^=].*==\s*$", old)
    block = "" if headings and headings[-1].strip() == heading else f"\n{heading}\n"
    block += "".join(f"- [x] {text} ([[{category_name(f)}]])\n" for f, _, text in removed)
    with open(path, "w") as handle:
        handle.write(old + ("" if old.endswith("\n") else "\n") + block)
    _write(contents)
    return len(removed)


NOTES_HEADING_RE = re.compile(r"^==\s*Notizen\s*==\s*$")


def _ensure_eol(lines):
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"


def add_note(path, text, now=None, diary=False):
    """'- 14:32 text' under today's '=== DD.MM.YYYY ===' block in '== Notizen ==' (newest day first,
    created if missing); in a diary page simply appended."""
    now = now or datetime.now()
    first, *more = [line.rstrip() for line in str(text).strip().splitlines()] or [""]
    note = f"- {now:%H:%M} {first}\n" + "".join(f"    {line}\n" if line.strip() else "" for line in more)
    if diary:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "w") as handle:
                handle.write(f"= {now:%d.%m.%Y} =\n\n")
        with open(path, "a") as handle:
            handle.write(note)
        return
    with open(path) as handle:
        lines = handle.readlines()
    _ensure_eol(lines)
    section = next((i for i, line in enumerate(lines) if NOTES_HEADING_RE.match(line)), None)
    if section is None:
        lines += ["\n", "== Notizen ==\n"]
        section = len(lines) - 1
    heading = f"=== {now:%d.%m.%Y} ==="
    pos = section + 1
    while pos < len(lines) and not lines[pos].strip():
        pos += 1
    if pos < len(lines) and lines[pos].strip() == heading:  # today's block exists: add at its end
        end = pos + 1
        while end < len(lines) and not lines[end].lstrip().startswith("="):
            end += 1
        while end > pos + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = note.splitlines(keepends=True)
    else:
        block = ["\n", heading + "\n", *note.splitlines(keepends=True)]
        if section + 1 < len(lines) and lines[section + 1].strip():
            block.append("\n")
        lines[section + 1:section + 1] = block
    with open(path, "w") as handle:
        handle.writelines(lines)


def todays_notes(path, day, diary=False):
    """The note lines written on that day (for display)."""
    try:
        with open(path) as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    if diary:
        return [line for line in lines if line.startswith("- ")]
    heading = f"=== {day:%d.%m.%Y} ==="
    if heading not in (line.strip() for line in lines):
        return []
    start = [line.strip() for line in lines].index(heading) + 1
    notes = []
    for line in lines[start:]:
        if line.lstrip().startswith("="):
            break
        if line.strip():
            notes.append(line)
    return notes


def toggle_todo(todo):
    rewrite_todo(todo, status=" " if is_done(todo[2]) else "x")


def cycle_progress(todo):
    rewrite_todo(todo, status=next_status(todo[2]))


def toggle_marker(todo, which):
    markers = parse_markers(todo[3])._asdict()
    markers[which] = not markers[which]
    rewrite_todo(todo, text=compose(**markers))


def matches(query, text):
    words = query.lower().split()
    text = text.lower()
    return all(word in text for word in words)


def describe(todo, today):
    """One line for gemma: '[DEMO] slides tts (dringend, geplant Fr 20.11., überfällig)'."""
    markers = parse_markers(todo[3])
    day, body = split_date(split_done(markers.body)[1], today)
    flags = [name for name, on in (("dringend", markers.urgent), ("wichtig", markers.important),
                                   ("delegiert", markers.delegated)) if on]
    if day:
        flags.append(f"geplant {day_label(day, today)}" + (", überfällig" if day < today else ""))
    if todo[2] in PROGRESS[1:-1]:
        flags.append("angefangen")
    return f"[{category_name(todo[0])}] {body.strip()}" + (f" ({', '.join(flags)})" if flags else "")


class MenuState:
    def __init__(self, files, mode="list", show_done=False, start_category=None, today=None):
        self.files = files
        self.mode = mode
        self.show_done = show_done
        self.view = "all"
        self.sort = SORTS[0]
        self._today = today
        self.categories = self._categories()
        self.cat_idx = 0
        if start_category in self.categories:
            self.cat_idx = self.categories.index(start_category)
        self.query = ""
        self.selected = 0
        self.todos = []

    @property
    def today(self):
        return self._today or date.today()

    def _categories(self):
        names = [category_name(f) for f in self.files]
        return {"add": names, "note": [DIARY] + names}.get(self.mode, [ALL] + names)

    @property
    def category(self):
        return self.categories[self.cat_idx]

    @property
    def category_file(self):
        """Target file for adding; None for the All view and the diary."""
        if self.category in (ALL, DIARY):
            return None
        return self.files[[category_name(f) for f in self.files].index(self.category)]

    def set_mode(self, mode):
        current = self.category
        self.mode = mode
        self.categories = self._categories()
        self.cat_idx = self.categories.index(current) if current in self.categories else 0
        self.selected = 0

    def cycle(self, step):
        self.cat_idx = (self.cat_idx + step) % len(self.categories)
        self.selected = 0

    def cycle_view(self):
        self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
        self.selected = 0

    def cycle_sort(self):
        self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
        self.selected = 0

    def _in_view(self, status, markers, day):
        today = self.today
        if self.view == "progress":
            return status in PROGRESS[1:-1]
        if self.view in MARKERS:
            return getattr(markers, self.view)
        if self.view == "due":
            return day is not None and day <= today
        if self.view == "week":
            return day is not None and day <= week_end(today)
        if self.view == "undated":
            return day is None
        return True

    def _sort_key(self, todo, markers, day, order):
        """Done last, then by self.sort, then category (index order), then newest first:
        todos are appended at the end of a file, so a higher line number = added later."""
        tail = (order.get(todo[0], len(order)), -todo[1])
        urgent_first = (not markers.urgent, not markers.important)
        when = day.toordinal() if day else 0
        if self.sort == "date":  # overdue, then day by day, undated last; ! before * within a day
            prio = (day is None, when) + urgent_first
        elif self.sort == "urgent":
            prio = urgent_first
        elif self.sort == "important":
            prio = (not markers.important, not markers.urgent)
        else:
            prio = ()
        return (is_done(todo[2]),) + prio + tail

    def open_todos(self):
        """Every open todo of the current category, ignoring query and view."""
        target = self.category_file
        return [t for t in self.todos if (target is None or t[0] == target) and not is_done(t[2])]

    def rows(self):
        """Visible todos for category / view / done-filter / query, sorted (see _sort_key)."""
        if self.mode == "note":
            return []
        target = self.category_file
        order = {path: i for i, path in enumerate(self.files)}
        visible = []
        for todo in self.todos:
            file_path, _, status, text = todo
            if target is not None and file_path != target:
                continue
            if is_done(status) and not self.show_done:
                continue
            markers = parse_markers(text)
            day = split_date(markers.body, self.today)[0]
            if not self._in_view(status, markers, day):
                continue
            if self.mode != "add" and not matches(self.query, text):
                continue
            visible.append((self._sort_key(todo, markers, day, order), todo))
        visible.sort(key=lambda pair: pair[0])
        return [todo for _, todo in visible]

    def move(self, step):
        count = len(self.rows())
        if count:
            self.selected = max(0, min(count - 1, self.selected + step))

    def selected_todo(self):
        rows = self.rows()
        if not rows:
            return None
        self.selected = min(self.selected, len(rows) - 1)
        return rows[self.selected]

    def select(self, file_path, line_idx):
        """Put the cursor back on a todo after a reload (it may have moved, e.g. to the top)."""
        for i, todo in enumerate(self.rows()):
            if todo[0] == file_path and todo[1] == line_idx:
                self.selected = i
                return


def format_row(todo, with_category, today=None):
    """→ (circle, Markers, date or None, body without the date, category suffix)"""
    file_path, _, status, text = todo
    markers = parse_markers(text)
    day, body = split_date(split_done(markers.body)[1], today)
    suffix = f"   · {category_name(file_path)}" if with_category else ""
    return circle(status), markers, day, body, suffix


def read_last_category():
    try:
        return LAST_CATEGORY_FILE.read_text().strip()
    except OSError:
        return None


def write_last_category(name):
    try:
        LAST_CATEGORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        LAST_CATEGORY_FILE.write_text(name)
    except OSError:
        pass


# ── Popup ──────────────────────────────────────────────────────────────────────

def primary_monitor():
    """(x, y, width, height) of the primary monitor from xrandr, or None (then the whole screen is used)."""
    try:
        out = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [l for l in out.splitlines() if " connected" in l]
    for line in sorted(lines, key=lambda l: " primary " not in l):  # primary first, else the first monitor
        match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", line)
        if match:
            w, h, x, y = map(int, match.groups())
            return x, y, w, h
    return None


class TodoPopup:
    WIDTH = 820
    MAX_ROWS = 16

    def __init__(self, state):
        import tkinter as tk
        self.tk = tk
        self.state = state
        self.nav = False  # True after ↑/↓: Space then cycles progress instead of typing
        self.new_markers = dict.fromkeys(MARKERS, False)  # flags for add mode
        self.new_date = None  # @date for add mode
        self.llm_mode = False  # menu "gemma input": Enter sends the typed text to gemma (same as @llm …)
        self.llm_filled = False  # the entry holds gemma's suggestion: the next Enter adds it as is
        self.llm_busy = False
        self.llm_label = ""
        self.proposal = None  # overlay: Alt+m menu, or a ☑ list waiting for ⏎ / Esc: {title, items, apply}
        self.proposal_sel = 0
        self.reload()

        root = self.root = tk.Tk(className="todo_menu")
        root.title("todo")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=YELLOW)  # 2px border colour

        frame = tk.Frame(root, bg=BG, padx=12, pady=10)
        frame.pack(fill="both", expand=True, padx=2, pady=2)

        top = tk.Frame(frame, bg=BG)
        top.pack(fill="x")
        self.prompt = tk.Label(top, font=(FONT[0], FONT[1], "bold"), bg=BG, fg=YELLOW)
        self.prompt.pack(side="left")
        self.entry_var = tk.StringVar()
        self.entry = tk.Entry(top, textvariable=self.entry_var, font=FONT, bg=BG_ALT, fg=FG,
                              insertbackground=FG, relief="flat", highlightthickness=0)
        self.entry.pack(side="left", fill="x", expand=True, padx=(10, 0), ipady=4)

        self.text = tk.Text(frame, font=FONT, bg=BG, fg=FG, relief="flat", highlightthickness=0,
                            height=self.MAX_ROWS, width=1, cursor="arrow", wrap="none")
        self.text.pack(fill="both", expand=True, pady=(10, 6))
        bold = (FONT[0], FONT[1], "bold")
        self.text.tag_configure("open", foreground=RED)
        self.text.tag_configure("progress", foreground=YELLOW)
        self.text.tag_configure("done", foreground=GREEN)
        self.text.tag_configure("urgent", foreground=RED, font=bold)
        self.text.tag_configure("important", foreground=YELLOW, font=bold)
        self.text.tag_configure("delegated", foreground=AQUA, font=bold)
        self.text.tag_configure("overdue", foreground=RED)
        self.text.tag_configure("today", foreground=YELLOW)
        self.text.tag_configure("date", foreground=PURPLE)
        self.text.tag_configure("head", foreground=DIM, font=bold)
        self.text.tag_configure("llm", foreground=PURPLE, font=bold)
        self.text.tag_configure("cat", foreground=AQUA)
        self.text.tag_configure("dim", foreground=DIM)
        self.text.tag_configure("cur", background=BG_ALT)
        self.text.tag_configure("seltext", foreground=YELLOW)

        self.hint = tk.Label(frame, font=(FONT[0], 9), bg=BG, fg=DIM, anchor="w", justify="left",
                             wraplength=self.WIDTH - 40)
        self.hint.pack(fill="x")

        self.entry_var.trace_add("write", self.on_query)
        for key, handler in {
            "<Escape>": self.close,
            "<Left>": lambda: self.on_cycle(-1),
            "<Right>": lambda: self.on_cycle(1),
            "<Up>": lambda: self.on_move(-1),
            "<Down>": lambda: self.on_move(1),
            "<Prior>": lambda: self.on_move(-self.MAX_ROWS),
            "<Next>": lambda: self.on_move(self.MAX_ROWS),
            "<Alt-i>": lambda: self.on_marker("important"),
            "<Alt-u>": lambda: self.on_marker("urgent"),
            "<Alt-Left>": lambda: self.on_shift(-1),
            "<Alt-Right>": lambda: self.on_shift(1),
            "<Alt-m>": self.on_menu,
            "<Return>": self.on_enter,
            "<KP_Enter>": self.on_enter,
            "<Control-Return>": self.on_add,
            "<Tab>": self.on_switch_mode,
        }.items():
            self.entry.bind(key, lambda e, k=key, h=handler: self.dispatch(k, h))
        self.entry.bind("<space>", self.on_space)
        self.entry.bind("<Key>", lambda e: "break" if self.proposal else None)  # no typing over a proposal

        self.render()
        root.update_idletasks()
        mx, my, mw, mh = primary_monitor() or (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        x = mx + (mw - self.WIDTH) // 2
        y = my + mh // 5
        root.geometry(f"{self.WIDTH}x{root.winfo_reqheight()}+{x}+{y}")
        root.after(30, self.grab)

    def grab(self, tries=20):
        """Override-redirect windows get no focus from the WM: grab the keyboard like rofi does."""
        self.root.lift()
        self.entry.focus_force()
        try:
            self.root.grab_set_global()
        except self.tk.TclError:
            if tries:
                self.root.after(50, lambda: self.grab(tries - 1))

    def run(self):
        self.root.mainloop()

    def close(self):
        try:
            self.root.grab_release()
        finally:
            self.root.destroy()

    def reload(self):
        self.state.todos = load_todos(self.state.files)

    def dispatch(self, key, handler):
        if self.proposal is not None:
            self.on_proposal_key(key)
        else:
            handler()
        return "break"

    # ── events
    def on_query(self, *_):
        self.nav = False
        self.state.query = self.entry_var.get()
        if not self.state.query.strip():
            self.llm_filled = False
        self.state.selected = 0
        self.render()

    def on_note(self):
        s = self.state
        text = self.entry_var.get().strip()
        if not text:
            return
        diary = s.category == DIARY
        path = diary_file(s.today) if diary else s.category_file
        add_note(path, text, diary=diary)
        self.entry_var.set("")
        self.render()
        self.flash(f"noted in {s.category}")

    def on_space(self, _event):
        if self.proposal is not None:
            if not self.proposal.get("menu"):
                item = self.proposal["items"][self.proposal_sel]
                item["on"] = not item["on"]
                self.render()
            return "break"
        s = self.state
        if s.mode != "list" or not (self.nav or not s.query):
            return None  # let the Entry type a space
        todo = s.selected_todo()
        if todo is not None:
            cycle_progress(todo)
            self.reload_keep(todo)
        return "break"

    def on_marker(self, which):
        if self.state.mode == "note":
            return
        if self.state.mode == "add":
            self.new_markers[which] = not self.new_markers[which]
            self.render()
            return
        todo = self.state.selected_todo()
        if todo is not None:
            toggle_marker(todo, which)
            self.reload_keep(todo)

    def on_shift(self, step):
        """Alt+←/→ (see shifted); add mode: the date of the new todo."""
        today = self.state.today
        if self.state.mode == "note":
            return
        if self.state.mode == "add":
            self.new_date = shifted(self.new_date, step, today)
            self.render()
            return
        todo = self.state.selected_todo()
        if todo is not None:
            day = todo_date(todo, today)
            new = shifted(day, step, today)
            if new != day:
                rewrite_todo(todo, text=set_date(todo[3], new, today))
                self.reload_keep(todo)

    def set_view(self, view):
        self.state.view = view
        self.state.selected = 0

    def set_sort(self, sort):
        self.state.sort = sort
        self.state.selected = 0

    def reload_keep(self, todo):
        """Reload from disk and keep the cursor on the same todo."""
        self.reload()
        self.state.select(todo[0], todo[1])
        self.render()

    def on_cycle(self, step):
        self.state.cycle(step)
        self.render()

    def on_move(self, step):
        self.nav = True
        self.state.move(step)
        self.render()

    def on_toggle_done(self):
        self.state.show_done = not self.state.show_done
        self.render()

    def on_switch_mode(self):
        s = self.state
        s.set_mode(MODES[(MODES.index(s.mode) + 1) % len(MODES)])
        if s.mode == "list":
            s.cat_idx = 0  # 'today' starts with everything that is due (All)
        self.entry_var.set("")
        self.render()

    def wants_llm(self, text):
        return not self.llm_filled and (self.llm_mode or text.lower().startswith(LLM_PREFIX))

    def on_enter(self):
        s = self.state
        if s.mode == "note":
            self.on_note()
            return
        query = s.query.strip()
        if s.mode == "add" or self.llm_filled or (query and self.wants_llm(query)):
            self.on_add()
            return
        todo = s.selected_todo()
        if todo is not None:
            toggle_todo(todo)
            # Keep the cursor on the same row: the toggled todo moves away
            # (done ones sort last), so the todo beneath it slides into place.
            self.reload()
            self.render()
        elif query:
            self.on_add()

    def on_add(self):
        if self.state.mode == "note":
            self.on_note()
            return
        raw = self.entry_var.get().strip()
        if not raw:
            return
        if self.wants_llm(raw):
            text = raw[len(LLM_PREFIX):].strip() if raw.lower().startswith(LLM_PREFIX) else raw
            if text:
                self.llm_parse(text)
            return
        target = self.state.category_file
        if target is None:
            self.flash("pick a category with ←/→ to add")
            return
        today = self.state.today
        markers = parse_markers(normalize_dates(raw, today))._asdict()
        if self.state.mode == "add":
            for which in MARKERS:
                markers[which] = markers[which] or self.new_markers[which]
            self.new_markers = dict.fromkeys(MARKERS, False)
        text = compose(**markers)
        if self.new_date and split_date(text, today)[0] is None:
            text = set_date(text, self.new_date, today)
        self.new_date = None
        append_todo(target, text)
        write_last_category(self.state.category)
        # stay open so several todos can be added in a row; Esc closes
        self.entry_var.set("")
        self.reload()
        self.render()
        self.flash(f"added to {self.state.category}: {text}")

    def done_todos(self):
        target = self.state.category_file
        return [t for t in self.state.todos if is_done(t[2]) and (target is None or t[0] == target)]

    def on_done_away(self, archive):
        """From the menu: list the done todos of the category (All = everywhere);
        ⏎ moves the ☑ ones to history.wiki (archive) or deletes them."""
        today = self.state.today

        def apply(chosen):
            todos = [t for t in (fresh(item["todo"]) for item in chosen) if t is not None]
            if archive:
                return f"moved {archive_done(todos, today)} done todo(s) to {HISTORY_NAME}.wiki"
            return f"deleted {delete_done(todos)} done todo(s)"

        items = [{"on": True, "todo": t, "label": describe(t, today), "detail": ""} for t in self.done_todos()]
        question = f"move to {HISTORY_NAME}.wiki" if archive else "delete for good"
        self.open_proposal(f"{question}? ({self.state.category})", items, apply,
                           prompt="history" if archive else "delete")

    # ── Alt+m: everything that isn't used every minute
    def on_menu(self):
        s = self.state
        todo = s.selected_todo() if s.mode == "list" else None
        items = []
        if s.mode == "list":
            items.append(("hide done todos" if s.show_done else "show done todos", self.on_toggle_done))
            done = len(self.done_todos())
            if done:
                items.append((f"move {done} done todo(s) to history …", lambda: self.on_done_away(True)))
                items.append((f"delete {done} done todo(s) …", lambda: self.on_done_away(False)))
            if todo is not None:
                items.append(("→ delegated on/off for the selected todo", lambda: self.on_marker("delegated")))
        elif s.mode == "add":
            items.append(("→ delegated on/off for the new todo", lambda: self.on_marker("delegated")))
        items.append(("gemma: plan my day (all files)", self.on_suggest_day))
        if todo is not None:
            items.append(("gemma: split the selected todo into steps", self.on_decompose))
        if s.category_file is not None:
            items.append((f"gemma: new todos from the notes in {s.category}", self.on_next_steps))
        items.append(("gemma input off" if self.llm_mode else "gemma input on (same as typing @llm …)",
                      self.on_llm_mode))
        self.open_menu("menu", items)

    def menu_views(self):
        self.open_menu("view", [(("● " if v == self.state.view else "   ") + VIEW_NAMES[v],
                                 lambda v=v: self.set_view(v)) for v in VIEWS],
                       selected=VIEWS.index(self.state.view))

    def menu_sorts(self):
        self.open_menu("sort", [(("● " if v == self.state.sort else "   ") + SORT_NAMES[v],
                                 lambda v=v: self.set_sort(v)) for v in SORTS],
                       selected=SORTS.index(self.state.sort))

    def open_menu(self, title, items, selected=0):
        self.proposal = {"title": title, "menu": True,
                         "items": [{"label": label, "action": action, "detail": ""} for label, action in items]}
        self.proposal_sel = selected
        self.render()

    # ── gemma (only on request: @llm prefix or the Alt+m menu)
    def on_llm_mode(self):
        self.llm_mode = not self.llm_mode
        self.llm_filled = False
        self.render()

    def run_llm(self, label, work, done):
        """Ask gemma in a thread (Tk keeps responding); done(result) runs back in the Tk thread."""
        if self.llm_busy:
            self.flash("gemma is still busy …")
            return
        self.llm_busy = True
        self.llm_label = label
        self.render()
        box = {}

        def worker():
            try:
                box["result"] = work()
            except llm.LLMError as exc:
                box["error"] = str(exc)
            except Exception as exc:  # never let a bad answer take the popup down
                box["error"] = f"gemma: {exc}"

        def poll():
            if not box:
                self.root.after(100, poll)
                return
            self.llm_busy = False
            if "error" in box:
                self.render()
                self.flash(box["error"], ms=4000)
            else:
                done(box["result"])

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, poll)

    def llm_parse(self, text):
        """@llm free text → todo line + category in the entry; the next Enter adds it (edit first if needed)."""
        s = self.state
        today = s.today
        names = [category_name(f) for f in s.files]
        current = s.category if s.category != ALL else None

        def done(result):
            line = compose(result["wichtig"], result["dringend"], False, result["text"])
            day = split_date("@" + result["datum"], today)[0] if result["datum"] else None
            if day:
                line = set_date(line, day, today)
            if result["datei"] in s.categories:
                s.cat_idx = s.categories.index(result["datei"])
            self.llm_filled = True
            self.entry_var.set(line)  # renders
            self.llm_filled = True  # on_query reset it only for an empty entry, but be explicit
            self.entry.icursor("end")
            self.flash(f"gemma → {s.category} · ⏎ add · edit first if you like", ms=4000)

        self.run_llm("reading your note", lambda: llm.parse_entry(text, names, current, today), done)

    def on_suggest_day(self):
        """gemma picks up to 5 open todos (from every file) for today; accepted ones get today's date."""
        s = self.state
        today = s.today
        pool = [t for t in s.todos if not is_done(t[2])]
        planned = [t for t in pool if todo_date(t, today) == today]
        candidates = sorted((t for t in pool if todo_date(t, today) != today),
                            key=lambda t: (todo_date(t, today) is None,
                                           (todo_date(t, today) or today).toordinal(),
                                           not parse_markers(t[3]).urgent, not parse_markers(t[3]).important,
                                           t[2] not in PROGRESS[1:-1]))[:60]
        if not candidates:
            self.flash("nothing to plan here")
            return

        def done(picks):
            items = [{"on": True, "todo": candidates[i], "label": describe(candidates[i], today), "detail": reason}
                     for i, reason in picks]
            if not items:
                self.render()
                self.flash(f"gemma: nothing more for today ({len(planned)} already planned)", ms=3000)
                return

            def apply(chosen):
                moved = 0
                for item in chosen:
                    todo = fresh(item["todo"])
                    if todo is not None:
                        rewrite_todo(todo, text=set_date(todo[3], today, today))
                        moved += 1
                return f"{moved} todo(s) planned for today"

            self.open_proposal(f"gemma: plan for today ({len(planned)} already planned)", items, apply)

        self.run_llm("planning your day", lambda: llm.suggest_day(
            [describe(t, today) for t in candidates], [describe(t, today) for t in planned], today), done)

    def on_decompose(self):
        """Split the selected todo into indented steps."""
        if self.state.mode != "list":
            return
        todo = self.state.selected_todo()
        if todo is None:
            self.flash("select a todo to split")
            return
        body = split_date(parse_markers(todo[3]).body, self.state.today)[1]

        def done(steps):
            if not steps:
                self.render()
                self.flash("gemma: no steps")
                return

            def apply(chosen):
                target = fresh(todo)
                if target is None:
                    return "the todo changed meanwhile, nothing inserted"
                insert_subtasks(target, [item["label"] for item in chosen])
                return f"{len(chosen)} step(s) added below the todo"

            items = [{"on": True, "label": step, "detail": ""} for step in steps]
            self.open_proposal(f"gemma: split „{body[:50]}“ into", items, apply)

        self.run_llm("splitting the todo", lambda: llm.decompose(body, category_name(todo[0])), done)

    def on_next_steps(self):
        """gemma reads the current project file and suggests new todos."""
        s = self.state
        target = s.category_file
        if target is None:
            self.flash("pick a project file with ←/→ first")
            return
        today = s.today
        try:
            notes = Path(target).read_text()
        except OSError as exc:
            self.flash(str(exc))
            return
        existing = [split_date(parse_markers(t[3]).body, today)[1] for t in s.open_todos()]
        category = s.category

        def done(suggestions):
            if not suggestions:
                self.render()
                self.flash("gemma: no new todos found")
                return

            def apply(chosen):
                for item in chosen:
                    append_todo(target, item["label"])
                return f"{len(chosen)} todo(s) added to {category}"

            items = [{"on": True, "label": text, "detail": ""} for text in suggestions]
            self.open_proposal(f"gemma: new todos from {category}?", items, apply)

        self.run_llm(f"reading {category}", lambda: llm.next_steps(notes, category, existing, today), done)

    def open_proposal(self, title, items, apply, prompt="gemma"):
        self.proposal = {"title": title, "items": items, "apply": apply, "prompt": prompt}
        self.proposal_sel = 0
        self.render()

    def on_proposal_key(self, key):
        p = self.proposal
        if p.get("menu"):
            if key in ("<Return>", "<KP_Enter>"):
                self.proposal = None
                p["items"][self.proposal_sel]["action"]()
                self.render()
                return
            if key in ("<Escape>", "<Alt-m>"):
                self.proposal = None
                self.render()
                return
        if key in ("<Up>", "<Prior>"):
            self.proposal_sel = max(0, self.proposal_sel - 1)
        elif key in ("<Down>", "<Next>"):
            self.proposal_sel = min(len(p["items"]) - 1, self.proposal_sel + 1)
        elif key in ("<Return>", "<KP_Enter>"):
            self.proposal = None
            chosen = [item for item in p["items"] if item["on"]]
            message = p["apply"](chosen) if chosen else "nothing taken over"
            self.reload()
            self.render()
            self.flash(message, ms=2500)
            return
        elif key == "<Escape>":
            self.proposal = None
            self.render()
            self.flash("discarded")
            return
        self.render()

    def flash(self, message, ms=1500):
        self.hint.configure(text=message, fg=RED)
        self.root.after(ms, self.render)

    # ── drawing
    def render(self):
        if self.proposal is not None:
            self.render_proposal()
            return
        s = self.state
        today = s.today
        if s.mode == "note":
            self.render_notes()
            return
        verb = "add to" if s.mode == "add" else "today"
        badges = (VIEW_BADGE[s.view] if s.view != "due" else "") + SORT_BADGE[s.sort] if s.mode == "list" else ""
        if s.mode == "add":
            m = self.new_markers
            badges += (" *" if m["important"] else "") + (" !" if m["urgent"] else "") + (" →" if m["delegated"] else "")
            if self.new_date:
                badges += f" @{day_label(self.new_date, today)}"
        if self.llm_mode:
            badges += " · llm"
        self.prompt.configure(text=f"{verb} ◀ {s.category} ▶{badges}")

        rows = s.rows()
        s.selected = min(s.selected, max(0, len(rows) - 1))
        grouped = s.mode == "list" and s.sort == "date"  # day headers
        lines = []  # ("head", label) or ("todo", index, todo)
        last_group = None
        for i, todo in enumerate(rows):
            if grouped:
                group = "erledigt" if is_done(todo[2]) else date_group(todo_date(todo, today), today)[1]
                if group != last_group:
                    lines.append(("head", group))
                    last_group = group
            lines.append(("todo", i, todo))
        sel_line = next((n for n, line in enumerate(lines) if line[0] == "todo" and line[1] == s.selected), 0)

        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not rows:
            msg = "  (no open todos)" if s.mode == "add" else "  (nothing here — Enter adds the typed text)"
            t.insert("end", msg, "dim")
        # keep the selected row inside the visible window
        first = max(0, min(sel_line - self.MAX_ROWS // 2, len(lines) - self.MAX_ROWS))
        for line in lines[first:first + self.MAX_ROWS]:
            if line[0] == "head":
                t.insert("end", f" ── {line[1]} " + "─" * 60 + "\n", "head")
                continue
            _, i, todo = line
            glyph, markers, day, body, suffix = format_row(todo, with_category=(s.category == ALL), today=today)
            is_sel = s.mode != "add" and i == s.selected
            status = todo[2]
            line_start = t.index("end-1c")
            t.insert("end", f" {glyph} ", "done" if is_done(status) else ("open" if status == " " else "progress"))
            if markers.important:
                t.insert("end", "* ", "important")
            if markers.urgent:
                t.insert("end", "! ", "urgent")
            if markers.delegated:
                t.insert("end", "→ ", "delegated")
            t.insert("end", body, "seltext" if is_sel else ("dim" if s.mode == "add" or is_done(status) else ()))
            # with day headers the header already says the day, except for overdue / later / done
            if day and not (grouped and not is_done(status) and date_group(day, today)[0] == 1):
                tag = "overdue" if day < today and not is_done(status) else ("today" if day == today else "date")
                t.insert("end", f"  {day_label(day, today)}", tag)
            done_at = split_done(todo[3])[0] if is_done(status) else None
            if done_at:
                t.insert("end", f"  ✓ {day_label(done_at.date(), today)} {done_at:%H:%M}", "dim")
            t.insert("end", suffix, "cat")
            t.insert("end", " " * 200)
            if is_sel:
                t.tag_add("cur", line_start, "end-1c")
            t.insert("end", "\n")
        t.configure(state="disabled")

        keys = "Alt+i * · Alt+u ! · Alt+←→ date · Alt+m menu"
        if s.mode == "add":
            hint = f"⏎ add · {keys} · @fr @+3 @26.11. · Tab note · Esc"
        else:
            hint = f"⏎ done · Space ○◑● · {keys} · Tab add · Esc · Super+Shift+D: board"
        busy = f"gemma: {self.llm_label} … · " if self.llm_busy else ""
        self.hint.configure(text=f"{busy}{len(rows)} · {hint}", fg=PURPLE if busy else DIM)

    def render_notes(self):
        s = self.state
        self.prompt.configure(text=f"note to ◀ {s.category} ▶" + (" · llm" if self.llm_mode else ""))
        diary = s.category == DIARY
        path = diary_file(s.today) if diary else s.category_file
        notes = todays_notes(path, s.today, diary)
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        where = f"diary/{s.today:%Y-%m-%d}.wiki" if diary else f"{s.category}.wiki → == Notizen =="
        t.insert("end", f" today in {where}\n", "head")
        if not notes:
            t.insert("end", "  (nothing yet today)", "dim")
        for line in notes[-(self.MAX_ROWS - 1):]:
            t.insert("end", f" {line.strip()}\n")
        t.configure(state="disabled")
        self.hint.configure(text="⏎ save note · ←→ where · Alt+m menu · Tab today · Esc", fg=DIM)

    def render_proposal(self):
        p = self.proposal
        self.prompt.configure(text="menu" if p.get("menu") else p["prompt"])
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", f" {p['title']}\n", "llm")
        for i, item in enumerate(p["items"]):
            line_start = t.index("end-1c")
            if p.get("menu"):
                t.insert("end", " › " if i == self.proposal_sel else "   ", "llm")
            else:
                t.insert("end", " ☑ " if item["on"] else " ☐ ", "llm" if item["on"] else "dim")
            t.insert("end", item["label"], "seltext" if i == self.proposal_sel else ())
            if item["detail"]:
                t.insert("end", f"   — {item['detail']}", "dim")
            t.insert("end", " " * 200)
            if i == self.proposal_sel:
                t.tag_add("cur", line_start, "end-1c")
            t.insert("end", "\n")
        t.configure(state="disabled")
        hint = "↑↓ move · ⏎ choose · Esc back" if p.get("menu") else \
            "↑↓ move · Space on/off · ⏎ take over the ☑ ones · Esc discard"
        self.hint.configure(text=hint, fg=PURPLE)


def main():
    parser = argparse.ArgumentParser(description="rofi-style popup for Vimwiki TODOs")
    parser.add_argument("mode", nargs="?", choices=MODES, default="add",
                        help="add (default): capture · note: quick note · list: what is due today")
    parser.add_argument("--show-done", action="store_true", help="also list completed todos")
    args = parser.parse_args()

    # one popup at a time: pressing the hotkey again while open does nothing
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return

    start = read_last_category() if args.mode == "add" else None
    state = MenuState(wiki_files(), mode=args.mode, show_done=args.show_done, start_category=start)
    state.view = "due"  # the list is 'today': overdue + due today (the full board is the web view)
    TodoPopup(state).run()


if __name__ == "__main__":
    main()
