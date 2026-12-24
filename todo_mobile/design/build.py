import json, pathlib
P = pathlib.Path(__file__).parent / "project"
HEAD = '''<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<title>%s</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
body{margin:0}
#new::placeholder{color:#a19c80;opacity:1}
input[type=date]::-webkit-calendar-picker-indicator{position:absolute;inset:0;width:100%%;height:100%%;opacity:0;cursor:pointer}
</style>
</helmet>
'''
BTN = "border: 0; background: none; color: inherit; font: inherit; padding: 0; cursor: pointer;"
MONO = "font-family: 'IBM Plex Mono', monospace;"
BOX = "position: relative; border: 1px solid #4c4f3f; border-radius: 14px; background: #0f130d;"
def label(text, color="#c5bf9c"):
    return f'<h2 style="position: absolute; top: -10px; left: 12px; margin: 0; padding: 0 6px; background: #070906; border-radius: 4px; {MONO} font-size: 13px; line-height: 20px; font-weight: 500; color: {color}">{text}</h2>'
def rows(lst, n):
    return f'''<sc-for list="{{{{ {lst} }}}}" as="t" hint-placeholder-count="{n}">
<div style="display: flex; align-items: center; min-height: 52px; border-bottom: 1px solid #1f261c">
<button onClick="{{{{ t.next }}}}" aria-label="{{{{ t.nextLabel }}}}" style="{BTN} flex: none; width: 48px; height: 48px; display: grid; place-items: center"><span style="width: 20px; height: 20px; box-sizing: border-box; border-radius: 50%; border: 2px solid {{{{ t.ring }}}}; background: {{{{ t.fill }}}}"></span></button>
<button onClick="{{{{ t.open }}}}" style="{BTN} flex: 1; min-width: 0; min-height: 52px; padding: 7px 12px 7px 0; text-align: left; display: flex; flex-direction: column; justify-content: center; gap: 2px">
<span style="font-size: 16px; line-height: 21px; color: {{{{ t.ink }}}}; text-decoration: {{{{ t.deco }}}}"><span style="{MONO} font-weight: 600; color: #ce6261">{{{{ t.marks }}}}</span>{{{{ t.text }}}}</span>
<span style="display: flex; gap: 10px; font-size: 13px; line-height: 17px; color: #a19c80"><span style="color: {{{{ t.dateInk }}}}">{{{{ t.dateLabel }}}}</span><span>{{{{ t.where }}}}</span><span>{{{{ t.stepLabel }}}}</span></span>
</button>
</div>
</sc-for>'''
def chips(lst):
    return f'''<div style="display: flex; flex-wrap: wrap; gap: 8px"><sc-for list="{{{{ {lst} }}}}" as="c" hint-placeholder-count="4"><button onClick="{{{{ c.pick }}}}" aria-pressed="{{{{ c.on }}}}" style="border: 1px solid {{{{ c.line }}}}; background: {{{{ c.bg }}}}; color: {{{{ c.ink }}}}; font: inherit; font-size: 15px; min-height: 44px; padding: 0 14px; border-radius: 10px; cursor: pointer">{{{{ c.label }}}}</button></sc-for></div>'''
def iff(cond, body, ph="false"):
    return f'<sc-if value="{{{{ {cond} }}}}" hint-placeholder-val="{{{{ {ph} }}}}">\n{body}\n</sc-if>'
FIELD = "box-sizing: border-box; width: 100%; border: 1px solid #4c4f3f; border-radius: 10px; background: #070906; color: #f5ecc2; font: inherit; font-size: 16px; padding: 12px;"
PRIMARY = "border: 0; border-radius: 10px; background: #97acc8; color: #070906; font: inherit; font-weight: 600; min-height: 48px; padding: 0 18px; cursor: pointer"
H1 = "margin: 0; font-size: 30px; line-height: 36px; font-weight: 600; letter-spacing: -0.01em"

def select(id, value, change, options):
    return f'''<div style="position: relative"><select id="{id}" value="{{{{ {value} }}}}" onChange="{{{{ {change} }}}}" style="{FIELD} height: 48px; padding: 0 44px 0 12px; appearance: none; -webkit-appearance: none; cursor: pointer"><sc-for list="{{{{ {options} }}}}" as="p" hint-placeholder-count="4"><option value="{{{{ p.name }}}}">{{{{ p.label }}}}</option></sc-for></select><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#97acc8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="position: absolute; right: 14px; top: 14px; pointer-events: none"><path d="m6 9 6 6 6-6"/></svg></div>'''

heute = f'''<header><p style="margin: 0 0 2px; font-size: 15px; color: #a19c80">Donnerstag, 24. Dezember</p><h1 style="{H1}">Heute</h1></header>
<div style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 20px 10px">
<section style="{BOX} grid-column: span 2; padding: 18px 14px 12px">{label("Nächster Termin")}<p style="margin: 0; {MONO} font-size: 26px; line-height: 32px; color: #97acc8">14:00</p><p style="margin: 0; font-size: 15px; line-height: 20px">Kaffee mit Mara</p></section>
<button onClick="{{{{ lateTile.pick }}}}" aria-pressed="{{{{ lateTile.on }}}}" style="{BOX} border-color: {{{{ lateTile.line }}}}; background: {{{{ lateTile.bg }}}}; color: inherit; font: inherit; padding: 18px 0 12px; text-align: center; cursor: pointer">{label("Spät", "#e07f7d").replace("h2", "span")}<span style="display: block; {MONO} font-size: 32px; line-height: 52px; color: #e07f7d">{{{{ nLate }}}}</span></button>
<button onClick="{{{{ openTile.pick }}}}" aria-pressed="{{{{ openTile.on }}}}" style="{BOX} border-color: {{{{ openTile.line }}}}; background: {{{{ openTile.bg }}}}; color: inherit; font: inherit; padding: 18px 0 12px; text-align: center; cursor: pointer">{label("Offen").replace("h2", "span")}<span style="display: block; {MONO} font-size: 32px; line-height: 52px">{{{{ nOpen }}}}</span></button>
<section style="{BOX} grid-column: span 4; padding: 12px 0 0; overflow: visible">{label("{{ todayTitle }}", "#97acc8")}{rows("today", 4)}{iff("noToday", '<p style="margin: 0; padding: 10px 14px 18px; color: #a19c80">{{ todayEmpty }}</p>')}</section>
<section style="{BOX} grid-column: span 4; padding: 12px 0 0">{label("Erledigt", "#86b480")}{rows("done", 1)}</section>
</div>'''
todos = f'''<h1 style="{H1}">To Dos</h1>
<div style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px"><sc-for list="{{{{ lanes }}}}" as="c" hint-placeholder-count="4"><button onClick="{{{{ c.pick }}}}" aria-pressed="{{{{ c.on }}}}" style="border: 1px solid {{{{ c.line }}}}; background: {{{{ c.bg }}}}; color: {{{{ c.ink }}}}; font: inherit; font-size: 14px; line-height: 18px; min-height: 60px; padding: 4px 2px; border-radius: 12px; cursor: pointer"><span style="display: block; {MONO} font-size: 20px; line-height: 26px">{{{{ c.n }}}}</span>{{{{ c.label }}}}</button></sc-for></div>
<button onClick="{{{{ openPick }}}}" aria-haspopup="dialog" style="{FIELD} height: 48px; padding: 0 14px 0 12px; display: flex; align-items: center; justify-content: space-between; gap: 12px; text-align: left; cursor: pointer"><span style="min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">{{{{ filterLabel }}}}</span><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#97acc8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex: none"><path d="m6 9 6 6 6-6"/></svg></button>
<section style="{BOX} padding: 12px 0 0">{label("{{ laneTitle }}", "#97acc8")}{rows("lane", 5)}{iff("laneEmpty", '<p style="margin: 0; padding: 10px 14px 18px; color: #a19c80">Hier liegt gerade nichts.</p>')}</section>'''
wiki = f'''<h1 style="{H1}">Wiki</h1>
<div><label for="q" style="display: block; margin-bottom: 6px; font-size: 14px; color: #c5bf9c">Alle Seiten durchsuchen</label><input id="q" type="search" value="{{{{ q }}}}" onChange="{{{{ setQ }}}}" placeholder="Wort oder Seitenname" style="{FIELD}"></div>
{iff("searching", f'<section style="{BOX} padding: 12px 0 4px">{label("Treffer", "#97acc8")}<sc-for list="{{{{ hits }}}}" as="h" hint-placeholder-count="3"><button onClick="{{{{ h.open }}}}" style="{BTN} display: block; width: 100%; min-height: 52px; padding: 8px 14px; text-align: left"><span style="display: block; font-size: 13px; color: #97acc8">{{{{ h.page }}}}</span><span style="display: block; font-size: 15px; line-height: 20px; overflow-wrap: anywhere">{{{{ h.line }}}}</span></button></sc-for><sc-if value="{{{{ noHits }}}}" hint-placeholder-val="{{{{ false }}}}"><p style="margin: 0; padding: 10px 14px 14px; color: #a19c80">Nichts gefunden.</p></sc-if></section>')}
{iff("notSearching", f'<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px"><sc-for list="{{{{ pageTiles }}}}" as="p" hint-placeholder-count="5"><button onClick="{{{{ p.open }}}}" style="grid-column: span {{{{ p.span }}}}; {BOX.replace("position: relative; ","")} color: inherit; font: inherit; text-align: left; padding: 14px; min-height: 116px; display: flex; flex-direction: column; justify-content: space-between; gap: 12px; cursor: pointer"><span style="font-size: 18px; line-height: 23px; font-weight: 600">{{{{ p.name }}}}</span><span style="display: flex; justify-content: space-between; align-items: baseline; gap: 8px; width: 100%"><span style="font-size: 14px; color: #a19c80">{{{{ p.info }}}}</span><span style="{MONO} font-size: 24px; color: #97acc8">{{{{ p.n }}}}</span></span></button></sc-for></div>', "true")}'''
seite = f'''<header style="display: flex; justify-content: space-between; gap: 8px; margin: -6px 0 -8px"><button onClick="{{{{ back }}}}" style="{BTN} min-height: 44px; padding-right: 12px; color: #97acc8">‹ Wiki</button><button onClick="{{{{ toggleRaw }}}}" style="border: 0; border-radius: 10px; background: #97acc8; color: #070906; font: inherit; font-weight: 600; min-height: 44px; padding: 0 14px; display: flex; align-items: center; gap: 8px; cursor: pointer">{iff("reading", '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m4 20 1-4L16 5l3 3L8 19zM14 7l3 3"/></svg>', "true")}{{{{ rawLabel }}}}</button></header>
<h1 style="{H1}">{{{{ page }}}}</h1>
{iff("raw", f'<div><textarea id="raw" ref="{{{{ rawRef }}}}" aria-label="Vimwiki-Text" value="{{{{ rawText }}}}" onChange="{{{{ setRaw }}}}" spellcheck="false" style="{FIELD} {MONO} font-size: 16px; line-height: 23px; display: block; height: 496px; resize: none"></textarea></div>')}
{iff("reading", f"""<sc-for list="{{{{ sections }}}}" as="s" hint-placeholder-count="3"><section style="{BOX} padding: 14px 0 4px">{label("{{ s.title }}", "#97acc8")}{rows("s.todos", 3)}<sc-if value="{{{{ s.hasText }}}}" hint-placeholder-val="{{{{ true }}}}"><button onClick="{{{{ s.edit }}}}" aria-label="{{{{ s.editLabel }}}}" style="{BTN} display: block; width: 100%; min-height: 48px; text-align: left"><sc-for list="{{{{ s.lines }}}}" as="l" hint-placeholder-count="2"><span style="display: block; padding: 6px 14px; font-size: 16px; line-height: 23px; font-weight: {{{{ l.weight }}}}; color: {{{{ l.ink }}}}">{{{{ l.text }}}}</span></sc-for></button></sc-if></section></sc-for>""", "true")}'''
journal = f'''<h1 style="{H1}">Journal</h1>
<form onSubmit="{{{{ saveNote }}}}" style="display: flex; flex-direction: column; gap: 8px"><label for="note" style="font-size: 14px; color: #c5bf9c">Tagesnotiz</label><div style="display: flex; gap: 8px"><input id="note" value="{{{{ note }}}}" onChange="{{{{ setNote }}}}" placeholder="Was ist dir aufgefallen?" style="{FIELD} flex: 1; min-width: 0"><button type="submit" style="{PRIMARY}">Notieren</button></div></form>
<sc-for list="{{{{ days }}}}" as="d" hint-placeholder-count="3"><section style="{BOX} padding: 14px 0 8px">{label("{{ d.day }}", "#97acc8")}<sc-for list="{{{{ d.lines }}}}" as="l" hint-placeholder-count="2"><p style="margin: 0; padding: 5px 14px; font-size: 16px; line-height: 23px">{{{{ l }}}}</p></sc-for></section></sc-for>'''
SHEET = "position: absolute; left: 0; right: 0; bottom: 0; box-sizing: border-box; max-height: 800px; overflow-y: auto; padding: 18px 16px 34px; background: #141b13; border-top: 1px solid #4c4f3f; border-radius: 20px 20px 0 0; display: flex; flex-direction: column; gap: 16px"
def sheet(title, body):
    return f'''<button onClick="{{{{ close }}}}" aria-label="Schließen" style="position: absolute; inset: 0; border: 0; background: rgba(0, 0, 0, 0.62); cursor: pointer"></button>
<section aria-label="{title}" style="{SHEET}"><header style="display: flex; justify-content: space-between; align-items: center"><h2 style="margin: 0; font-size: 20px; line-height: 26px; font-weight: 600">{title}</h2><button onClick="{{{{ close }}}}" style="{BTN} min-height: 44px; padding-left: 16px; color: #97acc8">Fertig</button></header>
{body}</section>'''
def group(t, b): return f'<div style="display: flex; flex-direction: column; gap: 8px"><p style="margin: 0; font-size: 14px; line-height: 18px; color: #c5bf9c">{t}</p>{b}</div>'
def date_field(id, first, iso, change, quick):
    return f'''<div style="display: flex; flex-direction: column; gap: 8px"><label for="{id}" style="font-size: 14px; line-height: 18px; color: #c5bf9c">Datum</label><div style="position: relative"><input id="{id}" type="date" min="{first}" max="2027-05-31" value="{{{{ {iso} }}}}" onChange="{{{{ {change} }}}}" style="{FIELD} height: 48px; padding: 0 44px 0 12px; text-align: left; appearance: none; -webkit-appearance: none; color-scheme: dark; cursor: pointer"><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#97acc8" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="position: absolute; right: 14px; top: 14px; pointer-events: none"><path d="M4 6h16v14H4zM4 10h16M8 3v4M16 3v4"/></svg></div>{chips(quick).replace("display: flex; flex-wrap: wrap;", "display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));", 1)}</div>'''
detail = sheet("To Do", f'''<div><label for="edit" style="display: block; margin-bottom: 6px; font-size: 14px; color: #c5bf9c">{{{{ sel.page }}}}</label><input id="edit" value="{{{{ sel.text }}}}" onChange="{{{{ sel.setText }}}}" style="{FIELD} font-size: 18px"></div>
{group("Stand", chips("sel.states").replace("display: flex; flex-wrap: wrap;", "display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));", 1))}
{date_field("editdate", "2026-06-01", "sel.iso", "sel.setIso", "sel.dates")}
{group("Markierung", chips("sel.flags").replace("display: flex; flex-wrap: wrap;", "display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));", 1))}
<div style="display: flex; flex-direction: column; gap: 4px"><p style="margin: 0; font-size: 14px; color: #c5bf9c">Schritte</p><sc-for list="{{{{ sel.steps }}}}" as="s" hint-placeholder-count="3"><button onClick="{{{{ s.toggle }}}}" aria-pressed="{{{{ s.done }}}}" style="{BTN} min-height: 44px; display: flex; align-items: center; gap: 12px; text-align: left; color: {{{{ s.ink }}}}; text-decoration: {{{{ s.deco }}}}"><span style="flex: none; box-sizing: border-box; width: 18px; height: 18px; border-radius: 50%; border: 2px solid {{{{ s.ring }}}}; background: {{{{ s.fill }}}}"></span>{{{{ s.text }}}}</button></sc-for>
<form onSubmit="{{{{ addStep }}}}" style="display: flex; gap: 8px"><input id="step" aria-label="Neuer Schritt" value="{{{{ step }}}}" onChange="{{{{ setStep }}}}" placeholder="Schritt hinzufügen" style="{FIELD} flex: 1; min-width: 0"><button type="submit" style="{PRIMARY}">Anfügen</button></form></div>
<button onClick="{{{{ sel.remove }}}}" style="{BTN} align-self: flex-start; min-height: 44px; color: #e07f7d">To Do löschen</button>''').replace("flex-direction: column; gap: 16px", "flex-direction: column; gap: 14px", 1)
neu = sheet("Neues To Do", f'''<form onSubmit="{{{{ addTodo }}}}" style="display: flex; flex-direction: column; gap: 16px"><textarea id="new" aria-label="Was ist zu tun?" value="{{{{ draft }}}}" onChange="{{{{ setDraft }}}}" onKeyDown="{{{{ draftKey }}}}" enterkeyhint="done" placeholder="Was ist zu tun?" style="{FIELD} display: block; height: 132px; padding: 14px; font-size: 20px; line-height: 27px; resize: none"></textarea>
<div><label for="newpage" style="display: block; margin-bottom: 6px; font-size: 14px; color: #c5bf9c">Seite</label>{select("newpage", "dPage", "setDPage", "draftPages")}</div>
{date_field("newdate", "2026-12-24", "dIso", "setDIso", "draftDates")}
{group("Markierung", chips("draftFlags").replace("display: flex; flex-wrap: wrap;", "display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));", 1))}
<button type="submit" style="{PRIMARY}">Hinzufügen</button></form>''')
pick = sheet("Seiten anzeigen", f'''<div><sc-for list="{{{{ picks }}}}" as="p" hint-placeholder-count="5"><button onClick="{{{{ p.toggle }}}}" aria-pressed="{{{{ p.on }}}}" style="{BTN} width: 100%; min-height: 52px; display: flex; align-items: center; gap: 14px; text-align: left; font-size: 17px; border-bottom: 1px solid #2f3428"><span style="flex: none; box-sizing: border-box; width: 24px; height: 24px; border-radius: 7px; border: 2px solid {{{{ p.line }}}}; background: {{{{ p.bg }}}}; display: grid; place-items: center"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="{{{{ p.tick }}}}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg></span><span style="flex: 1; min-width: 0">{{{{ p.label }}}}</span><span style="{MONO} font-size: 16px; color: #a19c80">{{{{ p.n }}}}</span></button></sc-for></div>''')
ICON = {"heute":'<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/>',
 "todos":'<path d="m4 6 1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17M12 6h8M12 12h8M12 18h8"/>',
 "wiki":'<path d="M5 4h11l3 3v13H5zM9 10h6M9 14h6"/>', "journal":'<path d="M5 20l1-4L16 6l3 3L9 19zM14 8l3 3"/>'}
def tab(k, name):
    return f'<button onClick="{{{{ nav.{k}.go }}}}" aria-current="{{{{ nav.{k}.cur }}}}" style="{BTN} height: 56px; color: {{{{ nav.{k}.ink }}}}; font-size: 13px; line-height: 16px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px"><svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{ICON[k]}</svg>{name}</button>'
views = "\n".join(iff("is"+k, b, "true" if k == "Heute" else "false") for k, b in [("Heute", heute), ("Todos", todos), ("Wiki", wiki), ("Seite", seite), ("Journal", journal)])
MAIN = (HEAD % "Heute").replace("body{margin:0}\n", "body{margin:0}\nmain::-webkit-scrollbar{display:none}\n") + f'''<div style="position: relative; width: 390px; height: 844px; box-sizing: border-box; overflow: hidden; display: flex; flex-direction: column; background: #070906; color: #f5ecc2; font-family: 'IBM Plex Sans', system-ui, sans-serif; font-size: 16px; line-height: 22px">
<main style="flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: none; padding: 58px 16px 28px; display: flex; flex-direction: column; gap: 22px">
{views}
</main>
{iff("toast", f'<div role="status" style="position: absolute; left: 16px; right: 16px; bottom: 98px; display: flex; justify-content: space-between; align-items: center; padding: 2px 14px; border-radius: 12px; background: #2f3428"><span>{{{{ toast }}}}</span><button onClick="{{{{ undo }}}}" style="{BTN} min-height: 44px; padding-left: 16px; font-weight: 600; color: #b9cbe3">Rückgängig</button></div>')}
<nav aria-label="Bereiche" style="flex: none; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); align-items: center; padding: 6px 8px 26px; background: #0f130d; border-top: 1px solid #2f3428">
{tab("heute","Heute")}{tab("todos","To Dos")}
<button onClick="{{{{ openNew }}}}" aria-label="Neues To Do" style="justify-self: center; width: 52px; height: 52px; border: 0; border-radius: 16px; background: #97acc8; color: #070906; display: grid; place-items: center; cursor: pointer"><svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg></button>
{tab("wiki","Wiki")}{tab("journal","Journal")}
</nav>
{iff("isDetail", detail)}
{iff("isNew", neu)}
{iff("isPick", pick)}
</div>
</x-dc>
''' + (pathlib.Path(__file__).parent / "logic.html").read_text() + "</body>\n</html>\n"
P.joinpath("Main.dc.html").write_text(MAIN)
frames = [("Todos","todos","To Dos"),("Neu","neu","Neues To Do"),("Detail","detail","To Do bearbeiten"),("Wiki","wiki","Wiki"),("Seite","seite","Wiki-Seite"),("Quelltext","quelltext","Seite bearbeiten"),("Journal","journal","Journal")]
for f, start, title in frames:
    P.joinpath(f + ".dc.html").write_text(HEAD % title + f'''<div style="width: 390px; height: 844px"><dc-import name="Main" start="{start}" hint-size="390px,844px"></dc-import></div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":390,"height":844}}}}'>
class Component extends DCLogic {{
renderVals() {{ return {{}}; }}
}}
</script>
</body>
</html>
''')
allf = [("Main", "", "Heute")] + frames
boards = {f + ".dc.html": {"x": (i % 4) * 470, "y": (i // 4) * 964, "w": 390, "h": 844, "title": t, "is_interactive": True, "radius": 44} for i, (f, _, t) in enumerate(allf)}
P.joinpath("canvas.json").write_text(json.dumps({"v": 3, "createdOnFiles": {"v": 1, "at": "2026-12-24T12:00:00Z"}, "title": "Vimwiki Todo fürs iPhone", "launch": {"view": "canvas"}, "pages": [], "boards": boards, "order": list(boards),
  "notes": {"info": {"x": -380, "y": 0, "w": 300, "text": "Alle Inhalte sind erfundene Beispiele. Mit Play lässt sich jeder Screen bedienen. Ideen einfach als Notiz daneben kleben.", "fill": "blue", "size": "m"}}, "designSystems": []}, ensure_ascii=False, indent=1))
