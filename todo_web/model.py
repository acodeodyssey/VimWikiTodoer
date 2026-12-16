"""Data for the web view. Built on todo_menu's model: same files, same syntax, nothing new in the wiki.

Every write goes through todo_menu (rewrite_todo, append_todo, add_note, archive_done, …) and
first re-finds the todo on disk (todo_menu.fresh), so edits made in vim meanwhile are respected.
"""
import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "todo_menu"))

import todo_menu as tm  # noqa: E402
import llm  # noqa: E402
import ical  # noqa: E402

th = tm.th
HEADING_RE = re.compile(r"^\s*(=+)\s*(.*?)\s*\1\s*$")
HEADING_DATE_RE = re.compile(r"(?<![\d.])(\d{2})\.(\d{2})\.?(\d{4}|\d{2})?(?![\d.]\d)")  # 27.10 / 14.07.26
HISTORY_ITEM_RE = re.compile(r"^\s*-\s\[[xX]\]\s(.*?)\s*\(\[\[([^\]|]+)(?:\|[^\]]*)?\]\]\)\s*$")
CONFIG_PATH = Path(os.environ.get("TODO_WEB_CONFIG", str(Path.home() / ".config" / "todo_web" / "config.json")))
CONFIG_TEMPLATE = {
    "_hilfe": "calendar: Liste von ICS-Links (Outlook: Einstellungen → Kalender → Freigegebene Kalender → "
              "Kalender veröffentlichen → ICS-Link) oder Pfaden zu exportierten .ics-Dateien. gitlab_token: "
              "persönlicher Zugriffstoken mit Scope read_api. Diese Datei nur für dich lesbar lassen (chmod 600).",
    "calendar": [],
    "gitlab_url": "https://gitlab.example.com",
    "gitlab_token": "",
    "gitlab_group": "group/project",
    "gitlab_hide_projects": [],
    "auto_archive_days": 7,
    "inbox": "Quick Notes",
}
GITLAB_LINK_RE = re.compile(r"https?://[^\s\]|]+?/-/(?:issues|work_items|merge_requests)/\d+")


class Conflict(Exception):
    """The todo is no longer where the client saw it (changed in vim meanwhile)."""


# ── reading ────────────────────────────────────────────────────────────────────

def files_by_name():
    return {tm.category_name(path): path for path in tm.wiki_files()}


def line_meta(lines):
    """{line index: (section, indent, parent line index or None)} for every todo line.
    section = the enclosing '== … ==' heading (level 2); parent = nearest todo above with less indent."""
    meta, section, stack = {}, None, []
    for idx, line in enumerate(lines):
        heading = HEADING_RE.match(line)
        if heading:
            if len(heading.group(1)) == 2:
                section = heading.group(2)
            stack = []
            continue
        if not tm.CHECKBOX_RE.match(line):
            continue
        indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        meta[idx] = (section, indent, stack[-1][1] if stack else None)
        stack.append((indent, idx))
    return meta


def todo_json(name, todo, meta, today):
    _, line, status, text = todo
    markers = tm.parse_markers(text)
    done_at, rest = tm.split_done(markers.body)
    day, body = tm.split_date(rest, today)
    section, indent, parent = meta.get(line, (None, 0, None))
    return {
        "id": f"{name}:{line}", "file": name, "line": line, "text": text,
        "status": status, "done": tm.is_done(status),
        "progress": 4 if tm.is_done(status) else tm.PROGRESS.index(status),
        "important": markers.important, "urgent": markers.urgent, "delegated": markers.delegated,
        "date": day.isoformat() if day else None, "body": body.strip(),
        "section": section, "indent": indent,
        "parent": f"{name}:{parent}" if parent is not None else None,
        "links": GITLAB_LINK_RE.findall(text),
        "done_at": done_at.isoformat(timespec="minutes") if done_at else None,
    }


def state(today=None):
    today = today or date.today()
    files = tm.wiki_files()
    todos = []
    for path in files:
        name = tm.category_name(path)
        file_todos, lines = th.load_todos_from_file(path)
        meta = line_meta(lines)
        todos.extend(todo_json(name, todo, meta, today) for todo in file_todos)
    return {"today": today.isoformat(), "files": [tm.category_name(f) for f in files], "todos": todos}


def version():
    """Changes whenever any wiki file (incl. diary and history) is saved."""
    parts = []
    for path in glob.glob(os.path.join(th.VIMWIKI_DIR, "**", "*.wiki"), recursive=True):
        try:
            stat = os.stat(path)
        except OSError:
            continue
        parts.append(f"{path}:{stat.st_mtime_ns}:{stat.st_size}")
    return str(hash("|".join(sorted(parts))))


def sections(path):
    """[{title, level, lines}] of a page, todo lines left out (they come from state())."""
    with open(path) as handle:
        lines = handle.read().splitlines()
    result = [{"title": "", "level": 0, "lines": []}]
    for line in lines:
        heading = HEADING_RE.match(line)
        if heading and len(heading.group(1)) <= 2:
            result.append({"title": heading.group(2), "level": len(heading.group(1)), "lines": []})
        elif not tm.CHECKBOX_RE.match(line):
            result[-1]["lines"].append(line)
    for section in result:  # trim blank lines at both ends
        while section["lines"] and not section["lines"][0].strip():
            section["lines"].pop(0)
        while section["lines"] and not section["lines"][-1].strip():
            section["lines"].pop()
    return [s for s in result if s["title"] or s["lines"]]


def heading_date(title, today):
    """'27.10' / '14.07.26' / 'Termin mit Name 08.06' / '23.11.2026' → date; None if no date."""
    match = HEADING_DATE_RE.search(title)
    if not match:
        return None
    day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
    try:
        if year:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
        found = date(today.year, month, day)
    except ValueError:
        return None
    # logs look back: a date far in the future without a year is from last year
    return found if found <= today + timedelta(days=30) else found.replace(year=today.year - 1)


def journal(today=None, limit=150):
    """Dated blocks from all pages (diary pages, '=== DD.MM.YYYY ===' notes, meeting logs like '== 27.10 =='),
    newest first: [{date, source, heading, lines}]."""
    today = today or date.today()
    entries = []
    for path in sorted(glob.glob(os.path.join(th.VIMWIKI_DIR, "diary", "????-??-??.wiki"))):
        try:
            day = date.fromisoformat(Path(path).stem)
            with open(path) as handle:
                lines = [l for l in handle.read().splitlines() if l.strip() and not HEADING_RE.match(l)]
        except (ValueError, OSError):
            continue
        entries.append({"date": day.isoformat(), "source": tm.DIARY, "heading": "", "lines": lines})
    for path in tm.wiki_files():
        with open(path) as handle:
            lines = handle.read().splitlines()
        name = tm.category_name(path)
        current = None
        for line in lines:
            heading = HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                if current and level <= current["level"]:
                    current = None
                day = heading_date(heading.group(2), today) if level >= 2 else None
                if day:
                    current = {"date": day.isoformat(), "source": name, "heading": heading.group(2),
                               "lines": [], "level": level}
                    entries.append(current)
                continue
            if current is not None and line.strip():
                current["lines"].append(line)
    for entry in entries:
        entry.pop("level", None)
    entries = [e for e in entries if e["lines"]]
    entries.sort(key=lambda e: (e["date"], e["source"] == tm.DIARY), reverse=True)
    return entries[:limit]


def search(query, limit=200):
    """Lines in any wiki page (also diary and history) that contain all words."""
    words = query.lower().split()
    if not words:
        return []
    hits = []
    for path in sorted(glob.glob(os.path.join(th.VIMWIKI_DIR, "**", "*.wiki"), recursive=True)):
        if "public_html" in path:
            continue
        try:
            with open(path) as handle:
                lines = handle.read().splitlines()
        except OSError:
            continue
        for idx, line in enumerate(lines):
            low = line.lower()
            if all(word in low for word in words):
                hits.append({"file": tm.category_name(path), "line": idx, "text": line.strip()})
                if len(hits) >= limit:
                    return hits
    return hits


def history_stats(today=None):
    """From history.wiki: archived todos per day and the latest items."""
    today = today or date.today()
    try:
        with open(tm.history_file()) as handle:
            lines = handle.read().splitlines()
    except OSError:
        return {"days": {}, "items": []}
    days, items, current = {}, [], None
    for line in lines:
        heading = HEADING_RE.match(line)
        if heading:
            current = heading_date(heading.group(2), today)
            continue
        item = HISTORY_ITEM_RE.match(line)
        if item and current:
            done_at, text = tm.split_done(item.group(1))  # the real done day if it was recorded
            day = done_at.date().isoformat() if done_at else current.isoformat()
            days[day] = days.get(day, 0) + 1
            items.append({"date": day, "text": text, "project": item.group(2),
                          "time": f"{done_at:%H:%M}" if done_at else None})
    items.sort(key=lambda i: i["date"], reverse=True)
    return {"days": days, "items": items[:300]}


def md_section(path, title):
    """Text of a '## title…' section of a markdown file ('' if missing)."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return ""
    out, inside = [], False
    for line in lines:
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().startswith(title)
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


# ── settings ───────────────────────────────────────────────────────────────────

def config():
    """~/.config/todo_web/config.json (created as a template on first use); env vars fill the gaps."""
    if not CONFIG_PATH.exists():
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            CONFIG_PATH.write_text(json.dumps(CONFIG_TEMPLATE, indent=2, ensure_ascii=False) + "\n")
            CONFIG_PATH.chmod(0o600)
        except OSError:
            pass
    error = None
    try:
        data = json.loads(CONFIG_PATH.read_text())
    except OSError:
        data = {}
    except ValueError as exc:  # say so instead of silently ignoring the file
        data, error = {}, f"{CONFIG_PATH} ist kein gültiges JSON (Zeile {getattr(exc, 'lineno', '?')}): " \
                          "Texte wie Links und Token gehören in \"Anführungszeichen\""
    calendar = data.get("calendar") or []
    return {
        "calendar": [calendar] if isinstance(calendar, str) else [c for c in calendar if isinstance(c, str) and c],
        "gitlab_url": (data.get("gitlab_url") or os.environ.get("GITLAB_URL") or CONFIG_TEMPLATE["gitlab_url"]).rstrip("/"),
        "gitlab_token": data.get("gitlab_token") or os.environ.get("GITLAB_TOKEN") or "",
        "gitlab_group": data.get("gitlab_group") or os.environ.get("GITLAB_GROUP") or CONFIG_TEMPLATE["gitlab_group"],
        "gitlab_hide": [h.strip().strip("/") for h in data.get("gitlab_hide_projects") or [] if isinstance(h, str) and h.strip()],
        "auto_archive_days": int(data["auto_archive_days"]) if str(data.get("auto_archive_days", "")).lstrip("-").isdigit() else 7,
        "inbox": data.get("inbox") if isinstance(data.get("inbox"), str) else "Quick Notes",
        "error": error,
    }


def hidden_project(path, hide):
    """'other/resources/hardware' hides that project; a group path hides everything below it."""
    return any(path == h or path.startswith(h + "/") for h in hide)


def set_gitlab_hidden(project, hide):
    """Add / remove a project in gitlab_hide_projects of config.json (other keys and the 600 mode stay)."""
    project = str(project).strip().strip("/")
    if not project:
        raise ValueError("Projekt fehlt")
    try:
        data = json.loads(CONFIG_PATH.read_text())
    except OSError:
        data = dict(CONFIG_TEMPLATE)
    except ValueError as exc:
        raise ValueError(f"{CONFIG_PATH} ist kein gültiges JSON, bitte erst reparieren") from exc
    current = [h for h in data.get("gitlab_hide_projects") or [] if isinstance(h, str)]
    current = [h for h in current if h.strip("/") != project] + ([project] if hide else [])
    data["gitlab_hide_projects"] = sorted(current)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(CONFIG_PATH, "w") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    CONFIG_PATH.chmod(0o600)
    return data["gitlab_hide_projects"]


# ── calendar ───────────────────────────────────────────────────────────────────

def calendar(first, last):
    settings = config()
    result = ical.calendar(settings["calendar"], first, last)
    result["configured"] = bool(settings["calendar"]) or bool(settings["error"])
    if settings["error"]:
        result["errors"].insert(0, settings["error"])
    return result


def events_today(today=None):
    """'10:00–11:30 Jour fixe' lines for gemma's day plan (busy time only)."""
    today = today or date.today()
    lines = []
    for event in calendar(today, today)["events"]:
        if event["free"]:
            continue
        when = "ganztägig" if event["all_day"] else f"{event['start'][11:16]}–{event['end'][11:16]}"
        lines.append(f"{when} {event['title']}")
    return lines


# ── GitLab (read only; the token only ever goes to the configured GitLab) ─────────

_gitlab_cache = {}


class GitLabError(Exception):
    pass


def _gitlab(path, settings, max_age=300, timeout=8):
    key = (settings["gitlab_url"], path)
    hit = _gitlab_cache.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    request = urllib.request.Request(settings["gitlab_url"] + path, headers={"PRIVATE-TOKEN": settings["gitlab_token"]})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise GitLabError(f"Token ungültig oder abgelaufen: neuen Token (Scope read_api) in {CONFIG_PATH} eintragen") from exc
        try:  # GitLab explains e.g. missing token permissions
            reason = json.loads(exc.read().decode(errors="replace")).get("error_description") or ""
        except (OSError, ValueError, AttributeError):
            reason = ""
        raise GitLabError(f"GitLab: HTTP {exc.code}" + (f": {reason}" if reason else "")) from exc
    except (OSError, ValueError) as exc:
        raise GitLabError(f"GitLab nicht erreichbar: {exc}") from exc
    _gitlab_cache[key] = (time.time(), data)
    return data


def _item(raw, kind, why):
    ref = (raw.get("references") or {}).get("full", "")
    return {"title": raw.get("title", ""), "url": raw.get("web_url", ""), "ref": ref,
            "short": ref.rsplit("/", 1)[-1], "labels": raw.get("labels", []), "why": why, "kind": kind,
            "state": raw.get("state", "")}


def gitlab_issues():
    """Your open issues and merge requests: assigned to you, review requested, or 'Entscheidung nötig'."""
    settings = config()
    if settings["error"]:
        return {"configured": True, "error": settings["error"], "issues": [], "merge_requests": []}
    if not settings["gitlab_token"]:
        return {"configured": False, "error": f"Kein GitLab-Token: in {CONFIG_PATH} eintragen", "issues": [], "merge_requests": []}
    group = urllib.parse.quote(settings["gitlab_group"], safe="")
    try:
        me = _gitlab("/api/v4/user", settings, max_age=3600)
        issues, mrs, seen = [], [], set()
        for why, path in (("dir zugewiesen", "/api/v4/issues?scope=assigned_to_me&state=opened&per_page=50"),
                          ("Entscheidung nötig", f"/api/v4/groups/{group}/issues?state=opened&per_page=50&labels="
                                                 + urllib.parse.quote("Entscheidung nötig"))):
            for raw in _gitlab(path, settings):
                project = re.split(r"[#!]", (raw.get("references") or {}).get("full", ""))[0]
                if raw.get("web_url") not in seen and not hidden_project(project, settings["gitlab_hide"]):
                    seen.add(raw.get("web_url"))
                    issues.append(_item(raw, "issue", why))
        for why, path in (("dir zugewiesen", "/api/v4/merge_requests?scope=assigned_to_me&state=opened&per_page=50"),
                          ("Review", f"/api/v4/merge_requests?reviewer_id={me.get('id')}&scope=all&state=opened&per_page=50")):
            for raw in _gitlab(path, settings):
                project = re.split(r"[#!]", (raw.get("references") or {}).get("full", ""))[0]
                if raw.get("web_url") not in seen and not hidden_project(project, settings["gitlab_hide"]):
                    seen.add(raw.get("web_url"))
                    mrs.append(_item(raw, "mr", why))
        return {"configured": True, "error": None, "user": me.get("username"), "issues": issues, "merge_requests": mrs}
    except GitLabError as exc:
        return {"configured": True, "error": str(exc), "issues": [], "merge_requests": []}


def gitlab_links(urls):
    """State of the issues / MRs linked in todos: {url: {state, title, short}}. Other hosts are ignored."""
    settings = config()
    result = {}
    if not settings["gitlab_token"]:
        return result
    for url in list(dict.fromkeys(urls))[:60]:
        if not url.startswith(settings["gitlab_url"] + "/"):
            continue  # never send the token anywhere else
        match = re.match(r"(.+?)/-/(issues|work_items|merge_requests)/(\d+)$", url[len(settings["gitlab_url"]) + 1:])
        if not match:
            continue
        project, kind, iid = match.groups()
        api_kind = "merge_requests" if kind == "merge_requests" else "issues"
        try:
            raw = _gitlab(f"/api/v4/projects/{urllib.parse.quote(project, safe='')}/{api_kind}/{iid}", settings)
        except GitLabError:
            continue
        result[url] = {"state": raw.get("state", ""), "title": raw.get("title", ""),
                       "short": project.rsplit("/", 1)[-1] + ("!" if api_kind == "merge_requests" else "#") + iid}
    return result


GITLAB_SCOPES = {
    "assigned": [("issue", "dir zugewiesen", "/api/v4/issues?scope=assigned_to_me&state=opened&per_page=100"),
                 ("mr", "dir zugewiesen", "/api/v4/merge_requests?scope=assigned_to_me&state=opened&per_page=100"),
                 ("mr", "Review", "/api/v4/merge_requests?reviewer_id={me}&scope=all&state=opened&per_page=100")],
    "created": [("issue", "von dir", "/api/v4/issues?scope=created_by_me&state=opened&per_page=100"),
                ("mr", "von dir", "/api/v4/merge_requests?scope=created_by_me&state=opened&per_page=100")],
    "decision": [("issue", "Entscheidung nötig",
                  "/api/v4/groups/{group}/issues?state=opened&per_page=100&labels=" + urllib.parse.quote("Entscheidung nötig"))],
    "group": [("issue", "Gruppe", "/api/v4/groups/{group}/issues?state=opened&per_page=100"),
              ("mr", "Gruppe", "/api/v4/groups/{group}/merge_requests?state=opened&per_page=100")],
}


def _gitlab_ready():
    settings = config()
    if settings["error"]:
        raise GitLabError(settings["error"])
    if not settings["gitlab_token"]:
        raise GitLabError(f"Kein GitLab-Token: in {CONFIG_PATH} eintragen")
    return settings


def gitlab_list(scope, fresh=False):
    """Open issues / MRs for the GitLab tab: {items: [{kind, title, url, ref, short, project, labels, why, updated}]}."""
    if scope not in GITLAB_SCOPES:
        raise ValueError("unknown scope")
    try:
        settings = _gitlab_ready()
        if fresh:
            _gitlab_cache.clear()
        me = _gitlab("/api/v4/user", settings, max_age=3600)
        group = urllib.parse.quote(settings["gitlab_group"], safe="")
        items, seen, hidden_count = [], set(), 0
        for kind, why, path in GITLAB_SCOPES[scope]:
            for raw in _gitlab(path.format(me=me.get("id"), group=group), settings):
                if raw.get("web_url") in seen:
                    continue
                seen.add(raw.get("web_url"))
                item = _item(raw, kind, why)
                item["project"] = re.split(r"[#!]", item["ref"])[0]
                if hidden_project(item["project"], settings["gitlab_hide"]):
                    hidden_count += 1
                    continue
                item["updated"] = (raw.get("updated_at") or "")[:10]
                item["assignees"] = [a.get("username") for a in raw.get("assignees") or []]
                items.append(item)
        items.sort(key=lambda i: i["updated"], reverse=True)
        return {"error": None, "user": me.get("username"), "group": settings["gitlab_group"], "items": items,
                "hidden": settings["gitlab_hide"], "hidden_count": hidden_count}
    except GitLabError as exc:
        return {"error": str(exc), "items": []}


def gitlab_projects():
    """Projects you can create issues in (reporter or more), most recently active first."""
    settings = _gitlab_ready()
    projects = _gitlab("/api/v4/projects?membership=true&min_access_level=20&simple=true&archived=false"
                       "&order_by=last_activity_at&per_page=100", settings, max_age=3600, timeout=25)
    return [{"id": p["id"], "path": p.get("path_with_namespace", ""), "name": p.get("name", "")} for p in projects
            if not hidden_project(p.get("path_with_namespace", ""), settings["gitlab_hide"])]


def gitlab_labels(project_id):
    settings = _gitlab_ready()
    labels = _gitlab(f"/api/v4/projects/{int(project_id)}/labels?per_page=100&include_ancestor_groups=true",
                     settings, max_age=3600)
    return [{"name": l.get("name", ""), "color": l.get("color", "")} for l in labels]


def _gitlab_post(path, payload, settings):
    request = urllib.request.Request(settings["gitlab_url"] + path, data=json.dumps(payload).encode(), method="POST",
                                     headers={"PRIVATE-TOKEN": settings["gitlab_token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode(errors="replace"))
            reason = body.get("error_description") or body.get("message") or body.get("error") or ""
        except (OSError, ValueError, AttributeError):
            reason = ""
        if exc.code == 403 and not reason:
            reason = "dem Token fehlt das Schreibrecht (fein-granular: Work Item: Create; klassisch: Scope api)"
        raise GitLabError(f"GitLab: HTTP {exc.code}" + (f": {reason}" if reason else "")) from exc
    except (OSError, ValueError) as exc:
        raise GitLabError(f"GitLab nicht erreichbar: {exc}") from exc


def gitlab_create_issue(project_id, title, description="", labels=(), assign_me=True):
    """Creates an issue in your GitLab (only on an explicit click in the GitLab tab)."""
    title = " ".join(str(title).split())
    if not title:
        raise ValueError("Titel fehlt")
    project_id = int(project_id)
    settings = _gitlab_ready()
    allowed = {p["id"] for p in gitlab_projects()}
    if project_id not in allowed:
        raise ValueError("Projekt nicht in deiner Projektliste")
    payload = {"title": title[:255], "description": str(description or "")[:20000]}
    labels = [l for l in labels if isinstance(l, str) and l.strip()]
    if labels:
        payload["labels"] = ",".join(labels)
    if assign_me:
        payload["assignee_ids"] = [_gitlab("/api/v4/user", settings, max_age=3600).get("id")]
    raw = _gitlab_post(f"/api/v4/projects/{project_id}/issues", payload, settings)
    for key in [k for k in _gitlab_cache if "/issues?" in k[1]]:
        _gitlab_cache.pop(key, None)  # lists show the new issue right away
    item = _item(raw, "issue", "neu")
    item["project"] = re.split(r"[#!]", item["ref"])[0]
    return item


def link_todo(ref, url, short, today=None):
    """Append '[[url|short]]' to a todo (after creating an issue from it)."""
    todo = find(ref)
    if url in todo[3]:
        return
    markers = tm.parse_markers(todo[3])
    day, body = tm.split_date(markers.body, today or date.today())
    body = f"{body} [[{url}|{short}]]"
    tm.rewrite_todo(todo, text=tm.set_date(tm.compose(markers.important, markers.urgent, markers.delegated, body),
                                           day, today or date.today()))


# ── writing ────────────────────────────────────────────────────────────────────

def find(ref):
    path = files_by_name().get(ref.get("file"))
    if path is None:
        raise Conflict("Datei nicht gefunden")
    todo = tm.fresh((path, int(ref.get("line", -1)), "", ref.get("text", "")))
    if todo is None:
        raise Conflict("Das Todo hat sich inzwischen geändert")
    return todo


def _changed_text(todo, changes, today):
    """New todo text for marker / date / body changes (None if the text stays)."""
    text = None
    if {"important", "urgent", "delegated", "date", "body"} & set(changes):
        markers = tm.parse_markers(todo[3])
        day, body = tm.split_date(markers.body, today)
        if "body" in changes:
            new_body = " ".join(str(changes["body"]).split())
            if not new_body:
                raise ValueError("empty text")
            typed = tm.parse_markers(tm.normalize_dates(new_body, today))
            typed_day, body = tm.split_date(typed.body, today)
            day = typed_day or day
        if "date" in changes:
            day = date.fromisoformat(changes["date"]) if changes["date"] else None
        flags = {k: bool(changes.get(k, getattr(markers, k))) for k in tm.MARKERS}
        text = tm.set_date(tm.compose(flags["important"], flags["urgent"], flags["delegated"], body), day, today)
    return text


def update(ref, changes, today=None):
    """changes: status, important, urgent, delegated, date ('YYYY-MM-DD' or None), body."""
    today = today or date.today()
    todo = find(ref)
    status = changes.get("status")
    if status is not None and status not in tm.PROGRESS:
        raise ValueError("unknown status")
    tm.rewrite_todo(todo, status=status, text=_changed_text(todo, changes, today))


def update_many(items, today=None):
    """Several updates in one go (one undo step); todos changed meanwhile are skipped. → count."""
    done = 0
    for item in items:
        try:
            update(item.get("ref") or {}, item.get("changes") or {}, today)
            done += 1
        except Conflict:
            continue
    return done


def _block(lines, idx):
    """The todo line plus the more indented lines right below it (its steps)."""
    indent = len(lines[idx]) - len(lines[idx].lstrip())
    end = idx + 1
    while end < len(lines) and lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) > indent:
        end += 1
    return idx, end


def delete_todo(ref):
    """Remove one todo (with its steps) from its file."""
    todo = find(ref)
    lines = th.load_todos_from_file(todo[0])[1]
    start, end = _block(lines, todo[1])
    del lines[start:end]
    with open(todo[0], "w") as handle:
        handle.writelines(lines)


def move_todo(ref, target_file, changes=None, today=None):
    """Move a todo (with its steps) to another page's '== Todos ==' section, optionally changing it on the way."""
    today = today or date.today()
    changes = changes or {}
    todo = find(ref)
    target = files_by_name().get(target_file)
    if target is None:
        raise Conflict("Zieldatei nicht gefunden")
    if os.path.realpath(target) == os.path.realpath(todo[0]):
        update(ref, changes, today)
        return
    text = _changed_text(todo, changes, today) or todo[3]
    status = changes.get("status") or todo[2]
    lines = th.load_todos_from_file(todo[0])[1]
    start, end = _block(lines, todo[1])
    indent = len(lines[start]) - len(lines[start].lstrip())
    steps = [l[indent:] if l[:indent].strip() == "" else l.lstrip() for l in lines[start + 1:end]]
    tm.append_todo(target, text)
    moved = [t for t in th.load_todos_from_file(target)[0] if t[3] == text][-1]
    if status != " ":
        tm.rewrite_todo(moved, status=status)
    if steps:
        target_lines = th.load_todos_from_file(target)[1]
        target_lines[moved[1] + 1:moved[1] + 1] = [s if s.endswith("\n") else s + "\n" for s in steps]
        with open(target, "w") as handle:
            handle.writelines(target_lines)
    del lines[start:end]
    with open(todo[0], "w") as handle:
        handle.writelines(lines)


def _cut_block(lines, idx):
    """Remove a todo with its steps from lines. → (start, end, block lines without the todo's own indent)."""
    start, end = _block(lines, idx)
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = [l[indent:] if l[:indent].strip() == "" else l.lstrip() for l in lines[start:end]]
    del lines[start:end]
    return start, end, [l if l.endswith("\n") else l + "\n" for l in block]


def _paste_block(lines, at, block, indent):
    if at > 0 and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    lines[at:at] = [indent + l for l in block]


def nest_todo(ref, parent_ref):
    """Make a todo (with its steps) the last step of another todo, also across files."""
    todo, parent = find(ref), find(parent_ref)
    same = os.path.realpath(todo[0]) == os.path.realpath(parent[0])
    lines = th.load_todos_from_file(todo[0])[1]
    start, end = _block(lines, todo[1])
    if same and start <= parent[1] < end:
        raise ValueError("Ein Todo kann nicht unter sich selbst oder einen eigenen Schritt")
    start, end, block = _cut_block(lines, todo[1])
    if same:
        target_lines, parent_idx = lines, parent[1] - (end - start if parent[1] > start else 0)
    else:
        with open(todo[0], "w") as handle:
            handle.writelines(lines)
        target_lines, parent_idx = th.load_todos_from_file(parent[0])[1], parent[1]
    indent = re.match(r"[ \t]*", target_lines[parent_idx]).group(0)
    _paste_block(target_lines, _block(target_lines, parent_idx)[1], block, indent + "    ")
    with open(parent[0], "w") as handle:
        handle.writelines(target_lines)


def _section_range(lines, title):
    """(heading index, end) of '== title ==', end = next '=' / '==' heading or end of file; None if missing."""
    head = next((i for i, l in enumerate(lines) if (m := HEADING_RE.match(l)) and len(m.group(1)) == 2
                 and m.group(2) == title), None)
    if head is None:
        return None
    end = head + 1
    while end < len(lines) and not tm.TOP_HEADING_RE.match(lines[end]):
        end += 1
    return head, end


def move_to_section(ref, title, after="Todos"):
    """Move a todo (with its steps) to the end of '== title ==' in its own file, as a top-level todo.
    A missing section is created right after '== after ==' (else at the end of the file). → new ref."""
    todo = find(ref)
    lines = th.load_todos_from_file(todo[0])[1]
    if line_meta(lines).get(todo[1], (None,))[0] == title and line_meta(lines)[todo[1]][2] is None:
        return ref
    _, _, block = _cut_block(lines, todo[1])
    found = _section_range(lines, title)
    if found is None:
        anchor = _section_range(lines, after)
        at = anchor[1] if anchor else len(lines)
        if at > 0 and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        new = ([] if at == 0 or not lines[at - 1].strip() else ["\n"]) + [f"== {title} ==\n"]
        if at < len(lines):
            new.append("\n")
        lines[at:at] = new
        found = _section_range(lines, title)
    head, end = found
    while end > head + 1 and not lines[end - 1].strip():
        end -= 1
    _paste_block(lines, end, block, "")
    with open(todo[0], "w") as handle:
        handle.writelines(lines)
    return {"file": ref.get("file"), "line": end, "text": todo[3]}


def shift_todo(ref, step):
    """Swap a todo (with its steps) with the previous (step -1) or next (+1) todo on its level in its section."""
    todo = find(ref)
    lines = th.load_todos_from_file(todo[0])[1]
    meta = line_meta(lines)
    section, _, parent = meta[todo[1]]
    siblings = [i for i, (s, _, p) in sorted(meta.items()) if s == section and p == parent]
    pos = siblings.index(todo[1])
    if not 0 <= pos + step < len(siblings):
        return False
    first, second = sorted((todo[1], siblings[pos + step]))
    a, b = _block(lines, first), _block(lines, second)
    lines[a[0]:b[1]] = lines[b[0]:b[1]] + lines[a[1]:b[0]] + lines[a[0]:a[1]]
    with open(todo[0], "w") as handle:
        handle.writelines(lines)
    return True


def unnest_todo(ref):
    """Turn a step back into a todo on its parent's level, right below the parent (and its other steps)."""
    todo = find(ref)
    lines = th.load_todos_from_file(todo[0])[1]
    parent = line_meta(lines).get(todo[1], (None, 0, None))[2]
    if parent is None:
        raise ValueError("Das Todo ist kein Schritt")
    parent_end = _block(lines, parent)[1]
    start, end, block = _cut_block(lines, todo[1])
    indent = re.match(r"[ \t]*", lines[parent]).group(0)
    _paste_block(lines, parent_end - (end - start), block, indent)
    with open(todo[0], "w") as handle:
        handle.writelines(lines)


# ── auto archive & undo ────────────────────────────────────────────────────────

_last_auto_archive = {"at": 0.0}


def auto_archive(today=None, every=1800):
    """Done todos ticked off more than auto_archive_days ago go to history.wiki (checked at most every 30 min)."""
    days = config()["auto_archive_days"]
    if days <= 0 or time.time() - _last_auto_archive["at"] < every:
        return 0
    _last_auto_archive["at"] = time.time()
    today = today or date.today()
    old = [t for t in tm.load_todos(tm.wiki_files())
           if tm.is_done(t[2]) and (at := tm.split_done(t[3])[0]) and (today - at.date()).days >= days]
    return tm.archive_done(old, today) if old else 0


def snapshot():
    """Contents of all wiki pages (incl. diary and history), to undo one write."""
    files = {}
    for path in glob.glob(os.path.join(th.VIMWIKI_DIR, "**", "*.wiki"), recursive=True):
        if "public_html" in path:
            continue
        try:
            with open(path) as handle:
                files[path] = handle.read()
        except OSError:
            continue
    return files


_undo = []  # [{id, label, changes: {path: (before, after)}}], newest last


def record_undo(before, after, label):
    changes = {p: (before.get(p), after.get(p)) for p in set(before) | set(after) if before.get(p) != after.get(p)}
    if not changes:
        return None
    entry_id = f"u{int(time.time() * 1000)}"
    _undo.append({"id": entry_id, "label": label, "changes": changes})
    del _undo[:-30]
    return entry_id


def undo(entry_id):
    """Put the files back as they were before that write, if nobody changed them since."""
    entry = next((e for e in _undo if e["id"] == entry_id), None)
    if entry is None:
        raise Conflict("nicht mehr rückgängig zu machen")
    for path, (_, after) in entry["changes"].items():
        try:
            with open(path) as handle:
                current = handle.read()
        except OSError:
            current = None
        if current != after:
            raise Conflict(f"{os.path.basename(path)} wurde inzwischen geändert, Rückgängig geht nicht mehr")
    for path, (before, _) in entry["changes"].items():
        if before is None:
            os.remove(path)
        else:
            with open(path, "w") as handle:
                handle.write(before)
    _undo.remove(entry)
    return entry["label"]


def add_todo(file_name, text, today=None):
    today = today or date.today()
    path = files_by_name().get(file_name)
    if path is None:
        raise Conflict("Datei nicht gefunden")
    text = " ".join(tm.normalize_dates(text, today).split())
    if not text:
        raise ValueError("empty text")
    tm.append_todo(path, text)
    return text


def add_note(target, text, today=None):
    """One line, or several (the first carries the time, the rest is indented below it)."""
    text = "\n".join(" ".join(line.split()) for line in str(text).splitlines() if line.strip())
    if not text:
        raise ValueError("empty text")
    if target == tm.DIARY:
        tm.add_note(tm.diary_file(today or date.today()), text, diary=True)
        return
    path = files_by_name().get(target)
    if path is None:
        raise Conflict("Datei nicht gefunden")
    tm.add_note(path, text)


def add_subtasks(ref, steps):
    steps = [" ".join(s.split()) for s in steps if s and s.strip()]
    if steps:
        tm.insert_subtasks(find(ref), steps)
    return len(steps)


def done_away(refs, archive, today=None):
    todos = []
    for ref in refs:
        try:
            todos.append(find(ref))
        except Conflict:
            continue
    return tm.archive_done(todos, today) if archive else tm.delete_done(todos)


def page_path(name):
    """A page the 'open in vim' button may open: a wiki file, today's diary or the history."""
    if name == tm.DIARY:
        return tm.diary_file(date.today())
    if name == tm.HISTORY_NAME:
        return tm.history_file()
    return files_by_name().get(name)


# ── gemma ──────────────────────────────────────────────────────────────────────

def llm_parse(text, current, today=None):
    today = today or date.today()
    names = list(files_by_name())
    result = llm.parse_entry(text, names, current if current in names else None, today)
    line = tm.compose(result["wichtig"], result["dringend"], False, result["text"])
    day = tm.split_date("@" + result["datum"], today)[0] if result["datum"] else None
    return {"text": tm.set_date(line, day, today) if day else line, "file": result["datei"]}


def llm_day(today=None):
    today = today or date.today()
    todos = [t for t in tm.load_todos(tm.wiki_files()) if not tm.is_done(t[2])]
    planned = [t for t in todos if tm.todo_date(t, today) == today]
    candidates = sorted((t for t in todos if tm.todo_date(t, today) != today),
                        key=lambda t: (tm.todo_date(t, today) is None,
                                       (tm.todo_date(t, today) or today).toordinal(),
                                       not tm.parse_markers(t[3]).urgent, not tm.parse_markers(t[3]).important))[:60]
    try:
        events = events_today(today)
    except Exception:  # the calendar must never break the day plan
        events = []
    picks = llm.suggest_day([tm.describe(t, today) for t in candidates],
                            [tm.describe(t, today) for t in planned], today, events)
    return {"planned": len(planned), "items": [
        {"ref": {"file": tm.category_name(candidates[i][0]), "line": candidates[i][1], "text": candidates[i][3]},
         "label": tm.describe(candidates[i], today), "reason": reason} for i, reason in picks]}


def llm_split(ref):
    """gemma steps for a todo: split it if it has none yet, otherwise extend the existing ones. → (steps, mode)"""
    todo = find(ref)
    body = tm.split_date(tm.split_done(tm.parse_markers(todo[3]).body)[1])[1]
    file_todos, lines = th.load_todos_from_file(todo[0])
    meta = line_meta(lines)
    existing = [tm.split_date(tm.split_done(tm.parse_markers(t[3]).body)[1])[1]
                for t in file_todos if meta.get(t[1], (None, 0, None))[2] == todo[1]]
    if existing:
        return llm.extend_steps(body, existing, tm.category_name(todo[0])), "erweitern"
    return llm.decompose(body, tm.category_name(todo[0])), "zerlegen"


def _steps_of(todo):
    """The steps (child todos) of a todo, as fresh todo tuples."""
    file_todos, lines = th.load_todos_from_file(todo[0])
    meta = line_meta(lines)
    return [t for t in file_todos if meta.get(t[1], (None, 0, None))[2] == todo[1]]


def _ref(todo):
    return {"file": tm.category_name(todo[0]), "line": todo[1], "text": todo[3]}


def _plain(text, today):
    return tm.split_date(tm.split_done(tm.parse_markers(text).body)[1], today)[1]


def llm_assist(ref, instruction, today=None):
    """gemma proposes changes to a todo and its steps from a free instruction. → proposal for the user to confirm."""
    today = today or date.today()
    instruction = " ".join(str(instruction).split())
    if not instruction:
        raise ValueError("Was soll gemma tun?")
    todo = find(ref)
    steps = _steps_of(todo)
    markers = tm.parse_markers(todo[3])
    day = tm.split_date(markers.body, today)[0]
    body = _plain(todo[3], today)
    shown = body + (f" (geplant {day:%d.%m.})" if day else "") + (" [dringend]" if markers.urgent else "") \
        + (" [wichtig]" if markers.important else "") + (" [erledigt]" if tm.is_done(todo[2]) else "")
    r = llm.assist(shown, [(_plain(t[3], today), tm.is_done(t[2])) for t in steps], instruction,
                   tm.category_name(todo[0]), today)
    pick = lambda idx: [{"ref": _ref(steps[i]), "label": _plain(steps[i][3], today)} for i in idx]
    changes = {}
    if r["todo_text"]:
        changes["body"] = r["todo_text"]
    if r["datum"] is not None:
        parsed = tm.split_date("@" + r["datum"], today)[0] if r["datum"] else None
        if r["datum"] == "" or parsed:
            changes["date"] = parsed.isoformat() if parsed else None
    for key, field in (("wichtig", "important"), ("dringend", "urgent")):
        if r[key] is not None and r[key] != getattr(markers, field):
            changes[field] = r[key]
    if r["todo_erledigt"] is not None and r["todo_erledigt"] != tm.is_done(todo[2]):
        changes["status"] = "x" if r["todo_erledigt"] else " "
    return {"explanation": r["erklaerung"], "add": r["neue_schritte"],
            "tick": [p for p in pick(r["abhaken"]) if not tm.is_done(find(p["ref"])[2])],
            "untick": [p for p in pick(r["wieder_oeffnen"]) if tm.is_done(find(p["ref"])[2])],
            "remove": pick(r["entfernen"]), "changes": changes}


def apply_assist(ref, ops, today=None):
    """Apply the confirmed part of a proposal: steps first (tick / untick / remove / add), the todo itself last."""
    today = today or date.today()
    done = 0
    for key, status in (("tick", "x"), ("untick", " ")):
        for step in ops.get(key) or []:
            try:
                update(step, {"status": status}, today)
                done += 1
            except Conflict:
                continue
    for step in ops.get("remove") or []:
        try:
            delete_todo(step)
            done += 1
        except Conflict:
            continue
    todo = find(ref)
    add = [s for s in ops.get("add") or [] if isinstance(s, str) and s.strip()]
    if add:
        tm.insert_subtasks(todo, [" ".join(s.split()) for s in add])
        done += len(add)
    changes = {k: v for k, v in (ops.get("changes") or {}).items() if k in ("body", "date", "important", "urgent", "status")}
    if changes:
        update(_ref(find(ref)), changes, today)
        done += 1
    return done


def llm_ideas(file_name, today=None):
    today = today or date.today()
    path = files_by_name().get(file_name)
    if path is None:
        raise Conflict("Datei nicht gefunden")
    existing = [tm.split_date(tm.parse_markers(t[3]).body, today)[1]
                for t in th.load_todos_from_file(path)[0] if not tm.is_done(t[2])]
    return llm.next_steps(Path(path).read_text(), file_name, existing, today)


def llm_review(today=None):
    """Weekly review from the last 7 days of notes and archived todos."""
    today = today or date.today()
    since = (today - timedelta(days=7)).isoformat()
    notes = [f"{e['date']} {e['source']}: " + " / ".join(l.strip() for l in e["lines"])[:400]
             for e in journal(today) if e["date"] >= since]
    done = [f"{i['project']}: {i['text']}" for i in history_stats(today)["items"] if i["date"] >= since]
    open_todos = [t for t in tm.load_todos(tm.wiki_files()) if not tm.is_done(t[2])]
    overdue = [tm.describe(t, today) for t in open_todos
               if (d := tm.todo_date(t, today)) is not None and d < today]
    return llm.week_review(notes, done, overdue, today)
