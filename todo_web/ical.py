"""Read-only calendar from ICS (Outlook/Exchange 'publish calendar' link or an exported .ics file).

Only the standard library and python-dateutil: recurring events (RRULE), EXDATE, moved or cancelled
single occurrences (RECURRENCE-ID), all-day events and Windows time zone names are handled.
"""
import os
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr


def _local_zone():
    name = os.environ.get("TODO_TZ")
    if not name:
        try:
            with open("/etc/timezone") as handle:
                name = handle.read().strip()
        except OSError:
            name = "Europe/Berlin"
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Europe/Berlin")


LOCAL = _local_zone()
# Exchange writes Windows zone names (and defines them in VTIMEZONE); map the usual ones to IANA
WINDOWS_ZONES = {
    "W. Europe Standard Time": "Europe/Berlin", "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
    "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik",
    "FLE Standard Time": "Europe/Kiev", "GTB Standard Time": "Europe/Bucharest",
    "E. Europe Standard Time": "Europe/Chisinau", "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul", "Israel Standard Time": "Asia/Jerusalem",
    "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles",
    "Tokyo Standard Time": "Asia/Tokyo", "China Standard Time": "Asia/Shanghai",
    "India Standard Time": "Asia/Kolkata", "Singapore Standard Time": "Asia/Singapore",
    "AUS Eastern Standard Time": "Australia/Sydney", "UTC": "UTC", "Coordinated Universal Time": "UTC",
}
CANCELLED_PREFIXES = ("abgesagt:", "canceled:", "cancelled:")


def zone(tzid):
    if not tzid:
        return LOCAL
    tzid = tzid.strip('"')
    for name in (WINDOWS_ZONES.get(tzid), tzid):
        if name:
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return LOCAL  # unknown custom zone: assume local time


# ── parsing ────────────────────────────────────────────────────────────────────

def unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def unescape(value):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def parse_line(line):
    """'DTSTART;TZID="W. Europe":20261123T100000' → ('DTSTART', {'TZID': 'W. Europe'}, '20261123T100000')"""
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return "", {}, ""
    parts = re.findall(r'(?:[^;"]|"[^"]*")+', head)
    params = {}
    for part in parts[1:]:
        key, _, val = part.partition("=")
        params[key.upper()] = val.strip('"')
    return parts[0].upper() if parts else "", params, value


def parse_time(value, params):
    """→ date (all-day) or aware datetime."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").date()
    if value.endswith("Z"):
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=zone(params.get("TZID")))


def parse_duration(value):
    match = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not match:
        return None
    sign, weeks, days, hours, minutes, seconds = match.groups()
    delta = timedelta(weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
                      minutes=int(minutes or 0), seconds=int(seconds or 0))
    return -delta if sign == "-" else delta


def parse_events(text):
    events, current = [], None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            current = {"exdates": []}
        elif line == "END:VEVENT":
            if current is not None and "start" in current:
                events.append(current)
            current = None
        elif current is not None and line:
            name, params, value = parse_line(line)
            try:
                if name == "DTSTART":
                    current["start"] = parse_time(value, params)
                elif name == "DTEND":
                    current["end"] = parse_time(value, params)
                elif name == "DURATION":
                    current["duration"] = parse_duration(value)
                elif name == "RECURRENCE-ID":
                    current["recurrence_id"] = parse_time(value, params)
                elif name == "EXDATE":
                    current["exdates"] += [parse_time(v, params) for v in value.split(",") if v.strip()]
                elif name in ("SUMMARY", "LOCATION", "UID", "RRULE", "STATUS", "TRANSP",
                              "X-MICROSOFT-CDO-BUSYSTATUS"):
                    current[name.lower()] = unescape(value) if name in ("SUMMARY", "LOCATION") else value
            except (ValueError, AttributeError):
                continue  # one broken property shouldn't lose the calendar
    return events


# ── expanding ──────────────────────────────────────────────────────────────────

def _key(moment):
    """Comparable identity of an occurrence start (dates stay dates, times become UTC)."""
    return moment if not isinstance(moment, datetime) else moment.astimezone(timezone.utc).replace(microsecond=0)


def _rrule(event):
    start = event["start"]
    rule = event["rrule"]
    if isinstance(start, datetime):
        # dateutil wants UNTIL in UTC for aware starts
        def fix(match):
            value = match.group(1)
            if value.endswith("Z"):
                return f"UNTIL={value}"
            if len(value) == 8:
                value += "T235959"
            until = datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=start.tzinfo)
            return "UNTIL=" + until.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rule = re.sub(r"UNTIL=([0-9TZ]+)", fix, rule)
        return rrulestr(rule, dtstart=start)
    rule = re.sub(r"UNTIL=(\d{8})T?\d*Z?", r"UNTIL=\1", rule)  # all-day: naive dates
    return rrulestr(rule, dtstart=datetime.combine(start, datetime.min.time()))


def _length(event):
    start = event["start"]
    if "end" in event and type(event["end"]) is type(start):
        return event["end"] - start
    if event.get("duration"):
        return event["duration"]
    return timedelta(days=1) if not isinstance(start, datetime) else timedelta(0)


def _cancelled(event):
    return event.get("status", "").upper() == "CANCELLED" or \
        event.get("summary", "").strip().lower().startswith(CANCELLED_PREFIXES)


def occurrences(events, first, last):
    """All occurrences touching the local days first..last (dates): [{title, start, end, all_day, …}]."""
    win_start = datetime.combine(first, datetime.min.time(), LOCAL)
    win_end = datetime.combine(last + timedelta(days=1), datetime.min.time(), LOCAL)
    overrides = {}
    for event in events:
        if "recurrence_id" in event:
            overrides.setdefault(event.get("uid"), {})[_key(event["recurrence_id"])] = event
    found = []

    def add(event, start):
        if _cancelled(event):
            return
        length = _length(event)
        all_day = not isinstance(start, datetime)
        s = datetime.combine(start, datetime.min.time(), LOCAL) if all_day else start.astimezone(LOCAL)
        e = s + length if length else s
        if s < win_end and (e > win_start or (e == s and s >= win_start)):
            found.append({
                "title": event.get("summary", "(ohne Titel)").strip() or "(ohne Titel)",
                "location": event.get("location", "").strip(),
                "start": s.isoformat(), "end": e.isoformat(), "all_day": all_day,
                "date": s.date().isoformat(),
                "free": event.get("x-microsoft-cdo-busystatus", "").upper() == "FREE"
                        or event.get("transp", "").upper() == "TRANSPARENT",
                "tentative": event.get("x-microsoft-cdo-busystatus", "").upper() == "TENTATIVE"
                             or event.get("status", "").upper() == "TENTATIVE",
            })

    for event in events:
        if "recurrence_id" in event:
            add(event, event["start"])  # moved single occurrence: it stands on its own
            continue
        if not event.get("rrule"):
            add(event, event["start"])
            continue
        moved = overrides.get(event.get("uid"), {})
        skip = {_key(x) for x in event["exdates"]}
        length = _length(event)
        try:
            rule = _rrule(event)
            if isinstance(event["start"], datetime):
                starts = rule.between(win_start.astimezone(event["start"].tzinfo) - length - timedelta(days=1),
                                      win_end.astimezone(event["start"].tzinfo), inc=True)
            else:
                starts = [d.date() for d in rule.between(datetime.combine(first, datetime.min.time()) - length,
                                                         datetime.combine(last, datetime.min.time()), inc=True)]
        except (ValueError, TypeError):
            add(event, event["start"])
            continue
        for start in starts:
            key = _key(start)
            if key in skip or key in moved:
                continue
            add(event, start)
    found.sort(key=lambda e: (e["date"], not e["all_day"], e["start"], e["title"]))
    return found


# ── sources ────────────────────────────────────────────────────────────────────

_cache = {}


def load(source, max_age=600):
    """ICS text of a URL (cached for max_age s, TLS verified) or a local file (re-read when it changes)."""
    if source.startswith(("http://", "https://", "webcal://")):
        url = "https://" + source[len("webcal://"):] if source.startswith("webcal://") else source
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < max_age:
            return hit[1]
        request = urllib.request.Request(url, headers={"User-Agent": "todo-web-calendar"})
        with urllib.request.urlopen(request, timeout=20) as response:
            text = response.read().decode("utf-8", errors="replace")
        _cache[url] = (time.time(), text)
        return text
    path = os.path.expanduser(source)
    mtime = os.path.getmtime(path)
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    _cache[path] = (mtime, text)
    return text


def calendar(sources, first, last):
    """→ {events, errors} for all configured sources."""
    events, errors = [], []
    for source in sources:
        try:
            events += occurrences(parse_events(load(source)), first, last)
        except (OSError, ValueError) as exc:
            shown = source if not source.startswith(("http", "webcal")) else source.split("/")[2]
            errors.append(f"{shown}: {exc}")
    events.sort(key=lambda e: (e["date"], not e["all_day"], e["start"], e["title"]))
    return {"events": events, "errors": errors}
