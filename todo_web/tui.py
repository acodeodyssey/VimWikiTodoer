#!/usr/bin/env python3
"""Terminal version of the todo board: the same wiki files, the same model as the web view (model.py).

    python3 tui.py                 # Heute / Kanban / Woche / Projekte, keyboard and mouse
    python3 tui.py --wiki DIR      # another vimwiki folder (e.g. a copy for trying things out)

Click a todo (or Enter) → panel with every action as a button. Keys are listed in the footer and under ?.
Saving in vim updates the view within ~2 s; every write re-finds the todo on disk first (model.find).
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import model  # noqa: E402
import projects  # noqa: E402
import theme as theme_lib  # noqa: E402
from rich.text import Text  # noqa: E402
from textual import on, work  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.containers import Container, Horizontal, Vertical, VerticalScroll  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.theme import Theme  # noqa: E402
from textual.widgets import (Button, Checkbox, Footer, Input, OptionList, Select, SelectionList,  # noqa: E402
                             Static, TabbedContent, TabPane, Tabs, TextArea)
from textual.widgets.option_list import Option  # noqa: E402

tm = model.tm
CIRCLES = "○◔◑◕●"
# Colour themes from Sanzo Wada, A Dictionary of Color Combinations (wada_colors.json: the combinations with 3–4
# colours). The four names below are the roles the views use; they are set from the chosen combination.
# Default: no. 262 (Eugenia Red, Ivory Buff, Citrine, Cossack Green).
RED, IVORY, CITRINE, GREEN = "#da525d", "#ebd3a2", "#b09f36", "#437742"  # error, text, accent, done
DEFAULT_THEME = "wada-262"  # the choice itself lives in theme.py (~/.config/todo_web/theme.json, shared)


def make_theme(name):
    """The Textual theme for a theme name of theme.py (Wada combination or phosphor) → (Theme, {role: colour})."""
    p = theme_lib.palette(name)
    textual_theme = Theme(name=p["name"], primary=p["primary"], secondary=p["accent"], accent=p["accent"],
                          warning=p["accent"], error=p["error"], success=p["success"], foreground=p["text"],
                          background=p["bg"], surface=p["surface"], panel=p["panel"], dark=True)
    return textual_theme, {"error": p["error"], "text": p["text"], "accent": p["accent"], "done": p["success"]}


def swatch(choice):
    """'███ ███ ███  262  Eugenia Red 2, Ivory Buff, …' as coloured text (choice from theme.choices())."""
    text = Text()
    for color in choice["colors"]:
        text.append("███", style=color)
        text.append(" ")
    if choice["name"].startswith("wada-"):
        text.append(f" {choice['label']:>3}  ", style="bold")
        text.append(", ".join(choice["names"]))
    else:
        text.append(f" {choice['label']}", style="bold")
        text.append("  (einfarbig)", style="dim")
    return text




WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
KANBAN = [  # (key, title, test, changes when a todo is moved here) — as in the web board
    ("open", "Offen ○", lambda t: not t["done"] and not t["delegated"] and t["progress"] == 0, {"status": " "}),
    ("doing", "In Arbeit ◑", lambda t: not t["done"] and not t["delegated"] and t["progress"] > 0, {"status": "o"}),
    ("wait", "Wartet →", lambda t: not t["done"] and t["delegated"], {"delegated": True}),
    ("done", "Erledigt ●", lambda t: t["done"], {"status": "x"}),
]
MATRIX = [  # (key, title, important, urgent)
    ("q_iu", "Wichtig & dringend: sofort", True, True),
    ("q_i", "Wichtig, nicht dringend: planen", True, False),
    ("q_u", "Dringend, nicht wichtig: abgeben", False, True),
    ("q_n", "Weder noch: später / streichen", False, False),
]
TABS = ["heute", "kanban", "matrix", "woche", "journal", "projekte", "gitlab", "claude"]
TAB_NAMES = ["Heute", "Kanban", "Matrix", "Woche", "Journal", "Projekte", "GitLab", "Claude"]
QUEUE = projects.QUEUE  # '== Claude-Warteschlange ==' on a page: Claude's tasks in order
GL_SCOPES = [("assigned", "zugewiesen + Review"), ("created", "von mir erstellt"),
             ("decision", "Entscheidung nötig"), ("group", "ganze Gruppe")]
HELP = """\
[b]Maus[/b]: Todo anklicken → Panel mit allen Aktionen · ＋ in einer Spalte → neues Todo · Reiter oben anklicken
             Fußzeile: Tasten anklicken

[b]Navigation[/b]   ←/→ oder h/l  Spalte wechseln   ↑/↓ oder j/k  Todo   1–8  Reiter   \\[ ]  Woche zurück/vor
[b]Todo[/b]         Enter  Panel   Leertaste  nächster Fortschritt (○ → ◑ → ●)   x  erledigt an/aus
             i  * wichtig   u  ! dringend   d  Datum   s  Schritt anfügen   e  Text bearbeiten
             < / >  in die Spalte links/rechts (Kanban: Status, Matrix: Feld, Woche: Tag)   Entf  löschen
             c  → Claude (markiert und startet Claude Code)   w  ＋ Claude-Warteschlange
             v  in vim: das markierte Todo an seiner Zeile, sonst die markierte Seite (Projekte),
                die Notiz-Seite (Journal) oder das Todo zum GitLab-Eintrag
             K / J  in der Warteschlange früher / später
[b]Allgemein[/b]    f  Farben wählen (Wada-Sanzo-Kombinationen, auch über Strg+K „farben …“ und Strg+P)
             Strg+K  Suche: Ansicht, Projekt, Todo, Text in allen Seiten, oder neues Todo / neue Notiz
             a  neues Todo   z  Rückgängig   r  neu laden   ?  diese Hilfe   q  beenden

Datum eingeben wie im Popup: heute, morgen, fr, +3, 26.11. (leer = Datum entfernen).
Text wie im Popup: * ! am Anfang, @fr / @+3 / @26.11. irgendwo.\nJournal: n  Notiz schreiben   /  filtern     GitLab: /  filtern, Enter auf einem Eintrag: öffnen, ＋ Todo, …"""


# ── helpers ─────────────────────────────────────────────────────────────────────

def ref(t):
    return {"file": t["file"], "line": t["line"], "text": t["text"]}


def in_queue(t):
    return t["section"] == QUEUE and not t["parent"]


def is_claude_task(t):
    return t["delegated"] and t["body"].startswith(projects.CLAUDE_TASK)


def parse_day(text, today):
    """'fr' / '@fr' / '26.11.' / '+3' → date; '' → None; nonsense → ValueError."""
    text = text.strip()
    if not text:
        return None
    token = text if text.startswith("@") else "@" + text
    day = tm.split_date(tm.normalize_dates(token, today), today)[0]
    if day is None:
        raise ValueError(f"unbekanntes Datum: {text}")
    return day


def sort_todos(todos, order):
    return sorted(todos, key=lambda t: (t["done"], not t["urgent"], not t["important"], t["date"] or "9999",
                                        order.get(t["file"], 99), -t["line"]))


def day_text(iso, today):
    day = date.fromisoformat(iso)
    return tm.day_label(day, today)


def copy_text(app, text):
    """Clipboard: xclip / xsel if there, else the terminal's (OSC 52)."""
    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "-ib"], ["wl-copy"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text, text=True, timeout=3, check=True)
                return
            except (OSError, subprocess.SubprocessError):
                continue
    app.copy_to_clipboard(text)


# ── widgets ─────────────────────────────────────────────────────────────────────

class TodoList(OptionList):
    """A todo list as one widget (rows are drawn, not mounted): fast even with hundreds of todos.
    Headings are disabled rows; Enter / click posts OptionList.OptionSelected."""
    BINDINGS = [Binding("j", "cursor_down", show=False), Binding("k", "cursor_up", show=False)]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.todos = []  # parallel to the rows: todo dict or None for a heading
        self.signature = None
        self.drag = None  # {todo, x, y, moved} while the mouse button is down on a todo
        self.dragged = False

    async def _on_click(self, event):
        """One click highlights, a double click opens the panel (OptionList would select on every click)."""
        event.prevent_default()  # skip OptionList's own click handler
        if self.dragged:  # the click that ends a drag
            self.dragged = False
            return
        index = event.style.meta.get("option")
        if index is None or index >= len(self.todos) or self.todos[index] is None:
            return
        self.highlighted = index
        self.focus()
        if event.chain >= 2:
            self.action_select()

    def _on_mouse_down(self, event):
        index = event.style.meta.get("option")
        if event.button == 1 and index is not None and index < len(self.todos) and self.todos[index] is not None \
                and isinstance(self.parent, Column):
            self.drag = {"todo": self.todos[index], "x": event.screen_x, "y": event.screen_y, "moved": False}
            self.capture_mouse()

    def _on_mouse_move(self, event):
        drag = self.drag
        if drag is None:
            return
        if not drag["moved"] and abs(event.screen_x - drag["x"]) + abs(event.screen_y - drag["y"]) < 2:
            return
        drag["moved"] = True
        self.app.drag_move(drag["todo"], event.screen_x, event.screen_y)

    async def _on_mouse_up(self, event):
        drag, self.drag = self.drag, None
        self.release_mouse()
        if drag and drag["moved"]:
            self.dragged = True
            self.set_timer(0.3, lambda: setattr(self, "dragged", False))  # no click may follow (other widget)
            await self.app.drop(drag["todo"], event.screen_x, event.screen_y)
        elif drag:
            self.app.drag_end()

    def show(self, entries, keep=None):
        """entries: [(todo, label) | (None, heading)]; keeps the highlighted todo (by id) if it is still there."""
        # what is shown (step counts, dates, headings …), not only the todo lines: else a changed count stays
        signature = [(t["id"] if t else None, label.plain if isinstance(label, Text) else str(label)) for t, label in entries]
        if signature == self.signature:  # nothing changed: don't touch the widget
            return
        self.signature = signature
        current = self.current_todo
        keep = keep or (current["id"] if current else None)
        old_index = self.highlighted or 0
        self.todos = [t for t, _ in entries]
        options = []
        for t, label in entries:
            label = label if isinstance(label, Text) else Text(str(label), style="bold")
            label.no_wrap, label.overflow = True, "ellipsis"
            options.append(Option(label, disabled=t is None))
        self.set_options(options)
        ids = [t["id"] if t else None for t in self.todos]
        if keep and keep in ids:
            target = ids.index(keep)
        else:  # the todo left this list: stay at the same height
            here = [n for n, i in enumerate(ids) if i]
            target = next((n for n in here if n >= old_index), here[-1] if here else None)
        self.highlighted = target

    @property
    def current_todo(self):
        n = self.highlighted
        return self.todos[n] if n is not None and 0 <= n < len(self.todos) else None

    def select_todo(self, t):
        """Highlight t (found by file + line, else by its text) and scroll it into view. → found"""
        for match in (lambda todo: todo["file"] == t["file"] and todo["line"] == t["line"],
                      lambda todo: todo["file"] == t["file"] and todo["body"] == t["body"]):
            for n, todo in enumerate(self.todos):
                if todo and match(todo):
                    self.highlighted = n
                    self.scroll_to_highlight()
                    return True
        return False


class Tabbed(TabbedContent):
    """TabbedContent that ignores a stale 'a widget in pane X got focus' message: with quick tab switches it
    arrives after the next tab was chosen and would switch back."""

    def _on_tab_pane_focused(self, event):
        focused = self.app.focused
        if focused is None or event.tab_pane not in focused.ancestors:
            event.prevent_default()  # Textual calls the handler of every class; this skips TabbedContent's
            event.stop()


class View(Container):
    """A tab's content; builder is a generator method of the app (uses the usual `with` compose style)."""

    def __init__(self, builder, **kw):
        super().__init__(classes="view", **kw)
        self.builder = builder

    def compose(self):
        yield from self.builder()


class Tile(Vertical):
    """A bento tile: rounded box, title in the top border."""

    def __init__(self, title="", **kw):
        classes = " ".join(["tile", kw.pop("classes", "")]).strip()
        super().__init__(classes=classes, **kw)
        self.border_title = title


class Stat(Static):
    """A small bento tile with one big number."""

    def __init__(self, label, **kw):
        super().__init__(classes="tile stat", **kw)
        self.border_title = label

    def show(self, value, note="", color=None):
        text = Text(str(value), style=f"bold {color or IVORY}")
        if note:
            text.append(f"  {note}", style="dim")
        self.update(text)


class Column(Tile):
    """A tile with a todo list (and ＋ for a new todo). key identifies it for adding / moving."""

    def __init__(self, title, key, add=True, buttons=(), **kw):
        super().__init__(title, classes="column", **kw)
        self.key, self.title, self.add, self.buttons = key, title, add, buttons

    def compose(self):
        if self.add or self.buttons:
            with Horizontal(classes="colhead"):
                for label, bid, tip in self.buttons:
                    yield Button(label, id=bid, classes="add wide", tooltip=tip)
                if self.add:
                    yield Button("＋ neu", classes="add", tooltip="neues Todo in dieser Spalte")
        yield TodoList()

    def set_title(self, title):
        self.title = title
        self.border_title = title

    @property
    def list(self):
        return self.query_one(TodoList)


# ── dialogs ─────────────────────────────────────────────────────────────────────

class Ask(ModalScreen):
    """One input line (or a yes/no question when text is None). → the text, True, or None (Esc)."""
    BINDINGS = [Binding("escape", "dismiss(None)", "abbrechen")]

    def __init__(self, title, value="", text=True, files=None, file=None, hint=""):
        super().__init__()
        self.title_, self.value, self.text, self.files, self.file, self.hint = title, value, text, files, file, hint

    def compose(self):
        with Vertical(classes="dialog"):
            yield Static(self.title_, classes="dtitle")
            if self.files:
                yield Select([(f, f) for f in self.files], value=self.file if self.file in self.files else self.files[0],
                             allow_blank=False, id="file")
            if self.text:
                yield Input(self.value, id="text")
            if self.hint:
                yield Static(self.hint, classes="hint")
            with Horizontal(classes="buttons"):
                yield Button("OK", variant="primary", id="ok")
                yield Button("Abbrechen", id="cancel")

    def on_mount(self):
        if self.text:
            self.query_one(Input).focus()
        else:
            self.query_one("#ok").focus()

    def result(self):
        if not self.text:
            return True
        value = self.query_one(Input).value
        return (self.query_one("#file", Select).value, value) if self.files else value

    @on(Input.Submitted)
    @on(Button.Pressed, "#ok")
    def ok(self):
        self.dismiss(self.result())

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.dismiss(None)


class Pick(ModalScreen):
    """Choose one of many (filter as you type). options: [(label, value)] → value or None."""
    BINDINGS = [Binding("escape", "dismiss(None)", "abbrechen")]

    def __init__(self, title, options, start=None):
        super().__init__()
        self.title_, self.options, self.start = title, options, start

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static(self.title_, classes="dtitle")
            yield Input(placeholder="filtern …")
            yield OptionList(*self.make())

    def make(self, words=()):
        return [Option(label, id=str(n)) for n, (label, _) in enumerate(self.options)
                if all(w in str(label).lower() for w in words)][:300]

    def on_mount(self):
        self.query_one(Input).focus()
        values = [v for _, v in self.options]
        if self.start in values:  # open at the current choice
            self.query_one(OptionList).highlighted = values.index(self.start)

    @on(Input.Changed)
    def filter(self, event):
        options = self.query_one(OptionList)
        options.clear_options()
        options.add_options(self.make(event.value.lower().split()))
        options.highlighted = 0 if options.option_count else None

    @on(Input.Submitted)
    def take_first(self):
        options = self.query_one(OptionList)
        if options.option_count:
            self.dismiss(self.options[int(options.get_option_at_index(options.highlighted or 0).id)][1])

    @on(OptionList.OptionSelected)
    def chosen(self, event):
        self.dismiss(self.options[int(event.option.id)][1])


class Palette(ModalScreen):
    """Strg+K: type to find a view, project, todo or a line in any page; or create a todo / note from the text.
    items(query) → [(kind, label, action)]; dismisses with the chosen action (a callable)."""
    BINDINGS = [Binding("escape", "dismiss(None)", "abbrechen"), Binding("down", "move(1)", show=False),
                Binding("up", "move(-1)", show=False)]

    def __init__(self, items):
        super().__init__()
        self.items_for, self.found = items, []

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Input(placeholder="Suchen: Ansicht, Projekt, Todo, Text …  (Enter öffnet)", id="pq")
            yield OptionList(id="pl")

    def on_mount(self):
        self.query_one(Input).focus()
        self.update("")

    @on(Input.Changed)
    def changed(self, event):
        self.update(event.value)

    def update(self, query):
        self.found = self.items_for(query)
        options = self.query_one(OptionList)
        rows = []
        for kind, label, _ in self.found:
            row = Text(f"{kind:>14.14s}  ", style="dim")
            row.append_text(label) if isinstance(label, Text) else row.append(label)
            rows.append(Option(row))
        options.set_options(rows)
        options.highlighted = 0 if rows else None

    def action_move(self, step):
        options = self.query_one(OptionList)
        if options.option_count:
            options.highlighted = max(0, min(options.option_count - 1, (options.highlighted or 0) + step))

    @on(Input.Submitted)
    def submit(self):
        n = self.query_one(OptionList).highlighted
        if n is not None and n < len(self.found):
            self.dismiss(self.found[n][2])

    @on(OptionList.OptionSelected)
    def chosen(self, event):
        self.dismiss(self.found[event.option_index][2])


class Menu(ModalScreen):
    """A few buttons; dismisses with the chosen value (None on Esc)."""
    BINDINGS = [Binding("escape", "dismiss(None)", "abbrechen")]

    def __init__(self, title, choices, hint=""):
        super().__init__()
        self.title_, self.choices, self.hint = title, choices, hint

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static(self.title_, classes="dtitle")
            if self.hint:
                yield Static(self.hint, classes="hint")
            with Horizontal(classes="buttons"):
                for n, (label, _) in enumerate(self.choices):
                    yield Button(label, id=f"m{n}", variant="primary" if n == 0 else "default")
                yield Button("abbrechen", id="cancel")

    def on_mount(self):
        self.query_one("#m0").focus()

    @on(Button.Pressed)
    def pressed(self, event):
        bid = event.button.id
        self.dismiss(None if bid == "cancel" else self.choices[int(bid[1:])][1])


class Help(ModalScreen):
    BINDINGS = [Binding("escape,q,question_mark", "dismiss(None)", "schließen")]

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("Tastenkürzel", classes="dtitle")
            yield Static(HELP)
            yield Button("schließen", id="close")

    @on(Button.Pressed)
    def close(self):
        self.dismiss(None)


class Panel(ModalScreen):
    """Everything you can do with one todo, as buttons (the web board's side panel)."""
    BINDINGS = [Binding("escape", "dismiss(None)", "schließen")]

    def __init__(self, todo_id):
        super().__init__()
        self.todo_id = todo_id

    @property
    def todo(self):
        return self.app.by_id.get(self.todo_id)

    def compose(self):
        with VerticalScroll(classes="dialog wide panel"):
            yield Static(id="info")
            yield Input(id="body", placeholder="Text (Enter speichert)")
            with Horizontal(classes="buttons"):
                for n, circle in enumerate(CIRCLES):
                    yield Button(circle, id=f"p{n}", classes="circle", tooltip=["offen", "¼", "in Arbeit", "¾", "erledigt"][n])
                yield Button("* wichtig", id="important")
                yield Button("! dringend", id="urgent")
                yield Button("→ delegiert", id="delegated")
            with Horizontal(classes="buttons"):
                yield Button("heute", id="d_today")
                yield Button("morgen", id="d_tomorrow")
                yield Button("Mo", id="d_monday", tooltip="nächster Montag")
                yield Button("Datum …", id="d_ask")
                yield Button("kein Datum", id="d_none")
            yield Static("Schritte", classes="sub")
            yield TodoList(id="steps")
            yield Input(id="step", placeholder="neuer Schritt (Enter fügt an)")
            with Horizontal(classes="buttons"):
                yield Button("→ Claude", id="claude", variant="primary", tooltip="markiert als -> Claude: und startet Claude Code")
                yield Button("⤷ unter Todo …", id="nest")
                yield Button("⤴ ausrücken", id="unnest")
                yield Button("Seite …", id="move", tooltip="auf eine andere Wiki-Seite verschieben")
                yield Button("→ GitLab-Issue", id="gitlab", tooltip="Formular im GitLab-Reiter füllen; der Issue-Link wird ans Todo angehängt")
            with Horizontal(classes="buttons", id="queuebar"):
                yield Button("＋ Warteschlange", id="q_add", tooltip="als -> Claude: ans Ende der Claude-Warteschlange der Seite")
                yield Button("↑ früher", id="q_up")
                yield Button("↓ später", id="q_down")
                yield Button("aus der Warteschlange", id="q_remove", tooltip="zurück unter == Todos == (bleibt -> Claude:)")
            with Horizontal(classes="buttons"):
                yield Button("in vim", id="vim")
                yield Button("löschen", id="delete", variant="error")
                yield Button("schließen", id="close")

    def on_mount(self):
        self.query_one("#body", Input).focus()
        self.fill()

    def fill(self):
        """(Re)draw from the app's current state; the todo vanished → close."""
        t = self.todo
        if t is None:
            self.dismiss(None)
            return
        today = self.app.today
        info = Text()
        info.append(f"{t['file']}", style="bold")
        if t["section"]:
            info.append(f" · {t['section']}", style="dim")
        if t["parent"] and t["parent"] in self.app.by_id:
            info.append(f"\nSchritt von „{self.app.by_id[t['parent']]['body']}“", style="dim")
        if t["date"]:
            info.append(f"\nfällig {day_text(t['date'], today)}", style=f"{RED}" if t["date"] < today.isoformat() and not t["done"] else "")
        if t["done_at"]:
            info.append(f"\nerledigt {t['done_at'].replace('T', ' ')}", style=f"{GREEN}")
        self.query_one("#info", Static).update(info)
        body = self.query_one("#body", Input)
        if not body.has_focus or body.value == "":
            body.value = t["body"]
        for n in range(5):
            self.query_one(f"#p{n}", Button).variant = "success" if t["progress"] == n else "default"
        for key in ("important", "urgent", "delegated"):
            self.query_one(f"#{key}", Button).variant = "warning" if t[key] else "default"
        self.query_one("#unnest").display = bool(t["parent"] and t["parent"] in self.app.by_id)
        queued = in_queue(t)
        self.query_one("#q_add").display = not t["done"] and not t["parent"] and not queued
        for bid in ("#q_up", "#q_down", "#q_remove"):
            self.query_one(bid).display = queued and not t["done"]
        steps = [(s, self.app.label(s, depth=0, show_file=False)) for s in self.app.kids.get(t["id"], [])]
        self.query_one("#steps", TodoList).show(steps or [(None, "– keine –")])

    async def change(self, label, fn, close=False):
        ok = await self.app.write(label, fn)
        if ok and close:
            self.dismiss(None)
        elif ok:
            self.fill()

    @on(Input.Submitted, "#body")
    async def save_text(self, event):
        t = self.todo
        if t and event.value.strip() and event.value.strip() != t["body"]:
            await self.change("Text", lambda: model.update(ref(t), {"body": event.value}))

    @on(Input.Submitted, "#step")
    async def add_step(self, event):
        t, text = self.todo, event.value.strip()
        if t and text:
            event.input.value = ""
            await self.change("Schritt", lambda: model.add_subtasks(ref(t), [text]))

    @on(OptionList.OptionSelected, "#steps")
    async def toggle_step(self, event):
        event.stop()
        step = event.option_list.todos[event.option_index]
        if step:
            await self.app.write("Schritt", lambda: model.update(ref(step), {"status": " " if step["done"] else "x"}))
            self.fill()

    @on(Button.Pressed)
    async def pressed(self, event):
        t, bid, today = self.todo, event.button.id, self.app.today
        if t is None:
            return
        if bid == "close":
            self.dismiss(None)
        elif bid and bid[0] == "p" and bid[1:].isdigit():
            await self.change("Fortschritt", lambda: model.update(ref(t), {"status": tm.PROGRESS[int(bid[1:])]}))
        elif bid in ("important", "urgent", "delegated"):
            await self.change("Markierung", lambda: model.update(ref(t), {bid: not t[bid]}))
        elif bid.startswith("d_") and bid != "d_ask":
            day = {"d_today": today, "d_tomorrow": today + timedelta(days=1),
                   "d_monday": today + timedelta(days=(7 - today.weekday()) or 7), "d_none": None}[bid]
            await self.change("Datum", lambda: model.update(ref(t), {"date": day.isoformat() if day else None}))
        elif bid == "d_ask":
            self.app.ask_date(t, after=self.fill)
        elif bid == "claude":
            self.dismiss(None)
            self.app.call_later(self.app.to_claude, t)  # its question opens once the panel is closed
        elif bid == "nest":
            self.app.ask_nest(t, after=self.fill)
        elif bid == "unnest":
            await self.change("Ausrücken", lambda: model.unnest_todo(ref(t)), close=True)
        elif bid == "move":
            self.app.ask_move(t, after=lambda: self.dismiss(None))
        elif bid == "vim":
            self.dismiss(None)
            self.app.open_vim(t)
        elif bid == "q_add":
            self.dismiss(None)
            self.app.call_later(self.app.enqueue, t)  # its question opens once the panel is closed
        elif bid in ("q_up", "q_down"):
            await self.app.queue_shift(t, -1 if bid == "q_up" else 1)
            self.dismiss(None)
        elif bid == "q_remove":
            await self.change("aus der Warteschlange", lambda: projects.dequeue(ref(t)), close=True)
        elif bid == "gitlab":
            self.dismiss(None)
            self.app.issue_from_todo(t)
        elif bid == "delete":
            self.app.ask_delete(t, after=lambda: self.dismiss(None))


# ── app ─────────────────────────────────────────────────────────────────────────

class TodoTUI(App):
    TITLE = "Todos"
    CSS = """
    Screen { background: ansi_default; layers: base drag; }  /* the terminal's own background: WezTerm's transparency */
    TabbedContent, ContentSwitcher, TabPane, .view, .bento { background: transparent; }
    Tabs { background: $surface; }  /* the menu bar: own colour, so only WezTerm's text_background_opacity applies */
    App.plain Tabs { background: transparent; }  /* TODO_TUI_PLAIN=1: no bar behind the tabs */
    Tab { background: transparent; }
    App.opaque Screen { background: $background; }
    TabbedContent, ContentSwitcher, TabPane { height: 1fr; }
    TabPane { padding: 0; }
    .view { height: 1fr; }
    .bento { layout: grid; grid-gutter: 1 2; padding: 1 2 0 2; height: 1fr; }
    .tile { border: round $panel-lighten-2; background: transparent; height: 1fr; padding: 0 1;
            border-title-color: $secondary; border-title-style: bold; border-subtitle-color: $text-muted; }
    .tile:focus-within { border: round $accent; border-title-color: $accent; }
    .stat { height: 5; content-align: left middle; padding: 0 2; }
    .colhead { height: 1; align-horizontal: right; }
    Button.add { min-width: 7; width: 7; height: 1; border: none; padding: 0; background: $panel; color: $secondary; }
    Button.add:hover { background: $primary; color: $foreground; }
    #dragghost { layer: drag; position: absolute; width: auto; height: 1; background: transparent; }
    .droptarget { border: double $accent; }
    Button.add.wide { width: auto; min-width: 7; padding: 0 1; margin-left: 1; }
    TodoList { height: 1fr; background: transparent; border: none; padding: 0; text-wrap: nowrap; text-overflow: ellipsis; }
    TodoList:focus { border: none; }
    .tile OptionList { border: none; background: transparent; padding: 0; }
    .tile OptionList:focus { border: none; }
    #jlogtext { text-wrap: nowrap; text-overflow: ellipsis; }

    #heutegrid { grid-size: 4 3; grid-rows: 5 1fr 1fr; }
    #c_today { column-span: 2; row-span: 2; }
    #t_termine, #c_donetoday { column-span: 2; }
    #termine { height: 1fr; color: $foreground; }
    #kanbangrid { grid-size: 4 1; grid-columns: 3fr 2fr 2fr 2fr; }
    #matrixgrid { grid-size: 2 2; grid-columns: 3fr 2fr; grid-rows: 3fr 2fr; }
    #wochegrid { grid-size: 5 3; grid-rows: 3 1fr 1fr; }
    #weekbar { column-span: 5; height: 3; }
    #weekbar Button { margin-right: 1; min-width: 5; }
    #weektitle { padding: 1 1; width: auto; color: $secondary; text-style: bold; }
    #c_pool { row-span: 2; }
    #t_weeksum { color: $foreground; }
    #journalgrid { grid-size: 3 2; grid-rows: 5 1fr; }
    #t_jnotes { column-span: 2; }
    #jfilter { margin: 0 0 1 0; }
    #jnotescroll, #jlogscroll { height: 1fr; }
    #jnotebar { height: auto; }
    #jtarget { width: 30; }
    #jnote { width: 1fr; }
    #projektegrid { grid-size: 3 2; grid-columns: 34 1fr 1fr; grid-rows: 12 1fr; }
    #t_pages { row-span: 2; }
    #t_projinfo, #c_page { column-span: 2; }
    #projbar { height: 3; }
    #projbar Button { margin-right: 1; min-width: 5; }
    #projinfo { height: 1fr; color: $text-muted; }
    #gitlabgrid { grid-size: 3 1; }
    #claudegrid { grid-size: 4 3; grid-rows: 5 1fr 1fr; }
    #c_queue { column-span: 2; row-span: 2; }
    #c_fromclaude, #c_claudeopen { column-span: 2; }
    #t_gllist { column-span: 2; }
    #glbar { height: auto; }
    #glbar Select { width: 1fr; }
    #glscope { width: 1fr; max-width: 30; }
    #glfilter { width: 1fr; }
    #glbar Button { min-width: 5; }
    #glstatus { height: auto; color: $text-muted; }
    #gllist { height: 1fr; }
    #glform { height: 1fr; }
    #glfdesc { height: 8; }
    #glflabels { height: auto; max-height: 10; }
    #glfrom { color: $warning; height: auto; }
    #glffile { width: 1fr; }
    #pl { height: auto; max-height: 24; }
    Ask, Pick, Help, Panel, Palette, Menu { align: center middle; }
    .dialog { width: 70; height: auto; max-height: 90%; border: round $accent; background: $surface; padding: 1 2; }
    .dialog.wide { width: 100; }
    .dtitle { text-style: bold; margin-bottom: 1; color: $secondary; }
    .sub { text-style: bold; margin-top: 1; color: $secondary; }
    .hint { color: $text-muted; }
    .buttons { height: auto; margin-top: 1; }
    .buttons Button { margin-right: 1; min-width: 6; }
    Button.circle { min-width: 5; width: 5; }
    #steps { height: auto; max-height: 12; }
    Pick OptionList { height: 20; }
    """
    BINDINGS = [
        Binding("q", "quit", "Ende"),
        Binding("a", "add", "＋ Todo"),
        Binding("enter", "panel", "Panel", show=False),
        Binding("space", "progress", "Fortschritt"),
        Binding("x", "done", "erledigt"),
        Binding("d", "date", "Datum"),
        Binding("c", "claude", "→ Claude"),
        Binding("z", "undo", "Rückgängig"),
        Binding("question_mark", "help", "Hilfe"),
        Binding("i", "flag('important')", "wichtig", show=False),
        Binding("u", "flag('urgent')", "dringend", show=False),
        Binding("s", "step", "Schritt", show=False),
        Binding("e", "panel", "bearbeiten", show=False),
        Binding("v", "vim", "vim"),
        Binding("delete", "delete", "löschen", show=False),
        Binding("less_than_sign,H", "shift(-1)", "← Spalte", show=False),
        Binding("greater_than_sign,L", "shift(1)", "Spalte →", show=False),
        Binding("left,h", "column(-1)", show=False),
        Binding("right,l", "column(1)", show=False),
        Binding("r", "reload", "neu laden", show=False),
        Binding("left_square_bracket", "week(-1)", show=False),
        Binding("right_square_bracket", "week(1)", show=False),
        Binding("n", "note", "Notiz", show=False),
        Binding("slash", "slash", "filtern", show=False),
        Binding("ctrl+k", "palette", "Suche"),
        Binding("f", "colors", "Farben", show=False),
        Binding("w", "enqueue", "＋ Warteschlange", show=False),
        Binding("K", "queue_shift(-1)", "früher", show=False),
        Binding("J", "queue_shift(1)", "später", show=False),
    ] + [Binding(str(n + 1), f"tab('{tab}')", show=False) for n, tab in enumerate(TABS)]

    def __init__(self):
        super().__init__()
        self.state = {"todos": [], "files": []}
        self.by_id, self.kids, self.order = {}, {}, {}
        self.undo_ids = []
        self.week_offset = 0
        self.page = None  # selected page in Projekte
        self.last_file = None
        self.seen_version = None
        self.events = []
        self.dirty = set(TABS)  # tabs to redraw when they are shown next
        self.journal_cache = (None, [])  # (version, entries)
        self.gl = {"data": None, "projects": None, "labels": {}, "from_todo": None, "project_ids": None, "files": None}
        self.animation_level = "none"  # no sliding: every key shows its result at once
        # transparency like the terminal (WezTerm's window_background_opacity): the screen is drawn with the
        # terminal's default background; TODO_TUI_OPAQUE=1 paints the theme background instead
        self.opaque = os.environ.get("TODO_TUI_OPAQUE") == "1"
        self.set_class(os.environ.get("TODO_TUI_PLAIN") == "1", "plain")
        if self.opaque:
            self.add_class("opaque")
        else:
            self.ansi_color = True  # keep 'ansi_default' as the terminal default (else Textual turns it into RGB)
        # the chosen colours before the first paint (setting a theme later re-applies all CSS)
        self.choices = theme_lib.choices()
        self.roles = {}
        chosen = theme_lib.current()
        self.theme_stamp = theme_lib.stamp()
        if self.choices:
            self.add_wada_theme(chosen if theme_lib.known(chosen) else DEFAULT_THEME)
            self.theme = chosen if theme_lib.known(chosen) else DEFAULT_THEME
            self.apply_roles(self.theme)
        self.theme_seen = self.theme  # Textual applies it after the start: that is no new choice

    def add_wada_theme(self, name):
        theme, roles = make_theme(name)
        self.register_theme(theme)
        self.roles[theme.name] = roles

    @property
    def today(self):
        return date.today()

    # ── layout
    def compose(self):
        with Tabbed(initial="heute"):
            for tab, name in zip(TABS, TAB_NAMES):
                with TabPane(name, id=tab):
                    if tab == "heute":  # the other tabs are built when they are opened first (faster start)
                        yield View(self.build_heute)
        yield Footer()

    # ── the tabs' contents (built on first use)
    def build_heute(self):
        with Container(id="heutegrid", classes="bento"):
            yield Stat("Überfällig", id="st_overdue")
            yield Stat("Heute fällig", id="st_due")
            yield Stat("In Arbeit", id="st_doing")
            yield Stat("Erledigt heute", id="st_donetoday")
            yield Column("Zu tun", "today", id="c_today")
            with Tile("Termine", id="t_termine"):
                yield Static("", id="termine")
            yield Column("Erledigt heute", "donetoday", add=False, id="c_donetoday")

    def build_kanban(self):
        with Container(id="kanbangrid", classes="bento"):
            for key, title, _, _ in KANBAN:
                yield Column(title, key, add=key == "open", id=f"c_{key}")

    def build_matrix(self):
        with Container(id="matrixgrid", classes="bento"):
            for key, title, _, _ in MATRIX:
                yield Column(title, key, id=f"c_{key}")

    def build_woche(self):
        with Container(id="wochegrid", classes="bento"):
            with Horizontal(id="weekbar"):
                yield Button("‹", id="wprev", tooltip="Woche zurück ( [ )")
                yield Button("heute", id="wnow")
                yield Button("›", id="wnext", tooltip="Woche vor ( ] )")
                yield Static("", id="weektitle")
            yield Column("Pool (ohne Datum)", "pool", id="c_pool")
            for n in range(7):
                yield Column(WEEKDAYS[n], f"day{n}", id=f"c_day{n}")
            with Tile("Woche", id="t_weeksum"):
                yield Static("", id="weeksum")

    def build_journal(self):
        with Container(id="journalgrid", classes="bento"):
            yield Stat("Notizen, 30 Tage", id="st_notes")
            yield Stat("Erledigt diese Woche", id="st_doneweek")
            yield Stat("Erledigt, 30 Tage", id="st_done30")
            with Tile("Notizen", id="t_jnotes"):
                yield Input(placeholder="filtern: Seite oder Wörter ( / )", id="jfilter")
                with VerticalScroll(id="jnotescroll"):
                    yield Static(id="jnotetext")
                with Horizontal(id="jnotebar"):
                    yield Select([(tm.DIARY, tm.DIARY)], value=tm.DIARY, id="jtarget", allow_blank=False)
                    yield Input(placeholder="Notiz (Enter speichert, n)", id="jnote")
            with Tile("Log: erledigt", id="t_jlog"):
                with VerticalScroll(id="jlogscroll"):
                    yield Static(id="jlogtext")

    def build_projekte(self):
        with Container(id="projektegrid", classes="bento"):
            with Tile("Seiten", id="t_pages"):
                yield OptionList(id="pagelist")
            with Tile("Steckbrief", id="t_projinfo"):
                with Horizontal(id="projbar"):
                    yield Button("▶ Claude-Aufträge", id="pclaude", tooltip="eine Claude-Sitzung für alle offenen -> Claude:-Todos der Seite")
                    yield Button("▶ Claude", id="pchat", tooltip="freie Claude-Sitzung im Workspace mit dem Briefing")
                    yield Button("in vim", id="pvim")
                yield Static("", id="projinfo")
            yield Column("Todos", "page", id="c_page")

    def build_claude(self):
        with Container(id="claudegrid", classes="bento"):
            yield Stat("Wartend", id="st_queued")
            yield Stat("Läuft", id="st_running")
            yield Stat("Von Claude, offen", id="st_questions")
            yield Stat("Erledigt heute", id="st_claudedone")
            yield Column("Claude-Warteschlangen", "queue", add=False, id="c_queue", buttons=(
                ("▶ starten", "q_start", "eine Claude-Sitzung für die Warteschlange der markierten Seite"),
                ("↑", "q_up_bar", "früher (K)"), ("↓", "q_down_bar", "später (J)")))
            yield Column("Von Claude", "fromclaude", add=False, id="c_fromclaude")
            yield Column("Weitere Claude-Aufträge (w reiht ein)", "claudeopen", add=False, id="c_claudeopen")

    def build_gitlab(self):
        with Container(id="gitlabgrid", classes="bento"):
            with Tile("Issues und Merge Requests", id="t_gllist"):
                with Horizontal(id="glbar"):
                    yield Select([(label, key) for key, label in GL_SCOPES], value="assigned", allow_blank=False, id="glscope")
                    yield Select([("Issues + MRs", "all"), ("nur Issues", "issue"), ("nur MRs", "mr")], value="all",
                                 allow_blank=False, id="glkind")
                    yield Select([("alle Projekte", "*")], value="*", allow_blank=False, id="glproject")
                    yield Input(placeholder="filtern … ( / )", id="glfilter")
                    yield Button("↻", id="glreload", tooltip="neu von GitLab laden")
                    yield Button("ausgeblendet", id="glhidden", tooltip="ausgeblendete Projekte wieder zeigen")
                yield Static("lade GitLab …", id="glstatus")
                yield OptionList(id="gllist")
            with Tile("Neues Issue", id="t_glform"):
                with VerticalScroll(id="glform"):
                    yield Static("", id="glfrom")
                    yield Select([], id="glfproject", prompt="Projekte laden … (dauert beim ersten Mal)")
                    yield Input(placeholder="Titel", id="glftitle")
                    yield TextArea(id="glfdesc", placeholder="Beschreibung (Markdown)")
                    yield Static("Labels", classes="sub")
                    yield SelectionList(id="glflabels")
                    yield Checkbox("mir zuweisen", True, id="glfassign")
                    with Horizontal(classes="buttons"):
                        yield Checkbox("auch als Todo in", True, id="glftodo")
                        yield Select([], id="glffile", prompt="Seite")
                    with Horizontal(classes="buttons"):
                        yield Button("Issue anlegen", variant="primary", id="glcreate", tooltip="legt das Issue sofort in GitLab an")
                        yield Button("Verknüpfung lösen", id="glunlink")

    def on_mount(self):
        self.watch(self, "theme", self.theme_changed, init=False)
        self.call_after_refresh(self.add_all_themes)
        self.reload_state()
        self.set_interval(2, self.poll)
        self.load_events()
        self.query_one("#c_today").list.focus()

    # ── colour themes
    def add_all_themes(self):
        """The other combinations (for f, Strg+K and Strg+P): after the first paint."""
        for choice in self.choices:
            if choice["name"] not in self.roles:
                self.add_wada_theme(choice["name"])
    def apply_roles(self, name):
        global RED, IVORY, CITRINE, GREEN
        roles = self.roles.get(name)
        if roles:
            RED, IVORY, CITRINE, GREEN = roles["error"], roles["text"], roles["accent"], roles["done"]

    def theme_changed(self, name):
        """A new theme (Farben … or Strg+P): recolour the lists too, and remember it."""
        if name == self.theme_seen:
            return
        self.theme_seen = name
        self.apply_roles(name)
        if theme_lib.known(name) and theme_lib.current() != name:
            self.share_theme(name)
        for todo_list in self.query(TodoList):
            todo_list.signature = None  # labels carry their colours: draw them again
        self.dirty = set(TABS)
        self.render_tab()

    @work(thread=True, exclusive=True, group="theme")
    def share_theme(self, name):
        """The choice for everything else: board, popup, tmux, vim, WezTerm."""
        try:
            theme_lib.choose(name)
        except (OSError, ValueError) as exc:
            self.call_from_thread(self.notify, f"Theme nicht gespeichert: {exc}", severity="error")
            return
        self.theme_stamp = theme_lib.stamp()

    def follow_theme(self):
        """Chosen elsewhere (the board): take it over."""
        stamp = theme_lib.stamp()
        if stamp != getattr(self, "theme_stamp", stamp):
            self.theme_stamp = stamp
            name = theme_lib.current()
            if name != self.theme and name in self.available_themes:
                self.theme = name

    def action_colors(self):
        if not self.choices:
            self.notify("wada_colors.json fehlt", severity="error")
            return
        current = self.theme

        def done(name):
            if name:
                self.theme = name
                label = next((c["label"] for c in self.choices if c["name"] == name), name)
                self.notify(f"Farben: {label}", timeout=3)
        options = [(swatch(c) + Text("  ✓" if c["name"] == current else "", style="bold"), c["name"])
                   for c in self.choices]
        self.push_screen(Pick("Farben: Phosphor oder Wada-Sanzo-Kombination  ·  tippen filtert, z. B. 262, citrine, phosphor",
                              options, start=current), done)

    # ── data
    def reload_state(self):
        try:
            model.auto_archive()
        except Exception:  # noqa: BLE001 - archiving is a side job, never block the view
            pass
        self.seen_version = model.version()
        self.state = model.state()
        self.order = {f: n for n, f in enumerate(self.state["files"])}
        self.by_id = {t["id"]: t for t in self.state["todos"]}
        self.kids = {}
        for t in self.state["todos"]:
            if t["parent"] in self.by_id:
                self.kids.setdefault(t["parent"], []).append(t)
        self.render_views()
        for screen in self.screen_stack:
            if isinstance(screen, Panel):
                screen.fill()

    def poll(self):
        self.follow_theme()
        if model.version() != self.seen_version:
            self.reload_state()
        elif self.query_one(TabbedContent).active == "claude":  # sessions start / end without a wiki change
            self.polls = getattr(self, "polls", 0) + 1
            if self.polls % 3 == 0:
                self.mark_claude_dirty()

    @work(thread=True, exclusive=True, group="events")
    def load_events(self):
        try:
            events = model.events_today()
        except Exception:  # noqa: BLE001 - no calendar configured / offline
            events = []
        self.call_from_thread(self.show_events, events)

    def show_events(self, events):
        self.events = events
        self.query_one("#termine", Static).update("\n".join(events) if events else Text("keine Termine", style="dim"))

    # ── rendering
    def label(self, t, depth=0, show_file=True):
        today = self.today.isoformat()
        text = Text("  " * depth)
        if depth:
            text.append("└ ", style="dim")
        text.append(CIRCLES[t["progress"]] + " ", style=f"{GREEN}" if t["done"] else f"{CITRINE}" if t["progress"] else "")
        if t["important"]:
            text.append("* ", style=f"bold {CITRINE}")
        if t["urgent"]:
            text.append("! ", style=f"bold {RED}")
        if t["delegated"]:
            text.append("→ ", style=f"bold {IVORY}")
        text.append(t["body"], style="dim strike" if t["done"] else "")
        kids = self.kids.get(t["id"], [])
        if kids:
            text.append(f"  ▸{sum(k['done'] for k in kids)}/{len(kids)}", style="dim")
        if t["date"] and not t["done"]:
            style = f"bold {RED}" if t["date"] < today else f"bold {CITRINE}" if t["date"] == today else f"{IVORY}"
            text.append(f"  {day_text(t['date'], self.today)}", style=style)
        if show_file:
            text.append(f"  {t['file']}", style="dim italic")
        return text

    def tree(self, todos, show_file=True, steps=True):
        """Todos plus their steps right below them (steps that are cards of their own are left out)."""
        out = []

        def add(t, depth):
            out.append((t, self.label(t, depth, show_file)))
            if steps:
                for k in self.kids.get(t["id"], []):
                    add(k, depth + 1)
        for t in todos:
            add(t, 0)
        return out

    def cards(self, include_done=True):
        """Todos shown as cards: steps only if they have a date of their own (else they live on the parent)."""
        return [t for t in self.state["todos"] if (include_done or not t["done"])
                and not (t["parent"] in self.by_id and not t["date"])]

    def render_views(self):
        """The data changed: redraw the visible tab now, the others when they are shown."""
        self.dirty = set(TABS)
        self.render_tab()

    def built(self, tab):
        return bool(self.query_one(f"TabPane#{tab}").query(View))

    async def ensure_tab(self, tab):
        if not self.built(tab):
            await self.query_one(f"TabPane#{tab}").mount(View(getattr(self, f"build_{tab}")))

    def render_tab(self, tab=None):
        tab = tab or self.query_one(TabbedContent).active
        if tab in self.dirty and self.built(tab):
            self.dirty.discard(tab)
            getattr(self, f"render_{tab}")()

    def render_heute(self):
        today = self.today.isoformat()
        open_ = [t for t in self.cards() if not t["done"]]
        srt = lambda ts: sort_todos(ts, self.order)  # noqa: E731
        overdue = sorted([t for t in open_ if t["date"] and t["date"] < today], key=lambda t: t["date"])
        due = srt([t for t in open_ if t["date"] == today])
        doing = srt([t for t in open_ if t["progress"] > 0 and not (t["date"] and t["date"] <= today)])
        urgent = srt([t for t in open_ if t["urgent"] and not t["date"] and t["progress"] == 0])
        entries = []
        for title, group, style in (("Überfällig", overdue, f"bold {RED}"), ("Heute", due, f"bold {CITRINE}"),
                                    ("In Arbeit", doing, "bold"), ("! Dringend, ohne Datum", urgent, "bold")):
            if group:
                entries.append((None, Text(f"{title} ({len(group)})", style=style)))
                entries += self.tree(group)
        if not entries:
            entries = [(None, Text("nichts für heute geplant", style="dim"))]
        self.query_one("#c_today").set_title(f"Zu tun ({len(overdue) + len(due) + len(doing) + len(urgent)})")
        self.query_one("#st_overdue", Stat).show(len(overdue), "", RED if overdue else GREEN)
        self.query_one("#st_due", Stat).show(len(due), "", CITRINE)
        self.query_one("#st_doing", Stat).show(len(doing), f"+ {len(urgent)} dringend ohne Datum" if urgent else "", IVORY)
        self.query_one("#c_today").list.show(entries)
        done_today = sorted([t for t in self.state["todos"] if t["done"] and (t["done_at"] or "").startswith(today)],
                            key=lambda t: t["done_at"])
        self.query_one("#c_donetoday").set_title(f"Erledigt heute ({len(done_today)})")
        self.query_one("#st_donetoday", Stat).show(len(done_today), "", GREEN)
        self.query_one("#c_donetoday").list.show(self.tree(done_today, steps=False))

    def render_kanban(self):
        cards = self.cards()
        week_end = (self.today + timedelta(days=6 - self.today.weekday())).isoformat()
        for key, title, test, _ in KANBAN:
            todos = sort_todos([t for t in cards if test(t)], self.order)
            if key == "done":
                todos.sort(key=lambda t: t["done_at"] or "", reverse=True)
            col = self.query_one(f"#c_{key}")
            col.set_title(f"{title} ({len(todos)})")
            if key == "open":  # first what is marked or due this week, then the rest
                main = [t for t in todos if t["urgent"] or t["important"] or (t["date"] and t["date"] <= week_end)]
                rest = [t for t in todos if t not in main]
                entries = self.tree(main) + ([(None, Text(f"weitere ({len(rest)})", style="dim"))] + self.tree(rest) if rest else [])
            else:
                entries = self.tree(todos[:200])
            col.list.show(entries)

    def render_matrix(self):
        open_ = [t for t in self.cards() if not t["done"]]
        for key, title, important, urgent in MATRIX:
            todos = sort_todos([t for t in open_ if t["important"] == important and t["urgent"] == urgent], self.order)
            col = self.query_one(f"#c_{key}")
            col.set_title(f"{title} ({len(todos)})")
            col.list.show(self.tree(todos))

    def render_woche(self):
        today = self.today.isoformat()
        cards = self.cards()
        open_ = [t for t in cards if not t["done"]]
        srt = lambda ts: sort_todos(ts, self.order)  # noqa: E731
        monday = self.today - timedelta(days=self.today.weekday()) + timedelta(weeks=self.week_offset)
        sunday = monday + timedelta(days=6)
        self.query_one("#weektitle", Static).update(
            f"KW {monday.isocalendar()[1]} · {monday:%d.%m.} – {sunday:%d.%m.%Y}")
        pool = srt([t for t in open_ if not t["date"]])
        self.query_one("#c_pool").set_title(f"Pool ({len(pool)})")
        self.query_one("#c_pool").list.show(self.tree(pool, steps=False))
        for n in range(7):
            day = (monday + timedelta(days=n)).isoformat()
            todos = srt([t for t in cards if t["date"] == day])
            if day == today:
                todos = srt([t for t in open_ if t["date"] and t["date"] < today]) + todos
            col = self.query_one(f"#c_day{n}")
            col.set_title(("● " if day == today else "") + f"{WEEKDAYS[n]} {day[8:10]}.{day[5:7]}. ({len(todos)})")
            col.list.show(self.tree(todos, steps=False))
        first, last = monday.isoformat(), sunday.isoformat()
        planned = [t for t in open_ if t["date"] and first <= t["date"] <= last]
        done_week = [t for t in self.state["todos"] if t["done"] and t["done_at"] and first <= t["done_at"][:10] <= last]
        overdue = [t for t in open_ if t["date"] and t["date"] < today]
        summary = Text()
        summary.append(f"{len(planned)}", style=f"bold {CITRINE}")
        summary.append(" offen geplant\n")
        summary.append(f"{len(done_week)}", style=f"bold {GREEN}")
        summary.append(" erledigt\n")
        summary.append(f"{len(overdue)}", style=f"bold {RED if overdue else GREEN}")
        summary.append(" überfällig\n")
        summary.append(f"{len(pool)}", style=f"bold {IVORY}")
        summary.append(" im Pool")
        self.query_one("#t_weeksum").border_title = f"KW {monday.isocalendar()[1]}"
        self.query_one("#weeksum", Static).update(summary)

    def render_claude(self):
        today = self.today.isoformat()
        todos = self.state["todos"]
        project_pages = {p["page"]: p["name"] for p in projects.projects() if p["exists"]}
        pages = [f for f in self.state["files"] if any(in_queue(t) and t["file"] == f for t in todos)]
        self.queue_running = {}
        for page in pages:
            try:
                self.queue_running[page] = bool(projects.queue_session(page))
            except Exception:  # noqa: BLE001 - no tmux
                self.queue_running[page] = False
        entries, waiting = [], 0
        for page in pages:
            queued = sorted([t for t in todos if in_queue(t) and t["file"] == page and not t["done"]], key=lambda t: t["line"])
            done = [t for t in todos if in_queue(t) and t["file"] == page and t["done"]]
            waiting += len(queued)
            name = project_pages.get(page, page)
            head = Text(f"{name if name == page else f'{name} · {page}'}  ", style=f"bold {IVORY}")
            head.append("● läuft" if self.queue_running[page] else "○ wartet", style=f"bold {GREEN}" if self.queue_running[page] else "dim")
            head.append(f"  {len(queued)} offen" + (f", {len(done)} erledigt" if done else ""), style="dim")
            entries.append((None, head))
            for n, t in enumerate(queued, 1):
                for item, label in self.tree([t], show_file=False):
                    if item is t:
                        label = Text(f"{n:>2}. ", style=f"bold {CITRINE}") + label
                    entries.append((item, label))
            entries += self.tree(sorted(done, key=lambda t: t["done_at"] or "", reverse=True)[:3], show_file=False, steps=False)
        if not entries:
            entries = [(None, Text("keine Warteschlange: w (oder ＋ Warteschlange im Panel) reiht ein Todo ein", style="dim"))]
        self.query_one("#c_queue").set_title(f"Claude-Warteschlangen ({waiting})")
        self.query_one("#c_queue").list.show(entries)
        questions = sort_todos([t for t in todos if t["section"] == "Von Claude" and not t["done"] and not t["parent"]], self.order)
        self.query_one("#c_fromclaude").set_title(f"Von Claude: Fragen und Notizen an dich ({len(questions)})")
        self.query_one("#c_fromclaude").list.show(self.tree(questions) or [(None, Text("nichts offen", style="dim"))])
        others = sort_todos([t for t in todos if is_claude_task(t) and not t["done"] and not t["parent"] and not in_queue(t)], self.order)
        self.query_one("#c_claudeopen").set_title(f"Weitere Claude-Aufträge ({len(others)})  ·  w reiht ein")
        self.query_one("#c_claudeopen").list.show(self.tree(others) or [(None, Text("keine", style="dim"))])
        done_today = [t for t in todos if is_claude_task(t) and t["done"] and (t["done_at"] or "").startswith(today)]
        running = sum(self.queue_running.values())
        self.query_one("#st_queued", Stat).show(waiting, f"in {len(pages)} Projekten" if len(pages) > 1 else "", CITRINE)
        self.query_one("#st_running", Stat).show(running, "Sitzungen", GREEN if running else IVORY)
        self.query_one("#st_questions", Stat).show(len(questions), "", CITRINE if questions else GREEN)
        self.query_one("#st_claudedone", Stat).show(len(done_today), "", GREEN)

    def action_enqueue(self):
        t = self.current()
        if t:
            self.enqueue(t)

    def enqueue(self, t):
        """'＋ Warteschlange': mark it '-> Claude:', move it to the end of its page's queue, then tell the running
        session, or start one (Claude shows its plan first and waits for your OK)."""
        if t["done"] or t["parent"]:
            self.notify("nur offene Todos ohne Eltern-Todo", severity="warning")
            return
        if in_queue(t):
            self.notify("steht schon in der Warteschlange", timeout=3)
            return

        async def go(ok):
            if not ok:
                return
            new_ref = await self.write("Warteschlange", lambda: model.move_to_section(projects.to_claude(ref(t)), QUEUE))
            if isinstance(new_ref, dict):
                self.queue_notify(new_ref)
        self.push_screen(Ask(f"„{t['body']}“ in die Claude-Warteschlange von {t['file']}?", text=False,
                             hint="läuft dort schon eine Sitzung, bekommt sie den Auftrag; sonst startet Claude "
                                  "(zeigt erst den Plan und wartet auf dein OK)"), go)

    @work(thread=True, group="claude")
    def queue_notify(self, new_ref):
        page = new_ref["file"]
        try:
            pane = projects.queue_session(page)
            if pane:
                body = tm.split_date(tm.parse_markers(new_ref["text"]).body, date.today())[1]
                projects._tmux("send-keys", "-t", pane, "-l",
                               f"Neu in der Warteschlange: {body.removeprefix(projects.CLAUDE_TASK).strip()}")
                projects._tmux("send-keys", "-t", pane, "Enter")
                message = "an die laufende Sitzung geschickt"
            else:
                message = "Claude startet " + projects.queue_start(page)["where"]
        except Exception as exc:  # noqa: BLE001 - no workspace, no tmux …
            message = f"eingereiht, Claude startet nicht: {exc}"
        self.call_from_thread(self.notify, f"Warteschlange {page}: {message}", timeout=6)
        self.call_from_thread(self.mark_claude_dirty)

    def mark_claude_dirty(self):
        self.dirty.add("claude")
        self.render_tab()

    async def queue_shift(self, t, step):
        if not in_queue(t):
            return
        moved = await self.write("Reihenfolge", lambda: model.shift_todo(ref(t), step))
        if moved is False or moved is None:
            self.notify("steht schon " + ("vorn" if step < 0 else "hinten"), timeout=2)
            return
        col = self.current_column()
        if col is not None:  # keep the moved task highlighted
            for todo in self.state["todos"]:
                if todo["file"] == t["file"] and todo["text"] == t["text"]:
                    col.list.select_todo(todo)

    async def action_queue_shift(self, step):
        t = self.current()
        if t:
            await self.queue_shift(t, step)

    @on(Button.Pressed, "#q_up_bar")
    async def queue_up_bar(self):
        await self.action_queue_shift(-1)

    @on(Button.Pressed, "#q_down_bar")
    async def queue_down_bar(self):
        await self.action_queue_shift(1)

    @on(Button.Pressed, "#q_start")
    def queue_start_pressed(self):
        t = self.query_one("#c_queue").list.current_todo
        if not t:
            self.notify("erst einen Auftrag der Warteschlange markieren", severity="warning")
            return
        page = t["file"]
        if getattr(self, "queue_running", {}).get(page):
            self.notify(f"die Warteschlange von {page} läuft schon", timeout=3)
            return

        def go(ok):
            if ok:
                self.start_queue(page)
        self.push_screen(Ask(f"Claude-Warteschlange von {page} starten?", text=False,
                             hint="eine Claude-Sitzung für alle offenen Aufträge; Claude zeigt erst den Plan und wartet auf dein OK"), go)

    @work(thread=True, group="claude")
    def start_queue(self, page):
        try:
            started = projects.queue_start(page)
            message, severity = f"Warteschlange {page}: Claude läuft {started['where']}", "information"
        except Exception as exc:  # noqa: BLE001
            prompt = projects.queue_prompt(page, projects.page_path(page))
            self.call_from_thread(copy_text, self, prompt)
            message, severity = f"Warteschlange startet nicht: {exc}. Auftrag ist in der Zwischenablage.", "warning"
        self.call_from_thread(self.notify, message, severity=severity, timeout=8)
        self.call_from_thread(self.mark_claude_dirty)

    def render_projekte(self):
        self.render_pages()

    # ── Journal: notes per day (newest first) and the log of finished todos
    def render_journal(self):
        target = self.query_one("#jtarget", Select)
        choices = [tm.DIARY] + self.state["files"]
        if getattr(self, "jchoices", None) != choices:
            keep = target.value if target.value in choices else tm.DIARY
            self.jchoices = choices
            target.set_options([(c, c) for c in choices])
            target.value = keep
        version = self.seen_version
        if self.journal_cache[0] != version:
            self.journal_cache = (version, model.journal(self.today, limit=400))
        words = self.query_one("#jfilter", Input).value.lower().split()

        def hit(*parts):
            low = " ".join(parts).lower()
            return all(w in low for w in words)
        notes = [e for e in self.journal_cache[1] if hit(e["source"], e["heading"], *e["lines"])][:120]
        text, last = Text(), None
        for e in notes:
            if e["date"] != last:
                last = e["date"]
                day = date.fromisoformat(last)
                text.append(f"\n{WEEKDAYS[day.weekday()]} {day:%d.%m.%Y}" + ("  · heute" if day == self.today else "") + "\n",
                            style=f"bold {CITRINE}")
            text.append(f"  {e['source']}", style=f"bold {IVORY}")
            if e["heading"]:
                text.append(f" · {e['heading']}", style="dim")
            text.append("\n")
            for line in e["lines"]:
                text.append(f"    {line}\n")
        self.query_one("#t_jnotes").border_title = f"Notizen ({len(notes)}{' gefiltert' if words else ''})"
        month_ago = (self.today - timedelta(days=30)).isoformat()
        self.query_one("#st_notes", Stat).show(sum(1 for e in self.journal_cache[1] if e["date"] >= month_ago), "Einträge", CITRINE)
        self.query_one("#jnotetext", Static).update(text if notes else Text("keine Notizen", style="dim"))

        since = (self.today - timedelta(days=30)).isoformat()
        log = [(t["done_at"][:10], t["done_at"][11:16], t["body"], t["file"]) for t in self.state["todos"]
               if t["done"] and t["done_at"] and t["done_at"][:10] >= since]
        try:
            history = model.history_stats(self.today)["items"]
        except Exception:  # noqa: BLE001 - no history yet
            history = []
        log += [(i["date"], i["time"] or "", i["text"], i["project"]) for i in history if i["date"] >= since]
        log = [item for item in log if hit(item[2], item[3])]
        log.sort(key=lambda i: (i[0], i[1]), reverse=True)
        text, last = Text(), None
        for day_iso, time_, body, page in log:
            if day_iso != last:
                last = day_iso
                day = date.fromisoformat(day_iso)
                n = sum(1 for i in log if i[0] == day_iso)
                text.append(f"\n{WEEKDAYS[day.weekday()]} {day:%d.%m.}  {n} erledigt\n", style=f"bold {GREEN}")
            text.append(f"  {time_:5s} ", style="dim")
            text.append(body)
            text.append(f"  {page}\n", style="dim italic")
        self.query_one("#t_jlog").border_title = f"Log: erledigt, 30 Tage ({len(log)})"
        week_start = (self.today - timedelta(days=self.today.weekday())).isoformat()
        self.query_one("#st_doneweek", Stat).show(sum(1 for i in log if i[0] >= week_start), "", GREEN)
        self.query_one("#st_done30", Stat).show(len(log), "", IVORY)
        self.query_one("#jlogtext", Static).update(text if log else Text("nichts erledigt", style="dim"))

    @on(Input.Changed, "#jfilter")
    def journal_filter(self):
        self.dirty.add("journal")
        self.render_tab("journal")

    @on(Input.Submitted, "#jnote")
    async def journal_note(self, event):
        text = event.value.strip()
        if not text:
            return
        target = self.query_one("#jtarget", Select).value
        if await self.write("Notiz", lambda: model.add_note(target, text)):
            event.input.value = ""

    def action_note(self):
        self.want_note = True
        if self.query_one(TabbedContent).active != "journal":
            self.action_tab("journal")
        else:
            self._focus_tab("journal")

    def action_slash(self):
        tab = self.query_one(TabbedContent).active
        if tab == "journal":
            self.query_one("#jfilter").focus()
        elif tab == "gitlab":
            self.query_one("#glfilter").focus()
        else:
            self.action_palette()

    # ── Strg+K: search everything, or create from the typed text
    def action_palette(self):
        def run(action):
            if action:
                result = action()
                if hasattr(result, "__await__"):
                    self.run_worker(result)
        self.push_screen(Palette(self.palette_items), run)

    def palette_items(self, query):
        words = query.lower().split()

        def match(text):
            return all(w in text.lower() for w in words)
        out = [("gehe zu", name, lambda tab=tab: self.action_tab(tab)) for tab, name in zip(TABS, TAB_NAMES) if match(name)]
        if match("farben theme farbschema wada phosphor"):
            out.append(("Farben", "Farbkombination wählen …", self.action_colors))
        if words and self.choices:
            for choice in self.choices:
                label = swatch(choice)
                if match(f"farben theme {label.plain}"):
                    out.append(("Farben", label, lambda name=choice["name"]: setattr(self, "theme", name)))
        project_pages = {p["page"]: p["name"] for p in projects.projects() if p["exists"]}
        for f in self.state["files"]:
            name = project_pages.get(f, f)
            if words and match(f"projekt seite {name} {f}"):
                out.append(("Projekt" if f in project_pages else "Seite", f if name == f else f"{name} · {f}",
                            lambda f=f: self.open_page(f)))
        if not words:
            return out
        todos = sort_todos([t for t in self.state["todos"] if not t["done"] and match(t["body"] + " " + t["file"])],
                           self.order)[:10]
        out += [(t["file"], t["body"], lambda t=t: self.push_screen(Panel(t["id"]))) for t in todos]
        todo_lines = {(t["file"], t["line"]) for t in self.state["todos"]}
        try:
            hits = [h for h in model.search(query, limit=60) if (h["file"], h["line"]) not in todo_lines][:12]
        except OSError:
            hits = []
        for h in hits:
            path = os.path.join(tm.th.VIMWIKI_DIR, h["file"] + ".wiki")
            out.append((f"{h['file']}:{h['line'] + 1}", h["text"], lambda path=path, line=h["line"]: self.open_path(path, line)))
        file = self.last_file or (self.state["files"] or [None])[0]
        if file:
            out.append(("neu", f"Todo in {file}: {query}", lambda: self.write("neues Todo", lambda: model.add_todo(file, query))))
        out.append(("neu", f"Notiz in {tm.DIARY}: {query}", lambda: self.write("Notiz", lambda: model.add_note(tm.DIARY, query))))
        return out[:40]

    def open_page(self, page):
        self.page = page
        self.dirty.add("projekte")
        if self.query_one(TabbedContent).active == "projekte":
            self.render_tab("projekte")
        else:
            self.action_tab("projekte")

    def open_path(self, path, line=0):
        """vim at that line: inside tmux as a popup over the board (the app keeps running), else full screen."""
        editor = [os.environ.get("EDITOR", "vim"), f"+{line + 1}", path]
        if os.environ.get("TMUX") and shutil.which("tmux"):
            self.vim_popup(path, editor)
            return
        with self.suspend():
            subprocess.run(editor, check=False)
        self.reload_state()

    @work(thread=True, group="vim")
    def vim_popup(self, path, editor):
        title = f" {os.path.basename(path)} ".replace("#", "##")  # '#' would be a tmux format
        command = ["tmux", "display-popup", "-E", "-w", "85%", "-h", "85%", "-b", "rounded",
                   "-S", f"fg={CITRINE}", "-T", title, "-d", os.path.dirname(path), "--", *editor]
        try:
            result = subprocess.run(command, check=False, capture_output=True, text=True)
        except OSError as exc:
            result = None
            error = str(exc)
        else:
            error = result.stderr.strip()
        if result is None or (result.returncode != 0 and error):
            self.call_from_thread(self.notify, f"tmux-Popup ging nicht ({error}); vim im ganzen Fenster", severity="warning")
            self.call_from_thread(self.open_fullscreen, editor)
            return
        self.call_from_thread(self.reload_state)

    def open_fullscreen(self, editor):
        with self.suspend():
            subprocess.run(editor, check=False)
        self.reload_state()

    # ── GitLab: your open issues / MRs, ＋ Todo, and a form to create an issue
    def render_gitlab(self):
        g = self.gl
        if g["data"] is None:
            self.load_gitlab()
            return
        if g["projects"] is None:
            g["projects"] = []
            self.load_gitlab_projects()
        files = self.state["files"]
        if g["files"] != files:
            g["files"] = files
            pick = self.query_one("#glffile", Select)
            keep = pick.value if pick.value in files else (self.last_file if self.last_file in files else files[0] if files else Select.BLANK)
            pick.set_options([(f, f) for f in files])
            pick.value = keep
        data = g["data"]
        items = data.get("items", [])
        project_ids = sorted({i["project"] for i in items})
        pick = self.query_one("#glproject", Select)
        if g["project_ids"] != project_ids:
            g["project_ids"] = project_ids
            keep = pick.value if pick.value in project_ids else "*"
            pick.set_options([("alle Projekte", "*")] + [("/".join(p.split("/")[-2:]), p) for p in project_ids])
            pick.value = keep
        kind = self.query_one("#glkind", Select).value
        project = pick.value
        words = self.query_one("#glfilter", Input).value.lower().split()
        shown = [i for i in items if (kind == "all" or i["kind"] == kind) and (project == "*" or i["project"] == project)
                 and all(w in (i["title"] + " " + i["ref"] + " " + " ".join(i["labels"])).lower() for w in words)]
        linked = {url for t in self.state["todos"] for url in t["links"]}
        rows, self.gl_rows = [], []
        for proj in sorted({i["project"] for i in shown}):
            group = [i for i in shown if i["project"] == proj]
            head = Text(f"{'/'.join(proj.split('/')[-2:])}  {len(group)}", style="bold")
            head.append(f"   {'/'.join(proj.split('/')[:-2])}", style="dim")
            rows.append(Option(head, disabled=True))
            self.gl_rows.append(None)
            for i in group:
                row = Text()
                row.append(" MR  " if i["kind"] == "mr" else "Issue", style=f"bold {RED}" if i["kind"] == "mr" else f"bold {IVORY}")
                row.append(f" {i['title']}")
                row.append(f"  {i['short']} · {i['why']}" + (f" · {day_text(i['updated'], self.today)}" if i.get("updated") else ""),
                           style="dim")
                if i["labels"]:
                    row.append("  " + " ".join(f"[{l}]" for l in i["labels"]), style=f"{CITRINE}")
                if i["url"] in linked:
                    row.append("  ✓ Todo", style=f"{GREEN}")
                row.no_wrap, row.overflow = True, "ellipsis"
                rows.append(Option(row))
                self.gl_rows.append(i)
        gl_list = self.query_one("#gllist", OptionList)
        old = gl_list.highlighted
        gl_list.set_options(rows)
        if rows:
            gl_list.highlighted = next((n for n in range(old or 0, len(rows)) if self.gl_rows[n]),
                                       next((n for n, i in enumerate(self.gl_rows) if i), None))
        status = Text()
        if data.get("error"):
            status.append(data["error"], style=f"bold {RED}")
        else:
            status.append(f"{len(shown)} von {len(items)}" + (f" · {data['user']}" if data.get("user") else ""))
            if data.get("hidden"):
                status.append(f" · {len(data['hidden'])} Projekte ausgeblendet ({data.get('hidden_count', 0)} Einträge)", style="dim")
        self.query_one("#glstatus", Static).update(status)
        self.query_one("#glhidden").display = bool(data.get("hidden"))
        self.query_one("#glunlink").display = bool(g["from_todo"])
        self.query_one("#glftodo").display = self.query_one("#glffile").display = not g["from_todo"]
        self.query_one("#glfrom", Static).update(
            f"aus Todo in {g['from_todo']['file']}: der Link wird ans Todo angehängt" if g["from_todo"] else "")

    @work(thread=True, exclusive=True, group="gitlab")
    def load_gitlab(self, fresh=False):
        self.call_from_thread(self.query_one("#glstatus", Static).update, "lade GitLab …")
        scope = self.query_one("#glscope", Select).value
        try:
            data = model.gitlab_list(scope, fresh=fresh)
        except Exception as exc:  # noqa: BLE001 - offline, bad config …
            data = {"error": str(exc), "items": []}
        self.call_from_thread(self.gitlab_loaded, data)

    def gitlab_loaded(self, data):
        self.gl["data"] = data
        self.dirty.add("gitlab")
        self.render_tab()

    @work(thread=True, exclusive=True, group="gitlab-projects")
    def load_gitlab_projects(self):
        try:
            found, error = model.gitlab_projects(), None
        except Exception as exc:  # noqa: BLE001
            found, error = [], str(exc)
        self.call_from_thread(self.gitlab_projects_loaded, found, error)

    def gitlab_projects_loaded(self, found, error):
        self.gl["projects"] = found
        pick = self.query_one("#glfproject", Select)
        if error:
            pick.prompt = f"Projekte: {error}"[:80]
            return
        pick.set_options([(p["path"], p["id"]) for p in found])
        pick.prompt = "Projekt wählen"
        preferred = next((p["id"] for p in found if p["path"].startswith(model.config()["gitlab_group"])), None)
        if preferred is not None:
            pick.value = preferred

    @on(Select.Changed, "#glfproject")
    def gitlab_project_chosen(self, event):
        if event.value is not Select.BLANK:
            self.load_labels(event.value)

    @work(thread=True, exclusive=True, group="gitlab-labels")
    def load_labels(self, project_id):
        labels = self.gl["labels"].get(project_id)
        if labels is None:
            try:
                labels = model.gitlab_labels(project_id)
            except Exception:  # noqa: BLE001
                labels = []
            self.gl["labels"][project_id] = labels
        self.call_from_thread(self.show_labels, labels)

    def show_labels(self, labels):
        box = self.query_one("#glflabels", SelectionList)
        box.clear_options()
        box.add_options([(l["name"], l["name"]) for l in labels])

    @on(Select.Changed, "#glscope")
    def gitlab_scope(self):
        if self.gl["data"] is not None:
            self.gl["data"] = None
            self.load_gitlab()

    @on(Select.Changed, "#glkind")
    @on(Select.Changed, "#glproject")
    @on(Input.Changed, "#glfilter")
    def gitlab_filter(self):
        if self.gl["data"] is not None:
            self.dirty.add("gitlab")
            self.render_tab("gitlab")

    @on(Button.Pressed, "#glreload")
    def gitlab_reload(self):
        self.load_gitlab(fresh=True)

    @on(Button.Pressed, "#glhidden")
    def gitlab_hidden(self):
        hidden = (self.gl["data"] or {}).get("hidden") or []

        def done(project):
            if project:
                model.set_gitlab_hidden(project, False)
                self.notify(f"{project} wieder sichtbar", timeout=3)
                self.load_gitlab(fresh=True)
        self.push_screen(Pick("Wieder zeigen …", [(p, p) for p in hidden]), done)

    @on(OptionList.OptionSelected, "#gllist")
    def gitlab_item(self, event):
        item = self.gl_rows[event.option_index]
        if not item:
            return
        file = self.last_file or (self.state["files"] or [""])[0]

        def done(choice):
            if choice == "open":
                webbrowser.open(item["url"])
            elif choice == "todo":
                self.add_gitlab_todo(item)
            elif choice == "copy":
                copy_text(self, item["url"])
                self.notify("Link kopiert", timeout=2)
            elif choice == "hide":
                model.set_gitlab_hidden(item["project"], True)
                self.notify(f"{item['project']} ausgeblendet", timeout=3)
                self.load_gitlab(fresh=True)
        self.push_screen(Menu(f"{item['short']}: {item['title']}",
                              [("im Browser öffnen", "open"), ("＋ Todo …", "todo"), ("Link kopieren", "copy"),
                               ("Projekt ausblenden", "hide")],
                              hint=f"{item['project']} · {item['why']}" + (f" · {', '.join(item['labels'])}" if item["labels"] else "")),
                         done)

    def add_gitlab_todo(self, item):
        title = item["title"].replace("[", " ").replace("]", " ").replace("|", " ")
        text = f"{' '.join(title.split())} [[{item['url']}|{item['short']}]]"

        async def done(value):
            if value and value[1].strip():
                self.last_file = value[0]
                await self.write("neues Todo", lambda: model.add_todo(value[0], value[1]))
                self.dirty.add("gitlab")
                self.render_tab()
        self.push_screen(Ask("Als Todo anlegen", text, files=self.state["files"],
                             file=self.last_file or (self.state["files"] or [None])[0]), done)

    def issue_from_todo(self, t):
        self.run_worker(self._issue_from_todo(t))

    async def _issue_from_todo(self, t):
        await self.ensure_tab("gitlab")
        self.gl["from_todo"] = ref(t)
        self.query_one("#glftitle", Input).value = " ".join(re.sub(r"\[\[[^\]]*\]\]", " ", t["body"]).split())
        self.query_one("#glfdesc", TextArea).text = f"Aus meinem vimwiki ({t['file']})."
        self.dirty.add("gitlab")
        self.action_tab("gitlab")
        self.render_tab("gitlab")  # when GitLab was already open (no TabActivated)
        self.call_after_refresh(lambda: self.query_one(TabbedContent).active == "gitlab"
                                and self.screen.set_focus(self.query_one("#glftitle")))

    @on(Button.Pressed, "#glunlink")
    def gitlab_unlink(self):
        self.gl["from_todo"] = None
        self.dirty.add("gitlab")
        self.render_tab()

    @on(Button.Pressed, "#glcreate")
    def gitlab_create(self):
        project = self.query_one("#glfproject", Select).value
        title = self.query_one("#glftitle", Input).value.strip()
        if project is Select.BLANK:
            self.notify("Projekt wählen", severity="error")
            return
        if not title:
            self.notify("Titel fehlt", severity="error")
            return
        file = self.query_one("#glffile", Select).value
        form = {"project": project, "title": title, "description": self.query_one("#glfdesc", TextArea).text,
                "labels": list(self.query_one("#glflabels", SelectionList).selected),
                "assign_me": self.query_one("#glfassign", Checkbox).value, "todo_ref": self.gl["from_todo"],
                "todo_file": None if self.gl["from_todo"] or not self.query_one("#glftodo", Checkbox).value
                or file is Select.BLANK else file}

        def confirm(ok):
            if ok:
                self.query_one("#glcreate", Button).disabled = True
                self.create_issue(form)
        self.push_screen(Ask(f"Issue „{title}“ in GitLab anlegen?", text=False,
                             hint="wird sofort in GitLab angelegt (das macht z nicht rückgängig)"), confirm)

    @work(thread=True, group="gitlab-create")
    def create_issue(self, form):
        try:
            issue = model.gitlab_create_issue(form["project"], form["title"], form["description"], form["labels"],
                                              form["assign_me"])
        except (model.GitLabError, ValueError) as exc:
            self.call_from_thread(self.notify, str(exc), severity="error", timeout=8)
            self.call_from_thread(setattr, self.query_one("#glcreate", Button), "disabled", False)
            return
        self.call_from_thread(self.run_worker, self.issue_created(issue, form))

    async def issue_created(self, issue, form):
        self.query_one("#glcreate", Button).disabled = False
        if form["todo_ref"]:
            await self.write("Todo-Verknüpfung", lambda: model.link_todo(form["todo_ref"], issue["url"], issue["short"]))
        elif form["todo_file"]:
            await self.write("neues Todo", lambda: model.add_todo(form["todo_file"],
                                                                 f"{issue['title']} [[{issue['url']}|{issue['short']}]]"))
        self.notify(f"{issue['short']} angelegt" + (", Todo verknüpft" if form["todo_ref"] else
                                                     ", Todo angelegt" if form["todo_file"] else ""), timeout=5)
        self.gl["from_todo"] = None
        self.query_one("#glftitle", Input).value = ""
        self.query_one("#glfdesc", TextArea).text = ""
        self.query_one("#glflabels", SelectionList).deselect_all()
        self.load_gitlab(fresh=True)

    def render_pages(self):
        pages = self.query_one("#pagelist", OptionList)
        project_pages = {p["page"]: p["name"] for p in projects.projects() if p["exists"]}
        names = [f for f in self.state["files"] if f in project_pages] + [f for f in self.state["files"] if f not in project_pages]
        options = []
        for f in names:
            n_open = sum(1 for t in self.state["todos"] if t["file"] == f and not t["done"])
            label = Text(("★ " if f in project_pages else "  ") + f)
            label.append(f"  {n_open}", style="dim")
            options.append(Option(label, id=f))
        keep = self.page or (names[0] if names else None)
        pages.clear_options()
        pages.add_options(options)
        if keep in names:
            pages.highlighted = names.index(keep)
            self.page = keep
        self.render_page()

    def render_page(self):
        col = self.query_one("#c_page")
        info = self.query_one("#projinfo", Static)
        if not self.page:
            col.list.show([])
            return
        todos = [t for t in self.state["todos"] if t["file"] == self.page and t["parent"] not in self.by_id]
        open_ = [t for t in todos if not t["done"]]
        done = [t for t in todos if t["done"]]
        entries, section = [], object()
        for t in sorted(open_, key=lambda t: t["line"]):
            if t["section"] != section:
                section = t["section"]
                entries.append((None, Text(f"== {section or '(oben)'} ==", style="bold")))
            entries += self.tree([t], show_file=False)
        if done:
            entries.append((None, Text(f"Erledigt ({len(done)})", style=f"bold {GREEN}")))
            entries += self.tree(sorted(done, key=lambda t: t["done_at"] or "", reverse=True), show_file=False, steps=False)
        col.set_title(f"{self.page}: {len(open_)} offen")
        try:
            brief = projects.steckbrief(self.page)
        except Exception:  # noqa: BLE001 - not a project page
            brief = {}
        info.update("\n".join(f"{k}: {', '.join(v)}" for k, v in brief.items()) if brief else Text("kein Steckbrief", style="dim"))
        self.query_one("#pclaude").display = self.query_one("#pchat").display = bool(brief.get("Workspace"))
        col.list.show(entries)

    @on(OptionList.OptionHighlighted, "#pagelist")
    def page_chosen(self, event):
        if event.option.id != self.page:
            self.page = event.option.id
            self.render_page()

    # ── which todo / column is meant
    def current_column(self):
        node = self.focused
        while node is not None and not isinstance(node, Column):
            node = node.parent
        return node

    def current(self):
        if len(self.screen_stack) > 1:
            return None
        col = self.current_column()
        if col is None:
            return None
        return col.list.current_todo

    def check_action(self, action, parameters):
        """App keys only on the board itself, not while a dialog or the panel is open."""
        return len(self.screen_stack) <= 1

    def visible_columns(self):
        tab = self.query_one(TabbedContent).active
        return [c for c in self.query_one(f"#{tab}").query(Column)]

    # ── writing
    async def write(self, label, fn):
        """Run one change like the web server does: snapshot, write, remember for undo, reload. → ok"""
        before = model.snapshot()
        try:
            result = fn()
        except (model.Conflict, ValueError) as exc:
            self.notify(str(exc), severity="error")
            self.reload_state()
            return False
        entry = model.record_undo(before, model.snapshot(), label)
        if entry:
            self.undo_ids.append(entry)
            self.notify(f"{label} · z = Rückgängig", timeout=4)
        self.reload_state()
        return result if result is not None else True

    # ── actions
    async def action_panel(self):
        t = self.current()
        if t:
            self.push_screen(Panel(t["id"]))

    @on(OptionList.OptionSelected)
    def selected(self, event):
        if isinstance(event.option_list, TodoList) and isinstance(event.option_list.parent, Column):
            t = event.option_list.todos[event.option_index]
            if t:
                self.push_screen(Panel(t["id"]))

    async def action_progress(self):
        t = self.current()
        if t:
            await self.write("Fortschritt", lambda: model.update(ref(t), {"status": tm.next_status(t["status"])}))

    async def action_done(self):
        t = self.current()
        if t:
            await self.write("erledigt" if not t["done"] else "wieder offen",
                             lambda: model.update(ref(t), {"status": " " if t["done"] else "x"}))

    async def action_flag(self, key):
        t = self.current()
        if t:
            await self.write("Markierung", lambda: model.update(ref(t), {key: not t[key]}))

    def action_date(self):
        t = self.current()
        if t:
            self.ask_date(t)

    def ask_date(self, t, after=None):
        async def done(value):
            if value is None:
                return
            try:
                day = parse_day(value, self.today)
            except ValueError as exc:
                self.notify(str(exc), severity="error")
                return
            await self.write("Datum", lambda: model.update(ref(t), {"date": day.isoformat() if day else None}))
            if after:
                after()
        current = tm.date_token(date.fromisoformat(t["date"]), self.today)[1:] if t["date"] else ""
        self.push_screen(Ask(f"Datum für „{t['body']}“", current, hint="heute, morgen, fr, +3, 26.11. · leer = ohne Datum"), done)

    def action_step(self):
        t = self.current()
        if not t:
            return

        async def done(value):
            if value and value.strip():
                await self.write("Schritt", lambda: model.add_subtasks(ref(t), [value]))
        self.push_screen(Ask(f"Neuer Schritt für „{t['body']}“"), done)

    def action_add(self, column=None):
        col = column or self.current_column()
        key = col.key if col else None
        today = self.today
        monday = today - timedelta(days=today.weekday()) + timedelta(weeks=self.week_offset)
        day = {"today": today}.get(key) or (monday + timedelta(days=int(key[3:])) if key and key.startswith("day") else None)
        status = "o" if key == "doing" else None
        quadrant = next((q for q in MATRIX if q[0] == key), None)
        files = self.state["files"]
        if not files:
            self.notify("keine Wiki-Seiten gefunden", severity="error")
            return
        file = self.page if key == "page" else self.last_file or files[0]
        where = f" für {tm.day_label(day, today)}" if day else ""
        if quadrant:
            where = f": {quadrant[1]}"

        async def done(value):
            if not value:
                return
            file_name, text = value
            if not text.strip():
                return
            self.last_file = file_name
            if quadrant:
                typed = tm.parse_markers(text)
                text = tm.compose(quadrant[2] or typed.important, quadrant[3] or typed.urgent, typed.delegated, typed.body)
            if day and not tm.DATE_RE.search(tm.normalize_dates(text, today)):
                text = f"{text} {tm.date_token(day, today)}"

            def add():
                added = model.add_todo(file_name, text)
                if status:
                    new = [t for t in model.state()["todos"] if t["file"] == file_name and t["text"] == added]
                    if new:
                        model.update(ref(new[-1]), {"status": status})
            await self.write("neues Todo", add)
        self.push_screen(Ask(f"Neues Todo{where}", files=None if key == "page" else files, file=file,
                             hint="* wichtig, ! dringend am Anfang · @fr @+3 @26.11. als Datum"),
                         lambda v: done((file, v) if key == "page" and v is not None else v))

    @on(Button.Pressed, ".add")
    def add_pressed(self, event):
        node = event.button
        while node is not None and not isinstance(node, Column):
            node = node.parent
        self.action_add(node)

    def drop_changes(self, t, target):
        """What moving todo t into the column with key target means: model.update changes, 'queue', or None."""
        kanban = {k[0]: k for k in KANBAN}
        quadrant = {q[0]: q for q in MATRIX}
        if target in kanban:
            if kanban[target][2](t):
                return None
            changes = dict(kanban[target][3])
            if target in ("open", "doing") and t["delegated"]:
                changes["delegated"] = False
            if target == "wait" and t["done"]:
                changes["status"] = " "
            return changes
        if target in quadrant:
            _, _, important, urgent = quadrant[target]
            return None if (t["important"], t["urgent"]) == (important, urgent) else {"important": important, "urgent": urgent}
        if target == "pool" or target.startswith("day"):
            monday = self.today - timedelta(days=self.today.weekday()) + timedelta(weeks=self.week_offset)
            day = None if target == "pool" else (monday + timedelta(days=int(target[3:]))).isoformat()
            return None if t["date"] == day else {"date": day}
        if target == "today":
            changes = {"date": self.today.isoformat()}
            if t["done"]:
                changes["status"] = " "
            return changes
        if target == "donetoday":
            return None if t["done"] else {"status": "x"}
        if target == "queue":
            return None if in_queue(t) else "queue"
        return None

    async def move_to_column(self, t, col):
        """Apply drop_changes(t, col.key); afterwards the moved todo is highlighted in that column."""
        changes = self.drop_changes(t, col.key)
        if changes is None:
            return
        if changes == "queue":
            self.enqueue(t)
            return
        await self.write("Verschieben", lambda: model.update(ref(t), changes))
        self.show_moved(t, col)

    def show_moved(self, t, col=None):
        """After a move: focus and highlight the todo where it is now (that column, else any visible list)."""
        lists = ([col.list] if col is not None else []) + [c.list for c in self.visible_columns() if col is None or c is not col]
        for todo_list in lists:
            if todo_list.select_todo(t):
                self.screen.set_focus(todo_list)
                return

    async def action_shift(self, step):
        """Into the column left/right: Kanban changes the status, Matrix the quadrant, Woche the day."""
        t, col = self.current(), self.current_column()
        if not t or not col:
            return
        cols = self.visible_columns()
        keys = [c.key for c in cols]
        if col.key not in keys or not 0 <= keys.index(col.key) + step < len(keys):
            return
        target = cols[keys.index(col.key) + step]
        if col.key in ("today", "donetoday", "queue", "fromclaude", "claudeopen", "page") or self.drop_changes(t, target.key) is None:
            return
        await self.move_to_column(t, target)

    # ── drag and drop (mouse): onto a column = move there, onto the right ⅞ of a todo = make it its step
    def drop_target(self, x, y):
        """→ (column, todo under the pointer or None, as_step) for screen position x, y."""
        try:
            widget, _ = self.screen.get_widget_at(x, y)
        except Exception:  # noqa: BLE001 - outside everything
            return None, None, False
        node = widget
        while node is not None and not isinstance(node, Column):
            node = node.parent
        if node is None:
            return None, None, False
        todo = None
        if isinstance(widget, TodoList):
            index = self.screen.get_style_at(x, y).meta.get("option")
            if index is not None and 0 <= index < len(widget.todos):
                todo = widget.todos[index]
        as_step = bool(todo) and x >= widget.region.x + widget.region.width // 8  # right seven eighths of a todo
        return node, todo, as_step

    def can_nest(self, t, parent):
        p = parent
        while p:
            if p["id"] == t["id"]:
                return False
            p = self.by_id.get(p["parent"])
        return t["parent"] != parent["id"]

    def drag_hint(self, t, x, y):
        col, todo, as_step = self.drop_target(x, y)
        for column in self.query(Column):
            column.set_class(column is col, "droptarget")
        if col is None:
            return "", False
        if as_step and todo and todo["id"] != t["id"]:
            if self.can_nest(t, todo):
                return f"⤷ als Schritt unter „{todo['body'][:40]}“", True
            return "✕ nicht unter sich selbst", False
        changes = self.drop_changes(t, col.key)
        if changes is None:
            return "", False
        return ("→ " + col.title.split("(")[0].strip()), True

    def drag_move(self, t, x, y):
        ghost = self.screen.query("#dragghost")
        if not ghost:
            ghost_widget = Static(id="dragghost")
            self.screen.mount(ghost_widget)
        else:
            ghost_widget = ghost.first()
        hint, ok = self.drag_hint(t, x, y)
        text = Text(f" {t['body'][:50]} ", style=f"bold reverse {CITRINE if ok else IVORY}")
        if hint:
            text.append(f"  {hint} ", style=f"bold {GREEN if ok else RED}")
        ghost_widget.update(text)
        ghost_widget.styles.offset = (x + 2, y)
        ghost_widget.display = True

    def drag_end(self):
        for ghost in self.screen.query("#dragghost"):
            ghost.remove()
        for column in self.query(Column):
            column.remove_class("droptarget")

    async def drop(self, t, x, y):
        self.drag_end()
        col, todo, as_step = self.drop_target(x, y)
        if col is None:
            return
        if as_step and todo and todo["id"] != t["id"]:
            if self.can_nest(t, todo):
                if await self.write("Unterpunkt", lambda: model.nest_todo(ref(t), ref(todo))):
                    self.show_moved(t, col)
            return
        await self.move_to_column(t, col)

    def action_column(self, step):
        cols = [c for c in self.visible_columns() if c.display]
        col = self.current_column()
        if self.query_one(TabbedContent).active == "projekte":
            pages = self.query_one("#pagelist")
            (pages if step < 0 else self.query_one("#c_page").list).focus()
            return
        if col not in cols:
            if cols:
                cols[0].list.focus()
            return
        n = cols.index(col) + step
        if 0 <= n < len(cols):
            cols[n].list.focus()
            cols[n].scroll_visible()

    def action_tab(self, tab):
        if self.query_one(TabbedContent).active != tab:
            # park the focus on the tab bar: a focused widget in the old tab would pull its tab back
            self.screen.set_focus(self.query_one(TabbedContent).query_one(Tabs))
        self.query_one(TabbedContent).active = tab  # TabActivated then draws it and sets the focus

    def _focus_tab(self, tab):
        """Focus the tab's first list, right away (Widget.focus() is deferred, and a late focus inside another
        tab would switch back to that tab when keys are pressed quickly)."""
        if tab != self.query_one(TabbedContent).active:  # meanwhile another tab was chosen
            return
        cols = self.visible_columns()
        target = None
        if tab == "projekte":
            target = self.query_one("#pagelist")
        elif tab == "gitlab":
            if not isinstance(self.focused, (Input, TextArea)):
                target = self.query_one("#gllist")
        elif tab == "journal":
            target = self.query_one("#jnote" if getattr(self, "want_note", False) else "#jnotescroll")
            self.want_note = False
        elif cols:
            target = cols[0].list
        if target is not None:
            self.screen.set_focus(target)

    @on(TabbedContent.TabActivated)
    async def tab_changed(self, event):
        await self.ensure_tab(event.pane.id)
        self.render_tab(event.pane.id)
        self.call_after_refresh(self._focus_tab, event.pane.id)

    def action_week(self, step):
        self.week_offset = 0 if step == 0 else self.week_offset + step
        self.dirty.add("woche")
        self.render_tab("woche")

    @on(Button.Pressed, "#wprev")
    def week_prev(self):
        self.action_week(-1)

    @on(Button.Pressed, "#wnext")
    def week_next(self):
        self.action_week(1)

    @on(Button.Pressed, "#wnow")
    def week_now(self):
        self.action_week(0)

    def action_reload(self):
        self.reload_state()
        self.load_events()
        self.notify("neu geladen", timeout=2)

    async def action_undo(self):
        if not self.undo_ids:
            self.notify("nichts rückgängig zu machen", timeout=3)
            return
        entry = self.undo_ids.pop()
        try:
            label = model.undo(entry)
        except model.Conflict as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"rückgängig: {label}", timeout=3)
        self.reload_state()

    def action_help(self):
        self.push_screen(Help())

    def action_delete(self):
        t = self.current()
        if t:
            self.ask_delete(t)

    def ask_delete(self, t, after=None):
        kids = self.kids.get(t["id"], [])

        async def done(value):
            if value:
                await self.write("Löschen", lambda: model.delete_todo(ref(t)))
                if after:
                    after()
        extra = f" (mit {len(kids)} Schritten)" if kids else ""
        self.push_screen(Ask(f"„{t['body']}“{extra} löschen?", text=False, hint="z macht es rückgängig"), done)

    def ask_move(self, t, after=None):
        async def done(value):
            if value and value != t["file"]:
                if await self.write("Verschieben", lambda: model.move_todo(ref(t), value)) and after:
                    after()
        self.push_screen(Pick(f"„{t['body']}“ verschieben nach …", [(f, f) for f in self.state["files"]]), done)

    def ask_nest(self, t, after=None):
        def inside(p):  # p is t or one of its steps
            while p:
                if p["id"] == t["id"]:
                    return True
                p = self.by_id.get(p["parent"])
            return False
        options = [(f"{p['body']}  · {p['file']}", p) for p in sort_todos(
            [p for p in self.state["todos"] if not p["done"] and not inside(p) and p["id"] != t["parent"]], self.order)]
        options.sort(key=lambda o: o[1]["file"] != t["file"])

        async def done(parent):
            if parent:
                if await self.write("Unterpunkt", lambda: model.nest_todo(ref(t), ref(parent))) and after:
                    after()
        self.push_screen(Pick(f"„{t['body']}“ als Schritt unter …", options), done)

    def action_vim(self):
        """v: the document of whatever is highlighted — a todo at its line, the page in Projekte, the note page in
        Journal, the todo linked to a GitLab item."""
        t = self.current()
        if t:
            self.open_vim(t)
            return
        tab = self.query_one(TabbedContent).active
        if tab == "projekte" and self.page:
            self.open_path(model.page_path(self.page))
        elif tab == "journal":
            target = self.query_one("#jtarget", Select).value
            path = model.page_path(target if isinstance(target, str) else tm.DIARY)
            if path:
                self.open_path(path)
        elif tab == "gitlab":
            rows, n = getattr(self, "gl_rows", []), self.query_one("#gllist", OptionList).highlighted
            item = rows[n] if n is not None and n < len(rows) else None
            linked = next((x for x in self.state["todos"] if item and item["url"] in x["links"]), None)
            if linked:
                self.open_vim(linked)
            else:
                self.notify("zu diesem Eintrag gibt es kein Todo (Enter → ＋ Todo)", timeout=4)
        else:
            self.notify("nichts markiert", timeout=2)

    def open_vim(self, t):
        path = model.page_path(t["file"])
        if not path:
            return
        self.open_path(path, t["line"])

    @on(Button.Pressed, "#pvim")
    def page_vim(self):
        if self.page:
            self.open_path(model.page_path(self.page))

    # ── Claude
    def action_claude(self):
        t = self.current()
        if t:
            self.to_claude(t)

    def to_claude(self, t):
        """Like '→ Claude' on the board: mark the todo '-> Claude:' and start Claude Code on it."""
        def confirm(ok):
            if ok:
                self.run_worker(self._to_claude(t), exclusive=False)
        self.push_screen(Ask(f"„{t['body']}“ an Claude geben?", text=False,
                             hint="markiert das Todo als -> Claude: und startet Claude Code im Workspace der Seite"),
                         confirm)

    async def _to_claude(self, t):
        new_ref = await self.write("an Claude", lambda: projects.to_claude(ref(t)))
        if not new_ref:
            return
        self.launch_claude(t["file"], new_ref if isinstance(new_ref, dict) else None)

    @work(thread=True, group="claude")
    def launch_claude(self, page, task_ref=None, chat=False):
        try:
            started = projects.claude_launch(page, task_ref, chat=chat)
        except Exception as exc:  # noqa: BLE001 - ValueError (no workspace …) or docker/tmux trouble
            prompt = (projects.briefing(page, task_ref) if task_ref else
                      projects.briefing(page) if chat else projects.claude_prompt(page))
            self.call_from_thread(copy_text, self, prompt)
            self.call_from_thread(self.notify, f"Claude nicht gestartet: {exc}. Auftrag ist in der Zwischenablage.",
                                  severity="warning", timeout=8)
            return
        self.call_from_thread(self.notify, f"Claude läuft {started['where']} ({started['workspace']})", timeout=6)

    @on(Button.Pressed, "#pclaude")
    def page_claude(self):
        if self.page:
            self.launch_claude(self.page)

    @on(Button.Pressed, "#pchat")
    def page_chat(self):
        if self.page:
            self.launch_claude(self.page, chat=True)


def _tmux_out(*args):
    try:
        result = subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def tmux_name_window(name="todo"):
    """Inside tmux: call this window `name` while the TUI runs. → how to put it back (or None)."""
    pane = os.environ.get("TMUX_PANE")
    if not os.environ.get("TMUX") or not pane or not shutil.which("tmux"):
        return None
    before = _tmux_out("display-message", "-p", "-t", pane, "#{window_name}\t#{automatic-rename}")
    if before is None:
        return None
    old_name, _, auto = before.partition("\t")
    _tmux_out("rename-window", "-t", pane, name)  # also switches automatic-rename off for this window
    return {"pane": pane, "name": old_name, "auto": auto == "1"}


def tmux_restore_window(saved):
    if not saved:
        return
    if saved["auto"]:  # the window named itself after the running program: let it do that again
        _tmux_out("set-option", "-w", "-t", saved["pane"], "automatic-rename", "on")
    else:
        _tmux_out("rename-window", "-t", saved["pane"], saved["name"])


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--wiki", help="anderer vimwiki-Ordner (mit index.wiki)")
    args = parser.parse_args()
    if args.wiki:
        root = os.path.abspath(os.path.expanduser(args.wiki))
        tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE = root, os.path.join(root, "index.wiki")
    saved = tmux_name_window("todo")
    try:
        TodoTUI().run()
    finally:
        tmux_restore_window(saved)


if __name__ == "__main__":
    main()
