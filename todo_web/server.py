#!/usr/bin/env python3
"""Full-screen web view of the vimwiki todos (Kanban, Woche, Matrix, Projekte, Journal, Rückblick).

    python3 server.py            → http://127.0.0.1:5124/   (./open.sh starts it and opens an app window)

Only reachable from this machine. Writes need the X-Todo-Web header and a local Origin, so a web
page in your browser cannot change your wiki behind your back.
"""
import functools
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, abort, jsonify, request, send_from_directory

sys.path.insert(0, str(Path(__file__).resolve().parent))

import model  # noqa: E402
import projects  # noqa: E402
import theme  # noqa: E402

PORT = int(os.environ.get("TODO_WEB_PORT", "5124"))
# the app window's own browser profile (see open.sh): Esc closes exactly that window
PROFILE = os.environ.get("TODO_WEB_PROFILE", str(Path.home() / ".cache" / "todo_web_browser"))
LOCAL = ("127.0.0.1", "localhost")
STATIC = Path(__file__).resolve().parent / "static"

app = Flask(__name__, static_folder=None)


@app.before_request
def only_local():
    if (request.host or "").rsplit(":", 1)[0] not in LOCAL:
        abort(403)  # also stops DNS rebinding
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if request.headers.get("X-Todo-Web") != "1" or (origin and urlparse(origin).hostname not in LOCAL):
            abort(403)


@app.errorhandler(model.Conflict)
def conflict(exc):
    return jsonify(error=str(exc)), 409


@app.errorhandler(model.llm.LLMError)
def llm_error(exc):
    return jsonify(error=str(exc)), 502


@app.errorhandler(ValueError)
def bad_value(exc):
    return jsonify(error=str(exc)), 400


def body():
    return request.get_json(force=True, silent=True) or {}


def undoable(label):
    """Remember the wiki files before / after this write; the JSON answer gets an 'undo' id."""
    def wrap(view):
        @functools.wraps(view)
        def inner(*args, **kwargs):
            before = model.snapshot()
            response = view(*args, **kwargs)
            entry = model.record_undo(before, model.snapshot(), label)
            if entry and isinstance(response, Response) and response.is_json and response.status_code < 400:
                data = response.get_json()
                data["undo"] = entry
                response.set_data(json.dumps(data))
            return response
        return inner
    return wrap


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:name>")
def static_file(name):
    response = send_from_directory(STATIC, name)
    response.headers["Cache-Control"] = "no-cache"
    return response


# ── read
CODE = [Path(__file__).resolve().parent / n for n in ("server.py", "model.py", "projects.py", "ical.py", "theme.py")] + \
    [Path(__file__).resolve().parents[1] / "todo_menu" / n for n in ("todo_menu.py", "llm.py")]


def _code_mtime():
    return max((p.stat().st_mtime for p in CODE if p.exists()), default=0.0)


STARTED_CODE = _code_mtime()


@app.get("/api/version")
def version():
    """stale: the Python code on disk is newer than this process (restart the server: open.sh does it)."""
    return jsonify(version=model.version(), stale=_code_mtime() > STARTED_CODE, theme=theme.current())


@app.get("/theme.css")
def theme_css():
    """The colour variables of the chosen theme (shared with the TUI, popup, tmux, vim, WezTerm)."""
    return Response(theme.css_vars(), mimetype="text/css", headers={"Cache-Control": "no-store"})


@app.get("/api/theme")
def theme_list():
    return jsonify(current=theme.current(), themes=theme.choices())


@app.post("/api/theme")
def theme_choose():
    return jsonify(current=theme.choose(body().get("name", ""))["name"])


@app.get("/api/state")
def state():
    model.auto_archive()
    data = model.state()
    data["inbox"] = model.config()["inbox"]
    return jsonify(data)


@app.get("/api/project")
def project():
    path = model.files_by_name().get(request.args.get("name", ""))
    if path is None:
        abort(404)
    return jsonify(sections=model.sections(path))


@app.get("/api/projects")
def project_list():
    return jsonify(projects=[{**p, "steckbrief": projects.steckbrief(p["page"]) if p["exists"] else {}}
                             for p in projects.projects()])


@app.get("/api/project/details")
def project_details():
    return jsonify(projects.details(request.args.get("page", "")))


@app.post("/api/project/steckbrief")
@undoable("Steckbrief")
def project_steckbrief():
    data = body()
    return jsonify(steckbrief=projects.set_steckbrief(data.get("page", ""), data.get("fields") or {}))


@app.post("/api/project/create")
@undoable("neue Seite")
def project_create():
    projects.create_page(body().get("page", ""))
    return jsonify(ok=True)


@app.post("/api/project/open")
def project_open():
    data = body()
    return jsonify(opened=projects.open_target(data.get("page", ""), data.get("kind", "docs"), data.get("rel"), data.get("index", 0)))


@app.get("/api/briefing")
def briefing_page():
    return jsonify(text=projects.briefing(request.args.get("page", "")))


@app.post("/api/briefing")
def briefing_todo():
    data = body()
    ref = data.get("ref") or {}
    return jsonify(text=projects.briefing(ref.get("file", ""), ref))


@app.get("/api/claude-prompt")
def claude_prompt():
    return jsonify(text=projects.claude_prompt(request.args.get("page", "")))


@app.post("/api/claude/run")
@undoable("an Claude")
def claude_run():
    """→ Claude in one click: mark the todo (if a ref is given) and open Claude Code on it, or on all open
    Claude tasks of a page. If Claude can't be started, the answer says why and carries the prompt to copy."""
    data = body()
    ref = data.get("ref")
    page = ref.get("file", "") if ref else data.get("page", "")
    if ref:
        ref = projects.to_claude(ref)
    try:
        started = projects.claude_launch(page, ref)
    except ValueError as exc:
        fallback = projects.briefing(page, ref) if ref else projects.claude_prompt(page)
        return jsonify(started=None, error=str(exc), prompt=fallback)
    return jsonify(started={"where": started["where"], "workspace": started["workspace"]})


@app.post("/api/claude/chat")
def claude_chat():
    """Claude Code in the project's workspace with the briefing as context, waiting for your instructions.
    Nothing in the wiki changes. If Claude can't be started, the answer carries the context to copy."""
    page = body().get("page", "")
    try:
        started = projects.claude_launch(page, chat=True)
    except ValueError as exc:
        return jsonify(started=None, error=str(exc), prompt=projects.briefing(page))
    return jsonify(started={"where": started["where"], "workspace": started["workspace"]})


@app.post("/api/claude/queue/add")
@undoable("Warteschlange")
def claude_queue_add():
    return jsonify(status=projects.enqueue(body().get("ref") or {}))


@app.post("/api/claude/queue/remove")
@undoable("aus der Warteschlange")
def claude_queue_remove():
    projects.dequeue(body().get("ref") or {})
    return jsonify(ok=True)


@app.post("/api/claude/queue/shift")
@undoable("Reihenfolge")
def claude_queue_shift():
    data = body()
    return jsonify(moved=model.shift_todo(data.get("ref") or {}, -1 if int(data.get("step", 1)) < 0 else 1))


@app.post("/api/claude/queue/start")
def claude_queue_start():
    """One Claude session for the page's queue; if it can't start, the answer carries the prompt to copy."""
    page = body().get("page", "")
    try:
        started = projects.queue_start(page)
    except ValueError as exc:
        return jsonify(started=None, error=str(exc), prompt=projects.queue_prompt(page, projects.page_path(page)))
    return jsonify(started={"where": started["where"], "workspace": started["workspace"]})


@app.post("/api/todo/to-claude")
@undoable("an Claude")
def todo_to_claude():
    projects.to_claude(body().get("ref") or {})
    return jsonify(ok=True)


@app.post("/api/llm/task")
def llm_task():
    return jsonify(projects.gemma_task(body().get("ref") or {}))


@app.get("/api/journal")
def journal():
    return jsonify(entries=model.journal())


@app.get("/api/search")
def search():
    return jsonify(hits=model.search(request.args.get("q", "")))


@app.get("/api/history")
def history():
    return jsonify(model.history_stats())


@app.get("/api/gitlab")
def gitlab():
    return jsonify(model.gitlab_issues())


@app.get("/api/gitlab/list")
def gitlab_list():
    return jsonify(model.gitlab_list(request.args.get("scope", "assigned"), fresh=request.args.get("fresh") == "1"))


@app.get("/api/gitlab/projects")
def gitlab_projects():
    try:
        return jsonify(projects=model.gitlab_projects())
    except model.GitLabError as exc:
        return jsonify(error=str(exc), projects=[])


@app.get("/api/gitlab/labels")
def gitlab_labels():
    try:
        return jsonify(labels=model.gitlab_labels(request.args.get("project", "0")))
    except model.GitLabError as exc:
        return jsonify(error=str(exc), labels=[])


@app.post("/api/gitlab/issue")
@undoable("Todo-Verknüpfung")
def gitlab_issue():
    """Creates an issue in GitLab: only called from the 'Issue anlegen' button."""
    data = body()
    try:
        issue = model.gitlab_create_issue(data.get("project"), data.get("title", ""), data.get("description", ""),
                                          data.get("labels") or [], bool(data.get("assign_me", True)))
    except model.GitLabError as exc:
        return jsonify(error=str(exc)), 502
    todo = None
    if data.get("todo_ref"):  # issue made from an existing todo: link it
        model.link_todo(data["todo_ref"], issue["url"], issue["short"])
    elif data.get("todo_file"):
        todo = model.add_todo(data["todo_file"], f"{issue['title']} [[{issue['url']}|{issue['short']}]]")
    return jsonify(issue=issue, todo=todo)


@app.post("/api/gitlab/hide")
def gitlab_hide():
    data = body()
    return jsonify(hidden=model.set_gitlab_hidden(data.get("project", ""), bool(data.get("hide", True))))


@app.post("/api/gitlab/links")
def gitlab_links():
    return jsonify(links=model.gitlab_links(body().get("urls") or []))


@app.get("/api/calendar")
def calendar():
    first = date.fromisoformat(request.args.get("start", date.today().isoformat()))
    last = date.fromisoformat(request.args.get("end", first.isoformat()))
    if (last - first).days > 120:
        raise ValueError("Zeitraum zu lang")
    return jsonify(model.calendar(first, last))


# ── write
@app.post("/api/todo/update")
@undoable("Änderung")
def todo_update():
    data = body()
    model.update(data.get("ref") or {}, data.get("changes") or {})
    return jsonify(ok=True)


@app.post("/api/todo/add")
@undoable("neues Todo")
def todo_add():
    data = body()
    return jsonify(text=model.add_todo(data.get("file", ""), data.get("text", "")))


@app.post("/api/todo/subtasks")
@undoable("Schritte")
def todo_subtasks():
    data = body()
    return jsonify(count=model.add_subtasks(data.get("ref") or {}, data.get("steps") or []))


@app.post("/api/todo/done-away")
@undoable("Archivieren")
def todo_done_away():
    data = body()
    return jsonify(count=model.done_away(data.get("refs") or [], archive=bool(data.get("archive", True))))


@app.post("/api/todo/batch")
@undoable("Sammeländerung")
def todo_batch():
    return jsonify(count=model.update_many(body().get("items") or []))


@app.post("/api/todo/delete")
@undoable("Löschen")
def todo_delete():
    model.delete_todo(body().get("ref") or {})
    return jsonify(ok=True)


@app.post("/api/todo/move")
@undoable("Verschieben")
def todo_move():
    data = body()
    model.move_todo(data.get("ref") or {}, data.get("file", ""), data.get("changes") or {})
    return jsonify(ok=True)


@app.post("/api/todo/nest")
@undoable("Unterpunkt")
def todo_nest():
    data = body()
    model.nest_todo(data.get("ref") or {}, data.get("parent") or {})
    return jsonify(ok=True)


@app.post("/api/todo/unnest")
@undoable("Ausrücken")
def todo_unnest():
    model.unnest_todo(body().get("ref") or {})
    return jsonify(ok=True)


@app.post("/api/undo")
def undo():
    return jsonify(undone=model.undo(body().get("id", "")))


@app.post("/api/note")
@undoable("Notiz")
def note():
    data = body()
    model.add_note(data.get("target", ""), data.get("text", ""))
    return jsonify(ok=True)


@app.post("/api/open")
def open_in_vim():
    path = model.page_path(body().get("name", ""))
    if path is None or not os.path.exists(path):
        abort(404)
    subprocess.Popen(["mate-terminal", "-x", "vim", path], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return jsonify(ok=True)


@app.post("/api/close")
def close_window():
    """Esc when window.close() isn't allowed: end the app window (its own profile only, never your
    normal browser). The server keeps running so the next Super+W opens instantly."""
    subprocess.run(["pkill", "-TERM", "-f", f"--user-data-dir={PROFILE}"], check=False)
    return jsonify(ok=True)


# ── gemma (only when a button is pressed)
@app.post("/api/llm/parse")
def llm_parse():
    data = body()
    return jsonify(model.llm_parse(data.get("text", ""), data.get("current")))


@app.post("/api/llm/day")
def llm_day():
    return jsonify(model.llm_day())


@app.post("/api/llm/split")
def llm_split():
    steps, mode = model.llm_split(body().get("ref") or {})
    return jsonify(steps=steps, mode=mode)


@app.post("/api/llm/assist")
def llm_assist():
    data = body()
    return jsonify(model.llm_assist(data.get("ref") or {}, data.get("instruction", "")))


@app.post("/api/todo/apply")
@undoable("gemma-Änderung")
def todo_apply():
    data = body()
    return jsonify(count=model.apply_assist(data.get("ref") or {}, data.get("ops") or {}))


@app.post("/api/llm/ideas")
def llm_ideas():
    return jsonify(todos=model.llm_ideas(body().get("file", "")))


@app.post("/api/llm/review")
def llm_review():
    return jsonify(model.llm_review())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=PORT, threaded=True)
