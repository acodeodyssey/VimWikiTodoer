"""Projects: which wiki pages are projects, their Steckbrief, documents, briefings and agent hand-offs.

A project is a '=== Name ===' heading in index.wiki with exactly one page linked below it.
Its Steckbrief lives at the top of that page as vimwiki definition list lines:

    = DEMO =
    Workspace:: ~/workspace/demo_ws
    Dokumente:: ~/workspace/demo_ws/docs/studie
    GitLab:: group/project
    Board:: https://…
    Agent:: claude (Devcontainer)
    Stichworte:: DEMO, Robotik

Keys may repeat (several workspaces or document folders). Nothing else on the page is touched.
"""
import json
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

import model

tm = model.tm
FIELDS = ["Workspace", "Dokumente", "GitLab", "Board", "Agent", "Stichworte"]
FIELD_RE = re.compile(r"^\s*([A-Za-zÄÖÜäöüß][\w ÄÖÜäöüß-]*?)::\s*(.*?)\s*$")
LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
DOC_EXT = {".pdf", ".doc", ".docx", ".odt", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp",
           ".md", ".txt", ".tex", ".bib", ".png", ".jpg", ".jpeg", ".svg", ".ipynb", ".json", ".yaml", ".yml"}
CLAUDE_TASK = "Claude:"


# ── which pages are projects ───────────────────────────────────────────────────

def projects():
    """[{name, page, exists}] from index.wiki: each '=== Name ===' inside '== Projekte ==' with exactly
    one page link below it (without a '== Projekte ==' section: any such '=== Name ===')."""
    try:
        lines = Path(tm.th.INDEX_FILE).read_text().splitlines()
    except OSError:
        return []
    has_section = any((m := model.HEADING_RE.match(l)) and len(m.group(1)) == 2 and m.group(2).lower() == "projekte"
                      for l in lines)
    found, current, in_projects = [], None, not has_section
    for line in lines + ["= end ="]:
        heading = model.HEADING_RE.match(line)
        if heading:
            level, title = len(heading.group(1)), heading.group(2)
            if current and len(current["links"]) == 1:
                page = current["links"][0]
                found.append({"name": current["name"], "page": page,
                              "exists": os.path.isfile(os.path.join(tm.th.VIMWIKI_DIR, page + ".wiki"))})
            if has_section and level <= 2:
                in_projects = title.lower() == "projekte"
            current = {"name": title, "links": []} if level == 3 and in_projects else None
            continue
        if current is not None:
            for target in LINK_RE.findall(line):
                target = target.strip()
                if target and not target.startswith(("http:", "https:", "file:", "local:")):
                    current["links"].append(target[:-5] if target.endswith(".wiki") else target)
    return found


def page_path(page):
    """Path of a wiki page; refuses anything outside the vimwiki folder."""
    root = os.path.realpath(tm.th.VIMWIKI_DIR)
    path = os.path.realpath(os.path.join(root, str(page) + ".wiki"))
    if not page or os.path.commonpath([path, root]) != root:
        raise ValueError("ungültige Seite")
    return path


def project(page):
    for p in projects():
        if p["page"] == page:
            return p
    raise model.Conflict("keine Projektseite (im Index unter === Name ===)")


# ── Steckbrief ─────────────────────────────────────────────────────────────────

def _intro_end(lines):
    """Index of the first '== … ==' (or lower) heading: the Steckbrief lives before it."""
    for i, line in enumerate(lines):
        heading = model.HEADING_RE.match(line)
        if heading and len(heading.group(1)) >= 2:
            return i
    return len(lines)


def steckbrief(page):
    """{field: [values]} from the page's intro."""
    try:
        lines = Path(page_path(page)).read_text().splitlines()
    except OSError:
        return {}
    result = {}
    for line in lines[:_intro_end(lines)]:
        match = FIELD_RE.match(line)
        if match and match.group(2):
            result.setdefault(match.group(1).strip(), []).append(match.group(2))
    return result


def set_steckbrief(page, fields):
    """Replace the 'Key:: value' lines in the intro; keeps the title and everything else."""
    project(page)
    path = page_path(page)
    fields = {**{k: v for k, v in steckbrief(page).items() if k not in FIELDS}, **fields}  # keep own extra keys
    with open(path) as handle:
        lines = handle.read().splitlines(keepends=True)
    end = _intro_end(lines)
    intro = [l for l in lines[:end] if not FIELD_RE.match(l)]
    block = []
    for key in FIELDS + [k for k in fields if k not in FIELDS]:
        values = fields.get(key) or []
        values = [values] if isinstance(values, str) else values
        for value in values:
            value = " ".join(str(value).split())
            if value:
                block.append(f"{key}:: {value}\n")
    title = next((i for i, l in enumerate(intro) if model.HEADING_RE.match(l)), None)
    at = title + 1 if title is not None else 0
    if block and ((at < len(intro) and intro[at].strip()) or (at >= len(intro) and end < len(lines))):
        block.append("\n")  # keep a blank line between the Steckbrief and what follows
    new_intro = intro[:at] + block + intro[at:]
    with open(path, "w") as handle:
        handle.writelines(new_intro + lines[end:])
    return steckbrief(page)


def create_page(page):
    """New project page (when the index already lists it) with an empty Steckbrief and the usual sections."""
    p = project(page)
    path = page_path(page)
    if os.path.exists(path):
        raise ValueError("Seite gibt es schon")
    with open(path, "w") as handle:
        handle.write(f"= {p['name']} =\n\nWorkspace:: \nDokumente:: \n\n== Todos ==\n\n== Von Claude ==\n\n== Ideen ==\n\n== Notizen ==\n")


def _dirs(info, key):
    out = []
    for value in info.get(key, []):
        path = os.path.realpath(os.path.expanduser(value.strip()))
        if os.path.isdir(path):
            out.append(path)
    return out


def documents(info, limit=30):
    """Most recently changed documents in the Dokumente folders (3 levels deep, hidden/lock files skipped)."""
    found = []
    for root in _dirs(info, "Dokumente"):
        base_depth = root.rstrip(os.sep).count(os.sep)
        for current, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            if current.count(os.sep) - base_depth >= 3:
                dirs[:] = []
            for name in files:
                if name.startswith((".", "~$", ".~lock")) or os.path.splitext(name)[1].lower() not in DOC_EXT:
                    continue
                full = os.path.join(current, name)
                try:
                    mtime = os.path.getmtime(full)
                except OSError:
                    continue
                found.append({"name": name, "rel": os.path.relpath(full, root), "root": root, "mtime": mtime,
                              "ext": os.path.splitext(name)[1].lower().lstrip(".")})
    found.sort(key=lambda d: d["mtime"], reverse=True)
    for doc in found:
        doc["changed"] = datetime.fromtimestamp(doc.pop("mtime")).date().isoformat()
    return found[:limit]


def details(page):
    info = steckbrief(page)
    workspaces = _dirs(info, "Workspace")
    guides = [os.path.join(w, n) for w in workspaces for n in ("CLAUDE.md", "AGENTS.md", "PLANNING.md", "STATUS.md")
              if os.path.isfile(os.path.join(w, n))]
    status = next((g for g in guides if g.endswith("/STATUS.md")), None)
    planning = next((g for g in guides if g.endswith("/PLANNING.md")), None)
    return {"steckbrief": info, "fields": FIELDS, "documents": documents(info), "guides": guides,
            "waiting": model.md_section(status, "Wartet auf deine Entscheidung") if status else "",
            "open": model.md_section(planning, "Gerade offen") if planning else "",
            "workspaces": workspaces, "docdirs": _dirs(info, "Dokumente"),
            "gitlab_url": model.config()["gitlab_url"], "queue_running": bool(queue_session(page))}


def open_target(page, kind, rel=None, index=0):
    """Paths come only from the page's Steckbrief; files only from inside its Dokumente folders."""
    import subprocess
    info = steckbrief(page)
    key = "Dokumente" if kind in ("docs", "file") else "Workspace"
    roots = _dirs(info, key)
    if not roots:
        raise ValueError(f"{key} fehlt im Steckbrief oder existiert nicht")
    root = roots[min(int(index), len(roots) - 1)]
    if kind == "file":
        target = os.path.realpath(os.path.join(root, rel or ""))
        if os.path.commonpath([target, root]) != root or not os.path.isfile(target):
            raise ValueError("Datei liegt nicht im Dokumente-Ordner")
        command = ["xdg-open", target]
    elif kind == "code":
        command = ["code", root]
    elif kind == "terminal":
        command = ["mate-terminal", f"--working-directory={root}"]
    else:
        command = ["xdg-open", root]
    subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return root


# ── briefing & agents ──────────────────────────────────────────────────────────

def _todo_line(t, today):
    markers = tm.parse_markers(t[3])
    done_at, rest = tm.split_done(markers.body)
    day, body = tm.split_date(rest, today)
    flags = [n for n, on in (("dringend", markers.urgent), ("wichtig", markers.important)) if on]
    if day:
        flags.append(f"geplant {day.strftime('%d.%m.%Y')}")
    return f"- [{'x' if tm.is_done(t[2]) else ' '}] {body}" + (f" ({', '.join(flags)})" if flags else "")


def briefing(page, ref=None, today=None):
    """Markdown context for an agent (or any AI tool): project, task, open todos, ideas, recent notes, documents."""
    today = today or date.today()
    path = page_path(page)
    info = steckbrief(page)
    out = [f"# Briefing: {page}" + (" – Aufgabe" if ref else ""), ""]
    if ref:
        todo = model.find(ref)
        markers = tm.parse_markers(todo[3])
        day, body = tm.split_date(tm.split_done(markers.body)[1], today)
        out += ["## Aufgabe", body]
        if day:
            out.append(f"Geplant für {day.strftime('%d.%m.%Y')}.")
        steps = [t for t in model.state(today)["todos"] if t["parent"] == f"{page}:{todo[1]}"]
        if steps:
            out += ["", "Schritte:"] + [f"- [{'x' if s['done'] else ' '}] {s['body']}" for s in steps]
        links = model.GITLAB_LINK_RE.findall(todo[3])
        if links:
            out += ["", "Verknüpft: " + ", ".join(links)]
        out.append("")
    out.append("## Projekt")
    for key in FIELDS:
        for value in info.get(key, []):
            out.append(f"- {key}: {value}")
    guides = details(page)["guides"]
    if guides:
        out.append("- Im Workspace zuerst lesen: " + ", ".join(guides))
    out.append(f"- Wiki-Seite: {path}")
    todos = [t for t in tm.th.load_todos_from_file(path)[0] if not tm.is_done(t[2])]
    if todos:
        out += ["", f"## Offene Todos ({len(todos)})"] + [_todo_line(t, today) for t in todos[:15]]
    sections = {s["title"]: s["lines"] for s in model.sections(path)}
    ideas = [l for l in sections.get("Ideen", []) if l.strip()]
    if ideas:
        out += ["", "## Ideen"] + ideas[:20]
    notes = [e for e in model.journal(today) if e["source"] == page][:3]
    if notes:
        out += ["", "## Letzte Notizen"]
        for entry in notes:
            out += [f"### {entry['date']}"] + entry["lines"][:12]
    docs = documents(info, limit=10)
    if docs:
        out += ["", "## Zuletzt geänderte Dokumente"] + [f"- {d['rel']} ({d['changed']})" for d in docs]
    return "\n".join(out).strip() + "\n"


def claude_prompt(page, wiki=None):
    """Instruction for Claude Code in the project's workspace: work the '-> Claude:' todos."""
    if wiki is None:
        info = steckbrief(page)
        container = any("devcontainer" in a.lower() for a in info.get("Agent", []))
        wiki = f"/vimwiki/{page}.wiki" if container else os.path.join(os.path.expanduser("~/vimwiki"), page + ".wiki")
    return (
        f"Deine Aufträge stehen in {wiki}: alle offenen Todos der Form `- [ ] -> Claude: …`.\n"
        "Arbeite sie nacheinander ab (zuerst `!`, dann `*`). Regeln für die Wiki-Datei:\n"
        "- Ist ein Auftrag erledigt: Checkbox auf `[x]` setzen und am Zeilenende ` ✓TT.MM.JJJJ HH:MM` anhängen.\n"
        "- Eingerückte Unter-Todos eines Auftrags gehören dazu: erledigte genauso abhaken; den Auftrag erst, "
        "wenn alle Unter-Todos erledigt sind.\n"
        "- Rückfragen oder Dinge, die ich tun muss: als `- [ ] …` unter `== Von Claude ==` eintragen "
        "(Abschnitt anlegen, falls er fehlt), den Auftrag offen lassen.\n"
        "- Nur diese Zeilen ändern, sonst nichts auf der Seite; nichts umformatieren.\n"
        "Fang mit einer kurzen Liste der offenen Aufträge an und frag nach, bevor du größere Änderungen machst.\n"
    )


# ── Claude Code launcher ───────────────────────────────────────────────────────

def _version_key(path):
    match = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def host_claude():
    """The claude CLI on the host: on PATH, else the binary shipped with the VS Code extension."""
    import glob
    import shutil
    found = shutil.which("claude")
    if found:
        return found
    candidates = glob.glob(os.path.expanduser("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    return max(candidates, key=_version_key) if candidates else None


def _docker(*args, timeout=8):
    import subprocess
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def find_container(host_path):
    """Running container with a bind mount that contains host_path → (id, path inside, wiki path inside or None)."""
    import json as _json
    host_path = os.path.realpath(host_path)
    wiki_real = os.path.realpath(tm.th.VIMWIKI_DIR)
    for cid in _docker("ps", "-q").split():
        try:
            mounts = _json.loads(_docker("inspect", "--format", "{{json .Mounts}}", cid) or "[]")
        except ValueError:
            continue
        inside, wiki_inside = None, None
        for m in mounts:
            if m.get("Type") != "bind":
                continue
            src = os.path.realpath(m.get("Source", ""))
            if host_path == src or host_path.startswith(src + os.sep):
                inside = m["Destination"] + host_path[len(src):]
            if wiki_real == src:
                wiki_inside = m["Destination"]
        if inside:
            return cid, inside, wiki_inside
    return None


def container_claude(cid):
    out = _docker("exec", cid, "sh", "-c",
                  "command -v claude || ls -d /root/.vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude "
                  "/home/*/.vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null")
    found = [line.strip() for line in out.splitlines() if line.strip()]
    return max(found, key=_version_key) if found else None


RULES = (
    "Regeln für die Wiki-Datei:\n"
    "- Ist ein Auftrag erledigt: bei genau dieser Zeile `[ ]` durch `[x]` ersetzen und ` ✓TT.MM.JJJJ HH:MM` (jetzt) anhängen.\n"
    "- Brauchst du etwas von mir, um weiterzumachen: den Auftrag offen lassen und eine Zeile `- [ ] …` unter "
    "`== Von Claude ==` eintragen (Abschnitt anlegen, falls er fehlt).\n"
    "- Sonst nichts auf der Seite ändern, nichts umformatieren.\n"
    "Frag nach, bevor du größere Änderungen am Code machst."
)


def chat_prompt(page, wiki_path, today=None):
    """Opening message for a free Claude session in the project's workspace: the briefing, then wait for me."""
    return (f"Wir arbeiten im Projekt {page} (Wiki-Seite: {wiki_path}). Hier der Projektkontext aus meinem Todo-Board.\n"
            "Lies ihn und die Agent-Anleitungen im Workspace, fass in 2–3 Sätzen zusammen, wo das Projekt steht, "
            "und warte dann auf meine Anweisungen. Ändere noch nichts.\n\n"
            f"Kontext:\n{briefing(page, None, today)[:3500]}")


STEP_RULES = (
    "- Unter-Todos (die eingerückten `[ ]`-Zeilen unter dem Auftrag) sind Teil des Auftrags. Leg zuerst eine "
    "sinnvolle Reihenfolge fest (sie muss nicht die im Wiki sein) und arbeite sie darin ab. Jedes Unter-Todo, "
    "sobald es erledigt ist, sofort auf `[x]` setzen und ` ✓TT.MM.JJJJ HH:MM` anhängen, nicht erst am Ende. "
    "Den Auftrag selbst erst abhaken, wenn alle Unter-Todos erledigt sind; was offen bleibt, bleibt `[ ]`.\n"
)


def task_prompt(page, ref, wiki_path, today=None):
    todo = model.find(ref)
    body = tm.split_date(tm.split_done(tm.parse_markers(todo[3]).body)[1], today or date.today())[1]
    context = briefing(page, ref, today)
    lines = tm.th.load_todos_from_file(todo[0])[1]
    start, end = model._block(lines, todo[1])
    block = [l.rstrip("\n") for l in lines[start:end]]
    where = (f"Er steht in {wiki_path} als Zeile `- [ ] {todo[3]}`." if len(block) == 1 else
             f"Er steht in {wiki_path}, mit seinen Unter-Todos:\n```\n" + "\n".join(block) + "\n```")
    rules = RULES if len(block) == 1 else RULES.replace("- Brauchst du", STEP_RULES + "- Brauchst du", 1)
    return (f"Auftrag aus meinem Todo-Board (Projekt {page}):\n{body.removeprefix(CLAUDE_TASK).strip()}\n\n"
            f"{where}\n\n{rules}\n\nKontext:\n{context[:3500]}")


CLAUDE_ARGS = ["--effort", "medium"]  # tasks from the board run at medium effort

PANE_SCRIPT = ('p=$(cat "$1"); rm -f "$1"; shift; "$@" "$p"; '
               'printf "\\n[Claude beendet, Enter schließt dieses Pane] "; read _')


TMUX_SOCKET = []  # e.g. ["-L", "test"] to talk to another tmux server (tests)


def _tmux(*args):
    import subprocess
    try:
        result = subprocess.run(["tmux", *TMUX_SOCKET, *args], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def tmux_session():
    """The tmux session you are looking at (an attached client, e.g. the one in Guake), or None."""
    clients = _tmux("list-clients", "-F", "#{client_session}")
    return clients.splitlines()[0] if clients else None


def _show_guake():
    import subprocess
    try:
        subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.guake3.RemoteControl",
                        "/org/guake3/RemoteControl", "org.guake3.RemoteControl.show"], timeout=3, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def open_claude_terminal(title, cwd, argv, prompt, info=None):
    """Run `argv + [prompt]` where you can watch it: a new pane in the tmux window 'claude' of your attached
    session (Guake drops down), else a separate terminal window. → where it runs; info['pane'] = tmux pane id."""
    import subprocess
    session = tmux_session()
    if session:
        folder = Path.home() / ".cache" / "todo_web" / "prompts"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        prompt_file = folder / f"{int(time.time() * 1000)}.txt"
        prompt_file.write_text(prompt)
        prompt_file.chmod(0o600)
        command = ["sh", "-c", PANE_SCRIPT, "sh", str(prompt_file), *argv]
        windows = _tmux("list-windows", "-t", session, "-F", "#{window_name}\t#{window_id}") or ""
        window = next((line.split("\t")[1] for line in windows.splitlines() if line.split("\t")[0] == "claude"), None)
        if window:
            pane = _tmux("split-window", "-t", window, "-c", cwd, "-P", "-F", "#{pane_id}", *command)
        else:
            pane = _tmux("new-window", "-d", "-t", f"{session}:", "-n", "claude", "-c", cwd, "-P", "-F", "#{pane_id}", *command)
            window = _tmux("display-message", "-p", "-t", pane, "#{window_id}") if pane else None
        if pane and window:
            _tmux("select-pane", "-t", pane, "-T", title)
            _tmux("set-option", "-w", "-t", window, "pane-border-status", "top")
            _tmux("set-option", "-w", "-t", window, "pane-border-format", " #{pane_title} ")
            _tmux("set-option", "-w", "-t", window, "automatic-rename", "off")
            _tmux("select-layout", "-t", window, "tiled")
            _tmux("select-window", "-t", window)
            _tmux("select-pane", "-t", pane)
            _show_guake()
            if info is not None:
                info["pane"] = pane
            return "in tmux (Fenster „claude“)"
        prompt_file.unlink(missing_ok=True)  # tmux refused: fall back to a terminal window
    subprocess.Popen(["mate-terminal", "--title", title, f"--working-directory={cwd}", "-x", *argv, prompt],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return "in einem neuen Terminal"


def claude_launch(page, ref=None, chat=False, queue=False):
    """Start Claude Code on one task (ref), on all open Claude tasks of the page, or (chat) as a free session
    with the project's briefing, in the project's workspace: inside a running devcontainer that contains it,
    else on the host. → {where, workspace}"""
    info = steckbrief(page)
    workspaces = _dirs(info, "Workspace")
    if not workspaces:
        raise ValueError("Workspace fehlt im Steckbrief")
    workspace = workspaces[0]
    # a running devcontainer that contains the workspace is used automatically; 'Agent:: claude (Host)' opts out
    host_only = any("host" in a.lower() for a in info.get("Agent", []))
    wants_container = any("devcontainer" in a.lower() for a in info.get("Agent", []))
    container = None if host_only else find_container(workspace)
    if container:
        cid, inside, wiki_inside = container
        binary = container_claude(cid)
        if not binary:
            raise ValueError("im Devcontainer ist kein claude zu finden")
        wiki = f"{wiki_inside}/{page}.wiki" if wiki_inside else page_path(page)
        argv = ["docker", "exec", "-it", "-w", inside, cid, binary, *CLAUDE_ARGS]
        place = "im Devcontainer"
    else:
        binary = host_claude()
        if not binary:
            raise ValueError("Claude Code nicht gefunden (VS Code-Erweiterung oder claude im PATH)")
        wiki = os.path.join(os.path.expanduser("~/vimwiki"), page + ".wiki")
        argv = [binary, *CLAUDE_ARGS]
        place = "auf dem Host" + (" (Devcontainer läuft nicht)" if wants_container else "")
    prompt = (queue_prompt(page, wiki) if queue else chat_prompt(page, wiki) if chat
              else task_prompt(page, ref, wiki) if ref else claude_prompt(page, wiki))
    info = {}
    where = open_claude_terminal(f"Claude · {page}" + (" · Warteschlange" if queue else ""), workspace, argv, prompt, info)
    return {"where": f"{place}, {where}", "workspace": workspace, "pane": info.get("pane")}


# ── Claude queue: '== Claude-Warteschlange ==' on the project page, one Claude session per project ─────────

QUEUE = "Claude-Warteschlange"
QUEUE_PANES = Path.home() / ".cache" / "todo_web" / "queue_panes.json"


def queue_prompt(page, wiki_path, today=None):
    return (
        f"Warteschlange aus meinem Todo-Board (Projekt {page}). Deine Aufträge stehen in {wiki_path} unter "
        f"`== {QUEUE} ==`: jede nicht eingerückte offene Zeile `- [ ] -> Claude: …` dort ist ein Auftrag, die "
        "eingerückten Zeilen darunter sind seine Schritte.\n\n"
        "So gehst du vor:\n"
        "1. Lies die offenen Aufträge, die Agent-Anleitungen im Workspace und was du sonst brauchst. Mach dann einen "
        "Plan: in welcher Reihenfolge die Aufträge drankommen (die Reihenfolge in der Warteschlange ist meine "
        "Priorität; weich nur ab, wenn eine Abhängigkeit es verlangt), welche unabhängig voneinander sind und "
        "parallel laufen, in welcher Reihenfolge du die Schritte jedes Auftrags erledigst und welche Änderungen "
        "größer werden. Zeig mir den Plan kurz und warte auf mein OK. Das ist die einzige Freigabe: danach "
        "arbeitest du durch und fragst nur noch, wenn etwas unklar ist oder deutlich größer wird als geplant.\n"
        "2. Unabhängige Aufträge erledigst du parallel mit Subagents (Agent-Tool). Ändern mehrere davon Code im "
        "selben Repository, bekommt jeder einen eigenen Git-Worktree (isolation: \"worktree\"); die Ergebnisse "
        "führst du danach zusammen. Abhängige Aufträge nacheinander. Gib jedem Subagent seinen Auftrag, die "
        "Schritte und die Wiki-Regeln unten mit.\n"
        "3. Die Schritte eines Auftrags in der geplanten Reihenfolge abarbeiten und jeden sofort abhaken, wenn er "
        "erledigt ist, damit ich den Fortschritt im Board sehe.\n"
        "4. Kommt ein Auftrag ohne mich nicht weiter: Frage unter `== Von Claude ==` eintragen, den Auftrag offen "
        "lassen und mit den anderen weitermachen.\n"
        "5. Sind alle durch: die Wiki-Datei neu lesen. Neue Aufträge in der Warteschlange gleich mit erledigen "
        "(Plan dafür kurz nennen; nur bei größeren Änderungen auf mein OK warten). Danach eine kurze "
        "Zusammenfassung und warten. Schreibe ich dir „Neu in der Warteschlange: …“, nimm es in den Plan auf.\n\n"
        "Regeln für die Wiki-Datei:\n"
        "- Ist ein Auftrag oder Schritt erledigt: bei genau dieser Zeile `[ ]` durch `[x]` ersetzen und "
        "` ✓TT.MM.JJJJ HH:MM` (jetzt) anhängen. Einen Auftrag erst, wenn alle seine Schritte erledigt sind.\n"
        "- Die Datei wird von mehreren geändert (Subagents, ich in vim, das Board): direkt vor jeder Änderung neu "
        "lesen und nur die eine Zeile ersetzen, nie die ganze Datei neu schreiben.\n"
        "- Sonst nichts auf der Seite ändern, nichts umsortieren oder umformatieren.\n\n"
        f"Kontext:\n{briefing(page, None, today)[:3500]}")


def _queue_panes():
    try:
        return json.loads(QUEUE_PANES.read_text())
    except (OSError, ValueError):
        return {}


def queue_session(page):
    """The tmux pane of the page's running queue session, or None (gone, or Claude ended: the pane then waits in sh)."""
    pane = _queue_panes().get(page)
    if not pane:
        return None
    command = _tmux("display-message", "-p", "-t", pane, "#{pane_current_command}")
    return pane if command and command not in ("sh", "bash", "zsh") else None


def queue_start(page):
    """One Claude session for the page's queue. → {where, workspace}"""
    if queue_session(page):
        raise ValueError("die Warteschlange läuft schon")
    if not any(t["section"] == QUEUE and not t["done"] and not t["parent"]
               for t in model.state()["todos"] if t["file"] == page):
        raise ValueError("die Warteschlange ist leer")
    started = claude_launch(page, queue=True)
    panes = _queue_panes()
    if started.get("pane"):
        panes[page] = started["pane"]
    else:
        panes.pop(page, None)
    QUEUE_PANES.parent.mkdir(parents=True, exist_ok=True)
    QUEUE_PANES.write_text(json.dumps(panes))
    return started


def enqueue(ref, today=None):
    """Mark a todo for Claude and put it at the end of its page's queue. A running queue session is told,
    otherwise the queue starts. → status"""
    ref = model.move_to_section(to_claude(ref), QUEUE)
    page = ref["file"]
    pane = queue_session(page)
    if not pane:  # nothing running: start the queue now (Claude shows its plan first and waits for the OK)
        try:
            return "Claude startet " + queue_start(page)["where"]
        except ValueError as exc:
            return f"eingereiht, Claude startet nicht: {exc}"
    body = tm.split_date(tm.parse_markers(ref["text"]).body, today or date.today())[1]
    _tmux("send-keys", "-t", pane, "-l", f"Neu in der Warteschlange: {body.removeprefix(CLAUDE_TASK).strip()}")
    _tmux("send-keys", "-t", pane, "Enter")
    return "an die laufende Sitzung geschickt"


def dequeue(ref):
    """Back to '== Todos ==' (stays '-> Claude:')."""
    model.move_to_section(ref, "Todos")


def to_claude(ref):
    """Mark a todo as a task for Claude: '-> Claude: text' (shows up in Kanban 'Wartet →'). → its new ref."""
    todo = model.find(ref)
    markers = tm.parse_markers(todo[3])
    body = markers.body if markers.body.startswith(CLAUDE_TASK) else f"{CLAUDE_TASK} {markers.body}"
    text = tm.compose(markers.important, markers.urgent, True, body)
    if text != todo[3]:
        tm.rewrite_todo(todo, text=text)
    return {"file": tm.category_name(todo[0]), "line": todo[1], "text": text}


def gemma_task(ref, today=None):
    today = today or date.today()
    todo = model.find(ref)
    page = tm.category_name(todo[0])
    task = tm.split_date(tm.split_done(tm.parse_markers(todo[3]).body)[1], today)[1]
    try:
        context = briefing(page, ref, today)
    except (OSError, ValueError, model.Conflict):
        context = ""
    return model.llm.do_task(task, context, today)
