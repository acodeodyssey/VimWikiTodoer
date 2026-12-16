"""Optional gemma helpers (ollama) for todo_menu.

Nothing here writes files: every function only returns suggestions, and every
failure (server down, timeout, odd JSON) raises LLMError so the popup can carry on.

    TODO_LLM_URL      default http://localhost:11434
    TODO_LLM_MODEL    default gemma4:12b
    TODO_LLM_TIMEOUT  seconds, default 90 (the first call may have to load the model)
    TODO_SEARCH_URL   SearXNG for the web search (chat_json(search=True)), default http://localhost:8888 ("" = off)
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("TODO_LLM_URL", "http://localhost:11434")
MODEL = os.environ.get("TODO_LLM_MODEL", "gemma4:12b")
TIMEOUT = float(os.environ.get("TODO_LLM_TIMEOUT", "90"))
WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
NOTES_CHARS = 5000  # the server runs with a 4096-token context: keep prompts small
SEARCH_URL = os.environ.get("TODO_SEARCH_URL", "http://localhost:8888")
SEARCH_RESULTS = 5


class LLMError(Exception):
    pass


# ── web search (SearXNG) ──────────────────────────────────────────────

def web_search(query, max_results=SEARCH_RESULTS, timeout=15):
    """SearXNG → one line per hit ('- title: snippet (url)'). Raises LLMError if SearXNG is off or down."""
    if not SEARCH_URL:
        raise LLMError("Websuche aus (TODO_SEARCH_URL leer)")
    query = " ".join(str(query or "").split())
    if not query:
        return "Keine Suchanfrage."
    url = SEARCH_URL.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            results = json.load(response).get("results") or []
    except (OSError, ValueError, AttributeError) as exc:
        raise LLMError(f"Websuche nicht erreichbar: {exc}") from exc
    lines = []
    for hit in results:
        title = " ".join((hit.get("title") or "").split())
        snippet = " ".join((hit.get("content") or "").split())[:250]  # 4096-token context on the server
        if title or snippet:
            lines.append(f"- {title}: {snippet} ({hit.get('url', '')})")
        if len(lines) >= max_results:
            break
    return "\n".join(lines) or "Nichts gefunden."


def _post_message(payload, timeout):
    """→ gemma's message (dict with content, maybe tool_calls)."""
    request = urllib.request.Request(URL.rstrip("/") + "/api/chat", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            message = json.load(response)["message"]
    except urllib.error.HTTPError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise LLMError(f"gemma nicht erreichbar: {exc}") from exc
    if not isinstance(message, dict):
        raise LLMError("gemma: unerwartete Antwort")
    return message


def _as_json(content):
    if isinstance(content, str):  # without JSON mode gemma likes to wrap it in ```json … ```
        content = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content)
    try:
        result = json.loads(content)
    except (ValueError, TypeError) as exc:
        raise LLMError(f"gemma: kein JSON ({exc})") from exc
    if not isinstance(result, dict):
        raise LLMError("gemma: unerwartete Antwort")
    return result


def _post(payload, timeout):
    return _as_json(_post_message(payload, timeout).get("content"))


def _with_think_retry(send, payload):
    while True:
        try:
            return send(payload)
        except urllib.error.HTTPError as exc:
            # models without a thinking switch reject "think": retry once without it
            if exc.code == 400 and payload.pop("think", None) is not None:
                continue
            raise LLMError(f"gemma: HTTP {exc.code}") from exc


SEARCH_PLAN_SYSTEM = (
    "Du entscheidest, ob für die folgende Anfrage eine Internetsuche nötig ist, und formulierst die Suchanfragen. "
    "{today} Dein eigenes Wissen ist veraltet: Für Ereignisse, Nachrichten, Wetter, Preise, Termine, wer gerade "
    "ein Amt hat, aktuelle Zahlen, Recherche oder Dokumentation ist eine Suche nötig. Für Umformulieren, "
    "Zusammenfassen gegebener Texte, Planen oder Fragen zu den mitgegebenen Notizen nicht. "
    "Höchstens 2 kurze Suchanfragen. Antworte nur mit JSON: {{\"suche\": [\"...\"]}} (leere Liste = keine Suche)."
)


def search_queries(user, today=None, timeout=TIMEOUT):
    """gemma decides whether the request needs the web → up to 2 search queries ([] = no search)."""
    from datetime import date
    system = SEARCH_PLAN_SYSTEM.format(today=today_line(today or date.today()))
    payload = {"model": MODEL, "stream": False, "format": "json", "think": False, "options": {"temperature": 0.1},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user[:3000]}]}
    raw = _with_think_retry(lambda p: _post(p, timeout), payload).get("suche")
    return clean_items(raw if isinstance(raw, list) else [], 2)


def chat_json(system, user, timeout=TIMEOUT, search=False):
    """gemma's answer as a dict (JSON mode). search=True: gemma first decides whether to search the web
    (search_queries, on the whole request); a string: decide on that text only (e.g. just the question, without
    the notes that come along). The hits go into the request, with the instruction to name the sources."""
    if search and SEARCH_URL:
        try:
            queries = search_queries(search if isinstance(search, str) else user, timeout=timeout)
        except LLMError:
            queries = []  # no plan: answer without the web
        found = []
        for query in queries:
            try:
                found.append(f"Suche: {query}\n{web_search(query)}")
            except LLMError as exc:
                found.append(f"Suche: {query}\n{exc}")
        if found:
            user = (user + "\n\nErgebnisse einer Internetsuche (nutze sie, erfinde nichts dazu, nenne bei "
                    "Fakten die Quelle):\n" + "\n\n".join(found))
    payload = {"model": MODEL, "stream": False, "format": "json", "think": False,
               "options": {"temperature": 0.3},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    return _with_think_retry(lambda p: _post(p, timeout), payload)


def today_line(today):
    return f"Heute ist {WEEKDAYS[today.weekday()]}, der {today:%d.%m.%Y}."


def clean_items(raw, limit):
    """List of short strings from a model answer: no bullets / checkboxes / numbering, no duplicates."""
    if not isinstance(raw, list):
        raise LLMError("gemma: unerwartete Antwort")
    items = []
    for item in raw:
        if not isinstance(item, str):
            continue
        item = re.sub(r"^\s*(?:[-*•]\s*)?(?:\[[ .oOxX]\]\s*)?(?:\d+[.)]\s*)?", "", item)
        item = " ".join(item.split())[:120]
        if item and item.lower() not in (i.lower() for i in items):
            items.append(item)
    return items[:limit]


def clean_date(value):
    """'26.11.' / '26.11' / '26.11.2026' / '2026-11-26' → 'DD.MM.' or 'DD.MM.YYYY'; else None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value)
    if iso:
        return f"{int(iso.group(3)):02d}.{int(iso.group(2)):02d}.{iso.group(1)}"
    match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?(\d{4})?", value)
    if match:
        return f"{int(match.group(1)):02d}.{int(match.group(2)):02d}.{match.group(3) or ''}"
    return None


# ── 1. free text → todo line ───────────────────────────────────────────────────

def parse_entry(text, categories, current, today):
    """→ {text, datum ('DD.MM.' or None), dringend, wichtig, datei (one of categories or current)}"""
    system = (
        "Du wandelst eine kurze, frei formulierte Todo-Notiz in JSON um. " + today_line(today) + "\n"
        "Felder:\n"
        "- text: das Todo knapp formuliert, Deutsch, ohne Datum und ohne Wörter wie dringend/wichtig\n"
        "- datum: Plantag als \"TT.MM.\" oder null; nur wenn die Notiz einen Zeitbezug hat "
        "(heute, morgen, Wochentag, Datum, \"bis ...\")\n"
        "- dringend: true nur, wenn die Notiz Eile ausdrückt (dringend, asap, sofort, eilig)\n"
        "- wichtig: true nur, wenn die Notiz Wichtigkeit ausdrückt\n"
        f"- datei: der am besten passende Name aus dieser Liste oder null: {json.dumps(categories, ensure_ascii=False)}\n"
        + (f"Aktuell gewählt ist \"{current}\"; nimm das, wenn nichts deutlich besser passt.\n" if current else "")
        + "Antworte nur mit dem JSON-Objekt."
    )
    result = chat_json(system, text)
    body = result.get("text")
    datei = result.get("datei")
    return {
        "text": " ".join(body.split()) if isinstance(body, str) and body.strip() else text,
        "datum": clean_date(result.get("datum")),
        "dringend": result.get("dringend") is True,
        "wichtig": result.get("wichtig") is True,
        "datei": datei if datei in categories else current,
    }


# ── 2. suggest todos for today ─────────────────────────────────────────────────

def suggest_day(candidates, planned, today, events=None):
    """candidates / planned: one-line descriptions; events: today's meetings ('10:00–11:30 Jour fixe').
    → [(index into candidates, reason)]"""
    if not candidates:
        return []
    system = (
        "Du hilfst bei der Tagesplanung. " + today_line(today) + " "
        "Wähle aus der nummerierten Liste offener Todos die aus, die heute am sinnvollsten sind: "
        "überfällige, dringende (!) und wichtige (*) sowie angefangene zuerst. Todos, die schon für einen "
        "späteren Tag geplant sind, nur in Ausnahmefällen vorziehen. Plane realistisch: "
        "insgesamt höchstens 5, und weniger, wenn schon einiges für heute eingeplant ist oder der Tag "
        "voller Termine ist (auch 0 ist erlaubt). "
        "Antworte nur mit JSON: {\"auswahl\": [{\"nr\": <Nummer>, \"grund\": \"<höchstens 8 Wörter>\"}]}"
    )
    user = ("Termine heute:\n" + ("\n".join(f"- {e}" for e in (events or [])[:15]) or "- keine")
            + "\n\nSchon für heute eingeplant:\n" + ("\n".join(f"- {p}" for p in planned) or "- nichts")
            + "\n\nOffene Todos:\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(candidates, start=1)))
    picks = chat_json(system, user).get("auswahl")
    if not isinstance(picks, list):
        raise LLMError("gemma: unerwartete Antwort")
    result, seen = [], set()
    for pick in picks:
        if not isinstance(pick, dict):
            continue
        try:
            index = int(pick.get("nr")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= index < len(candidates) and index not in seen:
            seen.add(index)
            reason = pick.get("grund")
            result.append((index, " ".join(reason.split())[:80] if isinstance(reason, str) else ""))
    return result[:5]


# ── 3. split a todo into steps ─────────────────────────────────────────────────

def decompose(body, category):
    system = (
        "Zerlege das Todo in 3 bis 5 konkrete, kleine Schritte, die man jeweils in unter einer Stunde "
        "schafft. Stichwortform, Deutsch, höchstens 8 Wörter pro Schritt (z. B. \"Folien gliedern\"). "
        "Antworte nur mit JSON: {\"schritte\": [\"...\"]}"
    )
    return clean_items(chat_json(system, f"Projekt: {category}\nTodo: {body}").get("schritte"), 6)


def extend_steps(body, existing, category):
    """More steps for a todo that already has some: only what is still missing."""
    system = (
        "Ein Todo hat schon einige Schritte. Schlage 2 bis 5 weitere konkrete Schritte vor, die noch fehlen "
        "(z. B. Vorbereitung, Abstimmung, Prüfen, Nachbereitung), in sinnvoller Reihenfolge. Wiederhole keine "
        "bestehenden Schritte. Stichwortform, Deutsch, höchstens 8 Wörter pro Schritt. "
        "Antworte nur mit JSON: {\"schritte\": [\"...\"]}"
    )
    user = f"Projekt: {category}\nTodo: {body}\nVorhandene Schritte:\n" + "\n".join(f"- {e}" for e in existing[:20])
    known = {e.lower() for e in existing}
    return [step for step in clean_items(chat_json(system, user).get("schritte"), 6) if step.lower() not in known]


def assist(todo_text, steps, instruction, category, today):
    """Change a todo and its steps the way the user asks. steps: [(text, done)].
    → {neue_schritte, abhaken, wieder_oeffnen, entfernen (step indices), todo_text, datum, wichtig, dringend,
       todo_erledigt, erklaerung} — only what the instruction asks for; nothing is written here."""
    system = (
        "Du änderst ein Todo und seine Schritte genau so, wie der Nutzer es verlangt. " + today_line(today) + "\n"
        "Du bekommst das Todo, seine nummerierten Schritte ([x] = erledigt) und die Anweisung. Gib NUR die "
        "Änderungen zurück, die die Anweisung verlangt; alles andere bleibt null bzw. leer. Neue Schritte: konkret, "
        "Stichwortform, Deutsch, höchstens 8 Wörter, keine Wiederholung bestehender Schritte.\n"
        "Antworte nur mit JSON: {\"neue_schritte\": [\"...\"], \"abhaken\": [Nr], \"wieder_oeffnen\": [Nr], "
        "\"entfernen\": [Nr], \"todo_text\": \"neuer Text\" oder null, \"datum\": \"TT.MM.\" oder \"\" (Datum entfernen) oder null, "
        "\"wichtig\": true/false/null, \"dringend\": true/false/null, \"todo_erledigt\": true/false/null, "
        "\"erklaerung\": \"ein kurzer Satz, was du änderst\"}"
    )
    listing = "\n".join(f"{i}. [{'x' if done else ' '}] {text}" for i, (text, done) in enumerate(steps, start=1)) or "(keine)"
    user = f"Projekt: {category}\nTodo: {todo_text}\nSchritte:\n{listing}\n\nAnweisung: {instruction}"
    result = chat_json(system, user)

    def numbers(key):
        out = []
        for value in result.get(key) or []:
            try:
                index = int(value) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(steps) and index not in out:
                out.append(index)
        return out

    def flag(key):
        value = result.get(key)
        return value if isinstance(value, bool) else None

    known = {text.lower() for text, _ in steps}
    text = result.get("todo_text")
    datum = result.get("datum")
    explanation = result.get("erklaerung")
    return {
        "neue_schritte": [s for s in clean_items(result.get("neue_schritte") or [], 10) if s.lower() not in known],
        "abhaken": numbers("abhaken"), "wieder_oeffnen": numbers("wieder_oeffnen"), "entfernen": numbers("entfernen"),
        "todo_text": " ".join(text.split())[:200] if isinstance(text, str) and text.strip() and text.strip() != todo_text else None,
        "datum": "" if datum == "" else clean_date(datum),
        "wichtig": flag("wichtig"), "dringend": flag("dringend"), "todo_erledigt": flag("todo_erledigt"),
        "erklaerung": " ".join(explanation.split())[:200] if isinstance(explanation, str) else "",
    }


# ── 4. next todos from a project's notes ───────────────────────────────────────

def notes_excerpt(text, limit=NOTES_CHARS):
    """Whole file if small, else beginning + end (logs grow at the top or at the bottom)."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n[…]\n" + text[-half:]


def week_review(notes, done, overdue, today):
    """→ {zusammenfassung: str, naechste_woche: [str]} from a week's notes and archived / overdue todos."""
    system = (
        "Du schreibst einen kurzen, freundlichen Wochenrückblick auf Deutsch. " + today_line(today) + " "
        "Grundlage sind Notizen und erledigte Todos der letzten 7 Tage sowie überfällige Todos. "
        "zusammenfassung: 3 bis 6 Sätze, was passiert ist und was gut lief, ohne zu erfinden. "
        "naechste_woche: höchstens 5 konkrete Schwerpunkte, je höchstens 10 Wörter. "
        "Antworte nur mit JSON: {\"zusammenfassung\": \"...\", \"naechste_woche\": [\"...\"]}"
    )
    user = ("Notizen:\n" + ("\n".join(notes[:40]) or "- keine")
            + "\n\nErledigt (ins Archiv verschoben):\n" + ("\n".join(f"- {d}" for d in done[:60]) or "- nichts")
            + "\n\nÜberfällig:\n" + ("\n".join(f"- {o}" for o in overdue[:30]) or "- nichts"))
    result = chat_json(system, user[:7000])  # 4096-token context
    summary = result.get("zusammenfassung")
    return {"zusammenfassung": " ".join(summary.split()) if isinstance(summary, str) else "",
            "naechste_woche": clean_items(result.get("naechste_woche") or [], 5)}


def do_task(task, context, today):
    """A small task done by gemma (draft, summary, checklist …) → {ergebnis: text}. Nothing is written."""
    system = (
        "Du erledigst eine kleine Aufgabe aus einer Todo-Liste. " + today_line(today) + " "
        "Liefere direkt das Ergebnis (z. B. Mailentwurf, Stichpunkte, Zusammenfassung, Checkliste), "
        "Deutsch, höchstens 250 Wörter, keine Einleitung. Erfinde keine Fakten; wenn Informationen fehlen, "
        "lass Platzhalter wie [Datum] stehen oder sag am Ende kurz, was fehlt. "
        "Sind Ergebnisse einer Internetsuche dabei, nenne die genutzten Quellen (Adresse) kurz am Ende. "
        "Antworte nur mit JSON: {\"ergebnis\": \"...\"} (Zeilenumbrüche als \\n)."
    )
    result = chat_json(system, f"Aufgabe: {task}\n\nKontext:\n{context[:5000]}", search=True)
    text = result.get("ergebnis")
    if not isinstance(text, str) or not text.strip():
        raise LLMError("gemma: kein Ergebnis")
    return {"ergebnis": text.strip()[:4000]}


def next_steps(notes, category, existing, today):
    system = (
        "Du liest Projektnotizen aus einem Vimwiki und schlägst konkrete nächste Todos vor: offene Fragen, "
        "Vereinbarungen, angekündigte Aufgaben. " + today_line(today) + " "
        "Höchstens 6, Deutsch, höchstens 10 Wörter pro Todo. Nichts, was schon als Todo existiert "
        "oder erledigt klingt. Antworte nur mit JSON: {\"todos\": [\"...\"]}"
    )
    user = (f"Projekt: {category}\n\nBestehende offene Todos:\n"
            + ("\n".join(f"- {e}" for e in existing[:40]) or "- keine")
            + "\n\nNotizen:\n" + notes_excerpt(notes))
    return clean_items(chat_json(system, user).get("todos"), 6)
