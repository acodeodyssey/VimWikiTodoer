"use strict";
/* Todo Board: Kanban, Woche, Matrix, Projekte, Journal, Rückblick on top of the vimwiki files. */

// ── small helpers ───────────────────────────────────────────────────────────────
const $ = (sel, root = document) => root.querySelector(sel);
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const PROGRESS = [" ", ".", "o", "O", "x"];
const CIRCLES = "○◔◑◕●";
const WD = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
const VIEWS = [["today", "Heute"], ["kanban", "Kanban"], ["week", "Woche"], ["matrix", "Matrix"], ["projects", "Projekte"], ["journal", "Journal"], ["gitlab", "GitLab"]];
// top tabs → the views inside them (the first one is the default)
const TABS = [["today", "Heute", ["today"]], ["overview", "Übersicht", ["kanban", "projects", "matrix"]], ["week", "Woche", ["week"]],
  ["journal", "Journal", ["journal"]], ["gitlab", "GitLab", ["gitlab"]]];
const OVERVIEW = [["projects", "Projekte"], ["kanban", "Kanban"], ["matrix", "Matrix"]];
const GL_SCOPES = [["assigned", "dir zugewiesen + Reviews"], ["created", "von dir erstellt"], ["decision", "Entscheidung nötig"], ["group", "ganze Gruppe"]];
const ALL = "__all__";
const DIARY = "Tagesnotiz";

const ui = Object.assign({ view: "today", project: ALL, lanes: false, showDone: true, captureFile: null, glScope: "assigned", glProject: null,
  lastOverview: "kanban", jShow: { notes: true, done: true, events: true } },
  (() => { try { return JSON.parse(localStorage.getItem("todo_web") || "{}"); } catch { return {}; } })());
const saveUi = () => { try { localStorage.setItem("todo_web", JSON.stringify(ui)); } catch { /* private mode */ } };

const S = {
  state: null, byId: {}, kids: {}, version: null, query: "", weekOffset: 0,
  drawer: null, projectOpen: null, projectData: null,
  journal: null, history: null, review: null, journalQuery: "", hits: null, jCal: null, jSource: "",
  morning: null, inboxOpen: false, palette: null, jOlder: {},
  dragging: false, llmMode: false, llmFilled: false, pending: false, weekAdd: null, expanded: {}, inboxSkip: new Set(), openSteps: new Set(), projList: null, projectDetails: null, editSteck: false,
  cal: { events: [], errors: [], configured: true }, links: {},
  gl: { data: null, projects: null, labels: {}, kind: "all", project: "", label: "", query: "", fromTodo: null, prefill: null, picked: new Set() },
};

// ── server ──────────────────────────────────────────────────────────────────────
async function api(path, data) {
  const opts = data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Todo-Web": "1" }, body: JSON.stringify(data),
  };
  const res = await fetch(path, opts);
  let json = {};
  try { json = await res.json(); } catch { /* empty */ }
  if (!res.ok) {
    const msg = json.error || (res.status === 404 && path.startsWith("/api/") ? "Server kennt diese Funktion nicht, er läuft wohl noch mit altem Code: neu starten (open.sh)" : `Fehler ${res.status}`);
    const e = new Error(msg); e.status = res.status; throw e;
  }
  return json;
}
async function act(promise, okMsg) {
  try {
    const result = await promise;
    const msg = okMsg ? (typeof okMsg === "function" ? okMsg(result) : okMsg) : (result && result.undo ? "geändert" : null);
    if (msg) toast(msg, false, result && result.undo);
    await refresh();
    return result;
  } catch (e) {
    toast(e.message, true);
    if (e.status === 409) await refresh();
    return null;
  }
}
const ref = (t) => ({ file: t.file, line: t.line, text: t.text });
const nextStatus = (t) => (t.done ? " " : t.progress === 0 ? "o" : "x"); // ○ → ◑ → ● → ○
const STEPS = [[" ", "○", "offen", (t) => t.progress === 0], ["o", "◑", "in Arbeit", (t) => t.progress > 0 && !t.done], ["x", "●", "erledigt", (t) => t.done]];
const update = (t, changes, msg) => act(api("/api/todo/update", { ref: ref(t), changes }), msg);
const isInside = (t, id) => { for (let p = t; p; p = S.byId[p.parent]) if (p.id === id) return true; return false; }; // t is id or one of its steps
const canNest = (t, parent) => t && parent && !isInside(parent, t.id) && t.parent !== parent.id;
// line numbers shift, so the side panel closes instead of showing whatever now sits on that line
const removeTodo = (t) => { closeDrawer(); return act(api("/api/todo/delete", { ref: ref(t) }), `gelöscht: „${t.body}“`); };
const nest = (t, parent) => { closeDrawer(); return act(api("/api/todo/nest", { ref: ref(t), parent: ref(parent) }), `als Schritt unter „${parent.body}“`); };
const unnest = (t) => { closeDrawer(); return act(api("/api/todo/unnest", { ref: ref(t) }), "ausgerückt"); };
function nestPicker(t) {
  openPalette((q) => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const found = S.state.todos.filter((p) => !p.done && canNest(t, p) && words.every((w) => (p.body + " " + p.file).toLowerCase().includes(w)));
    const sorted = [...found.filter((p) => p.file === t.file), ...sortTodos(found.filter((p) => p.file !== t.file))];
    return sorted.slice(0, 14).map((p) => ({ kind: p.parent ? `${p.file} · Schritt` : p.file, label: p.body, run: () => nest(t, p) }));
  }, `„${t.body}“ als Schritt unter … (Todo suchen)`);
}

let toastTimer;
function toast(msg, err = false, undoId = null) {
  const el = $("#toast");
  el.replaceChildren(msg);
  if (undoId) {
    el.append(" ", h("button", {
      class: "undo", onclick: async () => {
        el.hidden = true;
        try { await api("/api/undo", { id: undoId }); toast("rückgängig gemacht"); } catch (e) { toast(e.message, true); }
        await refresh();
      },
    }, "Rückgängig"));
  }
  el.className = "toast" + (err ? " err" : "");
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, err ? 4500 : undoId ? 7000 : 2500);
}

// ── dates ───────────────────────────────────────────────────────────────────────
const parseISO = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const isoOf = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const today = () => S.state.today;
const weekday = (d) => (d.getDay() + 6) % 7;
const short = (d) => `${WD[weekday(d)]} ${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.`;
function dayLabel(iso) {
  const delta = Math.round((parseISO(iso) - parseISO(today())) / 86400000);
  return { "-1": "gestern", 0: "heute", 1: "morgen" }[delta] || short(parseISO(iso));
}
function isoWeek(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
  return Math.ceil(((t - new Date(Date.UTC(t.getUTCFullYear(), 0, 1))) / 86400000 + 1) / 7);
}

// ── data ────────────────────────────────────────────────────────────────────────
async function refresh() {
  const [state, ver] = await Promise.all([api("/api/state"), api("/api/version")]);
  S.state = state;
  S.version = ver.version;
  S.byId = {};
  S.kids = {};
  for (const t of state.todos) S.byId[t.id] = t;
  for (const t of state.todos) if (t.parent && S.byId[t.parent]) (S.kids[t.parent] ||= []).push(t);
  if (S.drawer && !S.byId[S.drawer]) closeDrawer();
  if (["today", "projects", "journal", "gitlab"].includes(ui.view)) await loadViewData(true);
  await Promise.all([loadCalendar(), loadLinks()]);
  render();
}
function shownWeek() {
  const monday = addDays(parseISO(today()), -weekday(parseISO(today())) + 7 * S.weekOffset);
  return [monday, addDays(monday, 6)];
}
async function loadCalendar() {
  const [monday, sunday] = shownWeek();
  const now = parseISO(today());
  const start = isoOf(monday < now ? monday : now);
  const end = isoOf(sunday > addDays(now, 1) ? sunday : addDays(now, 1));
  try { S.cal = await api(`/api/calendar?start=${start}&end=${end}`); } catch (e) { S.cal = { events: [], errors: [e.message], configured: true }; }
}
async function loadLinks() {
  const urls = [...new Set(S.state.todos.flatMap((t) => t.links || []))];
  if (!urls.length) { S.links = {}; return; }
  try { S.links = (await api("/api/gitlab/links", { urls })).links; } catch { /* offline: no chips */ }
}
const eventsOn = (iso) => S.cal.events.filter((e) => e.date === iso || (e.all_day && e.date <= iso && e.end.slice(0, 10) > iso));
const hhmm = (s) => s.slice(11, 16);
function eventEl(e) {
  const past = !e.all_day && new Date(e.end) < new Date();
  return h("div", {
    class: `event${e.all_day ? " allday" : ""}${e.free ? " free" : ""}${e.tentative ? " tentative" : ""}${past ? " past" : ""}`,
    title: `${e.all_day ? "ganztägig" : hhmm(e.start) + "–" + hhmm(e.end)} ${e.title}${e.location ? "\n" + e.location : ""}${e.tentative ? "\n(mit Vorbehalt)" : ""}${e.free ? "\n(als frei markiert)" : ""}`,
  }, !e.all_day && h("b", {}, hhmm(e.start)), e.title);
}
function renderNextEvent() {
  const el = $("#next-event");
  const now = new Date();
  const upcoming = S.cal.events.filter((e) => !e.all_day && !e.free && new Date(e.end) > now).sort((a, b) => (a.start < b.start ? -1 : 1))[0];
  if (!upcoming) { el.hidden = true; return; }
  const running = new Date(upcoming.start) <= now;
  const day = upcoming.date === today() ? "" : dayLabel(upcoming.date) + " ";
  el.className = "next-event" + (running ? " now" : "");
  el.replaceChildren(h("b", {}, running ? `jetzt bis ${hhmm(upcoming.end)}` : day + hhmm(upcoming.start)), " ", upcoming.title);
  el.hidden = false;
}
async function loadViewData(force = false) {
  if (force || !S.projList) S.projList = (await api("/api/projects").catch(() => ({ projects: [] }))).projects;
  if (ui.view === "projects" && S.projectOpen && (force || !S.projectData)) {
    S.projectData = await api("/api/project?name=" + encodeURIComponent(S.projectOpen)).catch(() => null);
    S.projectDetails = isProject(S.projectOpen) ? await api("/api/project/details?page=" + encodeURIComponent(S.projectOpen)).catch(() => null) : null;
  }
  if (["journal", "projects", "today"].includes(ui.view) && (force || !S.journal)) S.journal = (await api("/api/journal")).entries;
  if (["journal", "today"].includes(ui.view) && (force || !S.history)) S.history = await api("/api/history");
  if (ui.view === "journal" && (force || !S.jCal)) {
    const end = today();
    S.jCal = await api(`/api/calendar?start=${isoOf(addDays(parseISO(end), -13))}&end=${end}`).catch(() => ({ events: [] }));
  }
  if (ui.view === "gitlab") {
    if (force === "fresh" || !S.gl.data) S.gl.data = await api(`/api/gitlab/list?scope=${ui.glScope}${force === "fresh" ? "&fresh=1" : ""}`).catch((e) => ({ error: e.message, items: [] }));
    if (!S.gl.projects || (force === "fresh" && S.gl.projects.error)) S.gl.projects = await api("/api/gitlab/projects").catch((e) => ({ error: e.message, projects: [] }));
  }
}

const fileOrder = () => Object.fromEntries(S.state.files.map((f, i) => [f, i]));
function sortTodos(list) {
  const order = fileOrder();
  return list.slice().sort((a, b) =>
    (a.done - b.done) || (b.urgent - a.urgent) || (b.important - a.important)
    || ((a.date || "9999") < (b.date || "9999") ? -1 : (a.date || "9999") > (b.date || "9999") ? 1 : 0)
    || ((order[a.file] ?? 99) - (order[b.file] ?? 99)) || (b.line - a.line));
}
function visible({ includeDone = true } = {}) {
  const words = S.query.toLowerCase().split(/\s+/).filter(Boolean);
  return S.state.todos.filter((t) => {
    if (ui.project !== ALL && t.file !== ui.project) return false;
    if (!includeDone && t.done) return false;
    if (t.parent && S.byId[t.parent] && !t.date) return false; // steps live on their parent card
    const hay = (t.text + " " + t.file).toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}
const isOverdue = (t) => t.date && !t.done && t.date < today();

// ── building blocks ─────────────────────────────────────────────────────────────
const mk = (c, cls) => h("span", { class: "mk " + cls }, c);
function dateBadge(t) {
  if (!t.date) return null;
  const cls = t.done ? "" : t.date < today() ? " overdue" : t.date === today() ? " today" : "";
  return h("span", { class: "date" + cls }, dayLabel(t.date));
}
function card(t, opts = {}) {
  const steps = S.kids[t.id] || [];
  const doneSteps = steps.filter((s) => s.done).length;
  const el = h("div", {
    class: `card${t.urgent ? " urgent" : t.important ? " important" : ""}${t.done ? " done" : ""}`,
    draggable: "true", dataset: { id: t.id }, title: "Klicken: Details · Ziehen: verschieben · auf die rechte Hälfte einer anderen Karte ziehen: dort Schritt",
    onclick: () => openDrawer(t.id),
    ondragstart: (e) => { e.dataTransfer.setData("text/plain", t.id); e.dataTransfer.effectAllowed = "move"; el.classList.add("dragging"); S.dragging = true; S.dragId = t.id; },
    ondragend: () => { el.classList.remove("dragging"); S.dragging = false; S.dragId = null; },
  },
  h("span", {
    class: `circle p${t.progress}`, title: "Fortschritt weiterschalten",
    onclick: (e) => { e.stopPropagation(); update(t, { status: nextStatus(t) }); },
  }, CIRCLES[t.progress]),
  h("div", { class: "main" },
    h("div", { class: "text", onclick: (e) => { if (e.target.closest("a")) e.stopPropagation(); } },
      t.important && mk("*", "imp"), t.urgent && mk("!", "urg"), t.delegated && mk("→", "del"), h("span", { html: inline(t.body) })),
    h("div", { class: "meta" },
      !opts.noDate && dateBadge(t),
      t.done && t.done_at && h("span", { class: "sub", title: "erledigt am " + t.done_at.replace("T", " um ") }, `✓ ${dayLabel(t.done_at.slice(0, 10))} ${t.done_at.slice(11, 16)}`),
      (t.links || []).map((url) => glChip(url, t)),
      !opts.noFile && h("span", { class: "chip" + (t.section === "Von Claude" || inQueue(t) ? " claude" : "") },
        t.section === "Von Claude" ? `${t.file} · Claude` : inQueue(t) ? `${t.file} · Warteschlange` : t.file),
      steps.length > 0 && h("button", {
        class: "stepchip" + (S.openSteps.has(t.id) ? " on" : ""), title: "Schritte auf- / zuklappen",
        onclick: (e) => { e.stopPropagation(); S.openSteps.has(t.id) ? S.openSteps.delete(t.id) : S.openSteps.add(t.id); renderMain(); },
      }, `${S.openSteps.has(t.id) ? "▾" : "▸"} ${doneSteps}/${steps.length} Schritte`),
      !t.done && !t.parent && !inQueue(t) && h("button", {
        class: "qbtn", title: `in die Claude-Warteschlange von ${t.file}: läuft sie, bekommt die Sitzung den Auftrag sofort, sonst startet sie (Claude zeigt erst den Plan)`,
        onclick: (e) => { e.stopPropagation(); enqueue(t); },
      }, "＋ Warteschlange")),
    S.openSteps.has(t.id) && stepList(t, steps)));
  if (opts.indent) el.style.marginLeft = Math.min(t.indent, 16) * 3 + "px";
  nestTarget(el, t);
  return el;
}
// dropping a card on the right half of another card makes it a step of that card; the left half is the column as before
function nestTarget(el, t) {
  el.addEventListener("dragover", (e) => {
    const box = el.getBoundingClientRect();
    if (!canNest(S.byId[S.dragId], t) || e.clientX < box.left + box.width / 2) { el.classList.remove("nest-hover"); return; }
    e.preventDefault();
    e.stopPropagation();
    el.closest(".drop-hover")?.classList.remove("drop-hover");
    el.classList.add("nest-hover");
  });
  el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("nest-hover"); });
  el.addEventListener("drop", (e) => {
    if (!el.classList.contains("nest-hover")) return;
    e.preventDefault();
    e.stopPropagation();
    el.classList.remove("nest-hover");
    const dragged = S.byId[S.dragId];
    if (canNest(dragged, t)) nest(dragged, t);
  });
}
function glChip(url, t) {
  const info = S.links[url];
  if (!info) return null;
  const finished = info.state === "closed" || info.state === "merged";
  const label = { opened: "offen", closed: "geschlossen", merged: "gemergt", locked: "gesperrt" }[info.state] || info.state;
  return h("a", {
    class: `chip gl ${finished && !t.done ? "warn" : info.state}`, href: url, target: "_blank", rel: "noopener",
    title: info.title + (finished && !t.done ? "\nIn GitLab erledigt, das Todo ist noch offen" : ""),
    onclick: (e) => e.stopPropagation(),
  }, `${info.short} · ${label}`);
}
function stepList(t, steps) {
  const input = h("input", {
    placeholder: "+ Schritt …",
    onfocus: (e) => { e.target.closest(".card").draggable = false; }, // typing / selecting text must not start a drag
    onmousedown: (e) => { e.target.closest(".card").draggable = false; },
    onblur: (e) => { const c = e.target.closest(".card"); if (c) c.draggable = true; },
  });
  const stop = (e) => e.stopPropagation();
  return h("div", { class: "steps", onclick: stop, onmousedown: stop, draggable: "false", ondragstart: (e) => { e.preventDefault(); e.stopPropagation(); } },
    steps.map((s) => h("div", { class: "st" + (s.done ? " done" : "") },
      h("span", { class: "circle p" + s.progress, onclick: () => update(s, { status: s.done ? " " : "x" }) }, CIRCLES[s.progress]),
      h("span", { html: inline(s.body) }))),
    h("form", { onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) act(api("/api/todo/subtasks", { ref: ref(t), steps: [input.value] }), "Schritt hinzugefügt"); } }, input));
}
function dropZone(el, onDrop) {
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("drop-hover"); });
  el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("drop-hover"); });
  el.addEventListener("drop", (e) => {
    e.preventDefault();
    el.classList.remove("drop-hover");
    const t = S.byId[e.dataTransfer.getData("text/plain")];
    if (t) onDrop(t);
  });
  return el;
}
function column({ title, todos, onDrop, cls = "", headCls = "", extra = null, key, cardOpts = {}, top = null, count = null, tail = null }) {
  const cards = h("div", { class: "cards", dataset: { scroll: key } },
    todos.length ? todos.map((t) => card(t, cardOpts)) : !tail && h("div", { class: "empty" }, "hierher ziehen"), tail);
  if (onDrop) dropZone(cards, onDrop);
  return h("section", { class: "col " + cls },
    h("h3", { class: headCls }, h("span", {}, title, " ", h("span", { class: "n" }, count ?? todos.length)), extra), top, cards);
}
function projectSelect() {
  return h("select", {
    title: "Datei", onchange: (e) => { ui.project = e.target.value; saveUi(); renderMain(); },
  }, h("option", { value: ALL }, "Alle Dateien"),
  S.state.files.map((f) => h("option", { value: f, selected: ui.project === f }, f)));
}
function searchBox() {
  return h("input", {
    type: "search", placeholder: "Filtern …", value: S.query,
    oninput: (e) => { S.query = e.target.value; renderMain(); },
  });
}

/* wiki / markdown text → HTML (escaped first, then a few patterns) */
function inline(s) {
  let x = esc(s);
  x = x.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (m, target, desc) => {
    const label = desc || target;
    if (/^https?:/.test(target)) return `<a href="${target}" target="_blank" rel="noopener">${label}</a>`;
    return `<span class="chip">${label}</span>`;
  });
  x = x.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  x = x.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  x = x.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>");
  return x;
}
function wiki(lines) {
  const out = [];
  for (const raw of lines) {
    const line = raw.replace(/\t/g, "    ");
    if (/^\s*%%/.test(line)) continue;
    let m;
    if ((m = line.match(/^\s*(=+)\s*(.*?)\s*\1\s*$/)) || (m = line.match(/^(#+)\s+(.*)$/))) { out.push(`<h4>${inline(m[2])}</h4>`); continue; }
    if (!line.trim()) continue;
    const indent = line.length - line.trimStart().length;
    if ((m = line.match(/^\s*[-*]\s+\[(.)\]\s+(.*)$/))) {
      const p = Math.max(0, PROGRESS.indexOf(m[1] === "X" ? "x" : m[1]));
      out.push(`<div style="margin-left:${indent * 5}px">${CIRCLES[p]} ${inline(m[2])}</div>`);
    } else if ((m = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/))) {
      out.push(`<div style="margin-left:${indent * 5 + 4}px">• ${inline(m[1])}</div>`);
    } else {
      out.push(`<p style="margin-left:${indent * 5}px">${inline(line.trim())}</p>`);
    }
  }
  return h("div", { class: "wiki", html: out.join("") });
}

// ── views ───────────────────────────────────────────────────────────────────────
const KANBAN = [
  { key: "open", title: "Offen ○", test: (t) => !t.done && !t.delegated && t.progress === 0, drop: () => ({ status: " " }) },
  { key: "doing", title: "In Arbeit ◑", test: (t) => !t.done && !t.delegated && t.progress > 0, drop: () => ({ status: "o" }) },
  { key: "wait", title: "Wartet →", test: (t) => !t.done && t.delegated, drop: (t) => (t.done ? { status: " ", delegated: true } : { delegated: true }) },
  { key: "done", title: "Erledigt ●", test: (t) => t.done, drop: () => ({ status: "x" }) },
];
function kanbanDrop(col) {
  return (t) => {
    if (col.test(t)) return;
    const changes = col.drop(t);
    if (["open", "doing"].includes(col.key) && t.delegated) changes.delegated = false;
    update(t, changes);
  };
}
function kanbanBoard(todos, keyPrefix = "", laneFile = null) {
  const slot = "k:" + keyPrefix;
  const open = () => { S.weekAdd = slot; renderMain(); };
  const board = h("div", { class: "board", style: "grid-template-columns: repeat(4, minmax(220px, 1fr))" },
    KANBAN.map((col) => {
      const all = sortTodos(todos.filter(col.test));
      let shown = all, tail = null;
      if (col.key === "open" && !S.expanded[slot]) {
        const end = isoOf(addDays(parseISO(today()), 6 - weekday(parseISO(today()))));
        const main = all.filter((t) => t.urgent || t.important || (t.date && t.date <= end));
        if (main.length < all.length) {
          shown = main;
          tail = h("button", { class: "more", title: "Todos ohne !, * oder Datum diese Woche", onclick: () => { S.expanded[slot] = true; renderMain(); } },
            `+ ${all.length - main.length} weitere`);
        }
      } else if (col.key === "open" && all.length > 0) {
        tail = h("button", { class: "more", onclick: () => { S.expanded[slot] = false; renderMain(); } }, "weniger zeigen");
      }
      return column({
      title: col.title, key: keyPrefix + col.key, todos: shown, count: all.length, tail, onDrop: kanbanDrop(col),
      extra: col.key === "done" && todos.some((t) => t.done)
        ? h("button", { class: "ghost", title: "Erledigte ins history.wiki verschieben", onclick: () => archiveDialog(todos.filter((t) => t.done)) }, "→ History")
        : col.key === "open" ? h("button", { class: "plus", title: "neues Todo (oder Doppelklick in die Spalte)", onclick: open }, "＋") : null,
      top: col.key === "open" && S.weekAdd === slot ? quickAdd(null, slot, laneFile) : null,
      });
    }));
  const openCards = board.querySelector(`[data-scroll="${keyPrefix}open"]`);
  openCards.classList.add("dbl");
  openCards.title = "Doppelklick: neues Todo";
  openCards.addEventListener("dblclick", (e) => { if (!e.target.closest(".card, a, button, input, select")) { window.getSelection()?.removeAllRanges(); open(); } });
  return board;
}
function viewKanban() {
  const todos = visible();
  if (!ui.lanes) return kanbanBoard(todos);
  const files = S.state.files.filter((f) => todos.some((t) => t.file === f));
  return h("div", {}, files.map((f) => h("div", { class: "lane" }, h("h4", {}, f), kanbanBoard(todos.filter((t) => t.file === f), f + ":", f))));
}

function viewWeek() {
  const now = parseISO(today());
  const monday = addDays(now, -weekday(now) + 7 * S.weekOffset);
  const days = [...Array(7)].map((_, i) => addDays(monday, i));
  const todos = visible();
  const inCurrentWeek = S.weekOffset === 0;
  const cols = [column({
    title: "Pool · ohne Datum", key: "pool", cls: "tall",
    todos: sortTodos(todos.filter((t) => !t.done && !t.date)), onDrop: (t) => t.date && update(t, { date: null }),
    cardOpts: { noDate: true }, top: S.weekAdd === "pool" ? quickAdd(null) : null,
  })];
  for (const d of days) {
    const iso = isoOf(d);
    const isToday = iso === today();
    const list = todos.filter((t) => (t.date === iso && (ui.showDone || !t.done)) || (isToday && inCurrentWeek && isOverdue(t)));
    cols.push(column({
      title: (isToday ? "Heute · " : "") + short(d), key: "d" + iso, cls: "tall", headCls: isToday ? "today" : "",
      todos: sortTodos(list), onDrop: (t) => t.date !== iso && update(t, { date: iso }),
      cardOpts: { noDate: !isToday },
      top: [eventsOn(iso).length ? h("div", { class: "events" }, eventsOn(iso).map(eventEl)) : null,
        S.weekAdd === iso ? quickAdd(iso) : null],
    }));
  }
  // double click on free space in a column: new todo for that day (pool: without date)
  cols.forEach((col, i) => {
    const target = i === 0 ? "pool" : isoOf(days[i - 1]);
    const cards = col.querySelector(".cards");
    cards.classList.add("dbl");
    cards.title = i === 0 ? "Doppelklick: neues Todo ohne Datum" : `Doppelklick: neues Todo für ${short(days[i - 1])}`;
    cards.addEventListener("dblclick", (e) => {
      if (e.target.closest(".card, a, button, input, select")) return;
      window.getSelection()?.removeAllRanges();
      S.weekAdd = target;
      renderMain();
    });
  });
  return h("div", { class: "board", style: "grid-template-columns: minmax(220px, 1.25fr) repeat(7, minmax(150px, 1fr))" }, cols);
}

function defaultFile(preferred) {
  const files = S.state.files;
  for (const f of [preferred, ui.project !== ALL ? ui.project : null, ui.captureFile]) if (f && files.includes(f)) return f;
  return files[0];
}
function quickAdd(iso, slot = iso || "pool", preferred = null) {
  const file = h("select", { title: "Datei", onchange: (e) => { ui.captureFile = e.target.value; saveUi(); } },
    S.state.files.map((f) => h("option", { value: f, selected: f === defaultFile(preferred) }, f)));
  let filled = false; // gemma already turned the text into a todo line
  const input = h("input", {
    placeholder: (iso ? `Todo für ${short(parseISO(iso))}` : "Neues Todo") + " … (* ! @fr · @llm …)",
    title: "* wichtig  ! dringend  @fr @+3 @26.11. Datum  ·  @llm am Anfang: gemma formuliert und wählt die Datei",
    onkeydown: (e) => { if (e.key === "Escape") { e.stopPropagation(); S.weekAdd = null; renderMain(); } },
  });
  return h("form", {
    class: "quickadd", onsubmit: async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      if (!filled && text.toLowerCase().startsWith("@llm")) {
        const r = await busy(null, () => api("/api/llm/parse", { text: text.slice(4).trim(), current: file.value }));
        if (!r) return;
        input.value = r.text;
        if (r.file) file.value = r.file;
        filled = true;
        toast(`✦ gemma-Vorschlag für ${file.value}: prüfen, Enter speichert`);
        return;
      }
      const [y, m, d] = iso ? iso.split("-") : [];
      const dated = iso && !/(^|\s)@\S/.test(text) ? `${text} @${d}.${m}.${y}` : text;
      S.weekAdd = null; // close after adding (on an error it opens again with the text)
      ui.captureFile = file.value; saveUi();
      const done = await act(api("/api/todo/add", { file: file.value, text: dated }), (r) => `zu ${file.value}: ${r.text}`);
      if (!done) { S.weekAdd = slot; renderMain(); $(".quickadd input").value = text; }
    },
  }, input, file);
}

// ── Heute ───────────────────────────────────────────────────────────────────────
function viewToday() {
  const iso = today();
  const open = S.state.todos.filter((t) => !t.done && !(t.parent && S.byId[t.parent] && !t.date));
  const overdue = open.filter((t) => t.date && t.date < iso).sort((a, b) => (a.date < b.date ? -1 : 1));
  const due = sortTodos(open.filter((t) => t.date === iso));
  const doing = sortTodos(open.filter((t) => t.progress > 0 && !(t.date && t.date <= iso)));
  const urgent = sortTodos(open.filter((t) => t.urgent && !t.date && t.progress === 0));
  const doneToday = S.state.todos.filter((t) => t.done && t.done_at && t.done_at.startsWith(iso)).sort((a, b) => (a.done_at < b.done_at ? -1 : 1));
  const archivedToday = (S.history?.items || []).filter((i) => i.date === iso);
  const group = (title, list, cls = "") => list.length > 0 && [h("div", { class: "tgroup " + cls }, `${title} (${list.length})`), list.map((t) => card(t))];

  // column 1: what to do today
  const slot = "today";
  const openAdd = () => { S.weekAdd = slot; renderMain(); };
  const todoCards = h("div", { class: "cards dbl", dataset: { scroll: "t-todo" }, title: "Doppelklick: neues Todo für heute · hierher ziehen: auf heute setzen" },
    group("Überfällig", overdue, "red"), group("Heute", due, "yellow"), group("In Arbeit", doing), group("! Dringend, ohne Datum", urgent),
    !(overdue.length || due.length || doing.length || urgent.length) && h("div", { class: "empty" }, "nichts für heute geplant: ☀ Tagesstart oder ✦ Vorschläge"));
  dropZone(todoCards, (t) => t.date !== iso && update(t, t.done ? { date: iso, status: " " } : { date: iso }, "auf heute"));
  todoCards.addEventListener("dblclick", (e) => { if (!e.target.closest(".card, a, button, input, select")) { window.getSelection()?.removeAllRanges(); openAdd(); } });
  const col1 = h("section", { class: "col tall t-todo" },
    h("h3", {}, h("span", {}, "Zu tun ", h("span", { class: "n" }, overdue.length + due.length + doing.length + urgent.length)),
      h("button", { class: "plus", title: "neues Todo für heute (oder Doppelklick)", onclick: openAdd }, "＋")),
    S.weekAdd === slot ? quickAdd(iso, slot) : null, todoCards);

  // column 2: meetings as a day timeline, then what got done
  const now = new Date();
  const meetings = eventsOn(iso);
  const agenda = h("div", { class: "agenda" }, meetings.length ? meetings.map((e) => {
    const running = !e.all_day && new Date(e.start) <= now && new Date(e.end) > now;
    const past = !e.all_day && new Date(e.end) <= now;
    return h("div", { class: `ev${e.all_day ? " allday" : ""}${running ? " now" : ""}${past ? " past" : ""}${e.free || e.tentative ? " soft" : ""}` },
      h("span", { class: "time" }, e.all_day ? "ganztägig" : `${hhmm(e.start)}–${hhmm(e.end)}`),
      h("span", { class: "what" }, e.title, e.location && h("span", { class: "sub" }, " · " + e.location)),
      running && h("span", { class: "badge" }, "läuft"));
  }) : h("div", { class: "empty" }, S.cal.configured ? "keine Termine heute" : "Kalender nicht eingerichtet"));
  const doneCards = h("div", { class: "cards", dataset: { scroll: "t-done" }, title: "hierher ziehen: erledigt" },
    doneToday.map((t) => card(t)),
    archivedToday.map((i) => h("div", { class: "done-item" }, h("span", { class: "t" }, i.time ? "✓ " + i.time : "✓"), h("span", {}, i.text), h("span", { class: "chip" }, i.project))),
    !doneToday.length && !archivedToday.length && h("div", { class: "empty" }, "noch nichts abgehakt · Karte hierher ziehen"));
  dropZone(doneCards, (t) => !t.done && update(t, { status: "x" }, "erledigt 🎉"));
  const col2 = h("div", { class: "tcol t-side" },
    h("section", { class: "col" }, h("h3", {}, h("span", {}, "Termine ", h("span", { class: "n" }, meetings.length))), agenda),
    h("section", { class: "col" }, h("h3", {}, h("span", {}, "Erledigt heute ", h("span", { class: "n" }, doneToday.length + archivedToday.length))), doneCards));

  // column 3: notes of today
  const target = h("select", {}, h("option", { value: DIARY }, "Tagesnotiz"), S.state.files.map((f) => h("option", { value: f }, f)));
  const input = h("input", { placeholder: "Notiz …" });
  const notes = (S.journal || []).filter((e) => e.date === iso);
  const col3 = h("section", { class: "col tall t-notes" },
    h("h3", {}, h("span", {}, "Notizen heute ", h("span", { class: "n" }, notes.reduce((n, e) => n + e.lines.length, 0)))),
    h("form", {
      class: "quickadd noteadd", onsubmit: (e) => {
        e.preventDefault();
        if (!input.value.trim()) return;
        act(api("/api/note", { target: target.value, text: input.value }), "Notiz gespeichert");
        input.value = "";
      },
    }, input, target),
    h("div", { class: "cards", dataset: { scroll: "t-notes" } },
      notes.length ? notes.map((e) => h("div", { class: "entry" }, h("div", { class: "src" }, e.source), wiki(e.lines)))
        : h("div", { class: "empty" }, "noch keine Notizen heute")));
  return h("div", { class: "today" }, col1, col2, col3);
}

function viewMatrix() {
  const todos = visible({ includeDone: false });
  const quad = (title, sub, cls, imp, urg) => column({
    title: h("span", {}, title, " ", h("small", {}, sub)), key: "m" + cls, cls,
    todos: sortTodos(todos.filter((t) => t.important === imp && t.urgent === urg)),
    onDrop: (t) => (t.important !== imp || t.urgent !== urg) && update(t, { important: imp, urgent: urg }),
  });
  return h("div", { class: "matrix" },
    quad("Sofort erledigen", "* wichtig · ! dringend", "q-do", true, true),
    quad("Einplanen", "* wichtig · nicht dringend", "q-plan", true, false),
    quad("Delegieren / schnell weg", "nicht wichtig · ! dringend", "q-delegate", false, true),
    quad("Später / streichen", "weder noch", "q-drop", false, false));
}

function lastNotes() {
  const last = {};
  for (const e of S.journal || []) if (!(e.source in last)) last[e.source] = e;
  return last;
}
const isProject = (page) => (S.projList || []).some((p) => p.page === page && p.exists);
function viewProjects() {
  if (S.projectOpen) return viewProject(S.projectOpen);
  const last = lastNotes();
  const projs = S.projList || [];
  const pageCard = (f, proj) => {
    const all = S.state.todos.filter((t) => t.file === f);
    if (!S.state.files.includes(f)) return h("div", { class: "pcard" }, h("h3", {}, f));
    const open = all.filter((t) => !t.done);
    const done = all.length - open.length;
    const next = open.filter((t) => t.date && t.date >= today()).map((t) => t.date).sort()[0];
    const claude = open.filter((t) => t.section === "Von Claude").length;
    const note = last[f];
    const sb = proj?.steckbrief || {};
    return h("div", { class: "pcard" + (proj ? " project" : ""), onclick: () => openProject(f) },
      h("h3", {}, proj && proj.name !== f ? `${proj.name} · ${f}` : f),
      proj && h("div", { class: "sb" }, ["Workspace", "Dokumente", "GitLab", "Agent"].map((k) =>
        h("span", { class: "sbchip" + (sb[k]?.length ? " ok" : ""), title: (sb[k] || []).join("\n") || "im Steckbrief noch leer" }, (sb[k]?.length ? "✓ " : "· ") + k))),
      h("div", { class: "stats" },
        h("span", {}, h("b", {}, open.length), " offen"),
        open.some(isOverdue) && h("span", { class: "date overdue" }, open.filter(isOverdue).length + " überfällig"),
        open.some((t) => t.progress > 0) && h("span", {}, h("b", {}, open.filter((t) => t.progress > 0).length), " in Arbeit"),
        next && h("span", { class: "date" }, "nächstes: " + dayLabel(next)),
        claude > 0 && h("span", { class: "chip claude" }, claude + " von Claude")),
      h("div", { class: "bar", title: `${done} von ${all.length} erledigt` }, h("span", { style: `width:${all.length ? (100 * done) / all.length : 0}%` })),
      h("div", { class: "last" }, note ? `${dayLabel(note.date)}: ${note.lines[0].replace(/^\s*-\s*/, "")}` : "keine datierten Notizen"));
  };
  const projectPages = new Set(projs.map((p) => p.page));
  return h("div", {},
    h("div", { class: "section-title" }, "Projekte (aus dem Index: === Name === mit einer Seite)"),
    h("div", { class: "grid" }, projs.map((p) => p.exists ? pageCard(p.page, p)
      : h("div", { class: "pcard project" }, h("h3", {}, p.name), h("div", { class: "sub" }, `Seite „${p.page}“ gibt es noch nicht`),
        h("button", { class: "ghost", style: "margin-top: 10px", onclick: (e) => { e.stopPropagation(); act(api("/api/project/create", { page: p.page }), `${p.page}.wiki angelegt`).then(() => loadViewData(true)).then(renderMain); } }, "Seite anlegen")))),
    h("div", { class: "section-title", style: "margin-top: 22px" }, "Weitere Seiten"),
    h("div", { class: "grid" }, S.state.files.filter((f) => !projectPages.has(f)).map((f) => pageCard(f, null))));
}
async function openProject(name) {
  S.projectOpen = name;
  S.projectData = null;
  S.projectDetails = null;
  S.editSteck = false;
  await loadViewData();
  renderFilters();
  renderMain();
}
function viewProject(name) {
  const all = S.state.todos.filter((t) => t.file === name);
  const bySection = new Map();
  for (const t of all.slice().sort((a, b) => a.line - b.line)) {
    const key = t.section || "Ohne Abschnitt";
    if (!bySection.has(key)) bySection.set(key, []);
    bySection.get(key).push(t);
  }
  const addInput = h("input", { placeholder: "Neues Todo in " + name + " …  (landet unter == Todos ==)" });
  const left = h("div", {},
    h("form", {
      class: "inline-add panel", onsubmit: (e) => {
        e.preventDefault();
        if (!addInput.value.trim()) return;
        act(api("/api/todo/add", { file: name, text: addInput.value }), "hinzugefügt");
        addInput.value = "";
      },
    }, addInput, h("button", { class: "primary" }, "+")),
    [...bySection].map(([section, list]) => {
      const cards = h("div", { class: "cards" }, list.map((t) => card(t, { noFile: true, indent: true })));
      const queue = section === QUEUE;
      const running = queue && S.projectDetails?.queue_running;
      return h("div", { class: "panel" + (queue ? " queue" : "") },
        h("h3", {}, h("span", {}, section, " ", h("span", { class: "n" }, list.filter((t) => !t.done).length + " offen")),
          list.some((t) => t.done) && h("button", { class: "ghost", onclick: () => archiveDialog(list.filter((t) => t.done)) }, "→ History"),
          queue && (running
            ? h("span", { class: "chip claude", title: "Neue Aufträge (＋ Warteschlange) gehen direkt an die laufende Sitzung" }, "● läuft")
            : h("button", {
              class: "ghost", title: "eine Claude-Sitzung für alle Aufträge hier: Plan zur Freigabe, dann durcharbeiten; unabhängige parallel (Subagents)",
              onclick: () => startQueue(name),
            }, "▶ starten"))),
        queue && !list.length && h("div", { class: "empty" }, "leer"),
        cards);
    }),
    !all.length && h("div", { class: "empty" }, "keine Todos"));
  const noteInput = h("input", { placeholder: "Notiz zu " + name + " …  (unter == Notizen ==, heute)" });
  const det = S.projectDetails;
  if (isProject(name) && det) left.prepend(steckPanel(name, det));
  const right = h("div", {},
    det && det.waiting && h("div", { class: "panel" }, h("h3", {}, "Wartet auf deine Entscheidung · STATUS.md"), wiki(det.waiting.split("\n"))),
    det && det.open && h("details", { class: "panel" }, h("summary", {}, "Gerade offen · PLANNING.md"), wiki(det.open.split("\n"))),
    det && det.documents.length > 0 && h("div", { class: "panel" },
      h("h3", {}, `Dokumente (zuletzt geändert)`, h("button", { class: "ghost", onclick: () => act(api("/api/project/open", { page: name, kind: "docs" }), "Ordner geöffnet") }, "Ordner")),
      det.documents.map((d) => h("div", {
        class: "doc", title: d.root + "/" + d.rel,
        onclick: () => act(api("/api/project/open", { page: name, kind: "file", rel: d.rel, index: det.docdirs.indexOf(d.root) }), `${d.name} geöffnet`),
      }, h("span", { class: "ext" }, d.ext), h("span", { class: "rel" }, d.rel), h("span", { class: "sub" }, dayLabel(d.changed))))),
    h("form", {
      class: "inline-add panel", onsubmit: (e) => {
        e.preventDefault();
        if (!noteInput.value.trim()) return;
        act(api("/api/note", { target: name, text: noteInput.value }), "Notiz gespeichert");
        noteInput.value = "";
      },
    }, noteInput, h("button", { class: "primary" }, "Notiz")),
    (S.projectData?.sections || []).filter((s) => s.lines.length).map((s) =>
      h("div", { class: "panel" }, s.title && h("h3", {}, s.title), wiki(s.lines))));
  return h("div", { class: "split" }, left, right);
}

function steckPanel(page, det) {
  const sb = det.steckbrief;
  const open = (kind, label) => act(api("/api/project/open", { page, kind }), label);
  if (S.editSteck) {
    const inputs = {};
    const form = h("form", {
      class: "panel form steck", onsubmit: async (e) => {
        e.preventDefault();
        const fields = {};
        for (const [k, el] of Object.entries(inputs)) fields[k] = el.value.split("\n").map((v) => v.trim()).filter(Boolean);
        S.editSteck = false;
        await act(api("/api/project/steckbrief", { page, fields }), "Steckbrief gespeichert");
        await loadViewData(true); renderMain();
      },
    }, h("h3", {}, "Steckbrief bearbeiten"),
    det.fields.map((k) => {
      const multi = k === "Workspace" || k === "Dokumente";
      inputs[k] = multi ? h("textarea", { rows: 2, style: "min-height: 0", placeholder: "Pfad, einer pro Zeile" }, (sb[k] || []).join("\n"))
        : h("input", { type: "text", value: (sb[k] || []).join(" "), placeholder: { GitLab: "Gruppe oder Projekt, z. B. group/project", Board: "Link", Agent: "z. B. claude (Devcontainer)", Stichworte: "kommagetrennt" }[k] || "" });
      return [h("label", { class: "f" }, k), inputs[k]];
    }),
    h("div", { class: "btnrow", style: "margin-top: 12px" }, h("button", { class: "primary" }, "Speichern"),
      h("button", { class: "ghost", type: "button", onclick: () => { S.editSteck = false; renderMain(); } }, "Abbrechen")));
    return form;
  }
  const rows = det.fields.filter((k) => sb[k]?.length).flatMap((k) => [h("span", {}, k), h("span", {}, sb[k].join(" · "))]);
  const gl = (sb.GitLab || [])[0];
  return h("div", { class: "panel steck" },
    h("h3", {}, "Steckbrief", h("button", { class: "ghost", onclick: () => { S.editSteck = true; renderMain(); } }, "bearbeiten")),
    rows.length ? h("div", { class: "kv" }, rows) : h("div", { class: "empty" }, "noch leer: Workspace, Dokumente, GitLab … eintragen"),
    h("div", { class: "btnrow" },
      det.workspaces.length > 0 && h("button", { class: "ghost", title: det.workspaces[0], onclick: () => open("code", "VS Code geöffnet") }, "VS Code"),
      det.workspaces.length > 0 && h("button", { class: "ghost", onclick: () => open("terminal", "Terminal geöffnet") }, "Terminal"),
      det.docdirs.length > 0 && h("button", { class: "ghost", onclick: () => open("docs", "Dokumente geöffnet") }, "Dokumente"),
      gl && h("a", { class: "ghost", href: `${det.gitlab_url}/${gl}`, target: "_blank", rel: "noopener", style: "text-decoration: none" }, "GitLab"),
      (sb.Board || [])[0] && h("a", { class: "ghost", href: sb.Board[0], target: "_blank", rel: "noopener", style: "text-decoration: none" }, "Board"),
      h("button", { class: "ghost", title: "Projektkontext als Markdown für einen Agenten oder ein KI-Werkzeug", onclick: async () => copyText((await api("/api/briefing?page=" + encodeURIComponent(page))).text, "Briefing") }, "Briefing kopieren"),
      det.workspaces.length > 0 && h("button", {
        class: "ghost", title: "Claude Code im Workspace öffnen, mit dem Projekt-Briefing als Kontext; wartet auf deine Anweisungen",
        onclick: () => runClaude({ page }, "/api/claude/chat"),
      }, "▶ Claude"),
      h("button", {
        class: "ghost", title: "Claude Code in einem Terminal starten, das alle offenen '-> Claude:'-Todos dieser Seite abarbeitet",
        onclick: () => runClaude({ page }),
      }, `▶ Claude-Aufträge (${S.state.todos.filter((t) => t.file === page && !t.done && /^Claude:/.test(t.body)).length})`)),
    det.guides.length > 0 && h("div", { class: "sub", style: "margin-top: 8px" }, "Agent-Anleitungen im Workspace: " + det.guides.map((g) => g.split("/").pop()).join(", ")));
}
async function copyText(text, what) {
  try { await navigator.clipboard.writeText(text); toast(`${what} in der Zwischenablage`); } catch { textModal(what, text); }
}
function textModal(title, text, actions = []) {
  const back = $("#modal");
  const area = h("textarea", { class: "textresult" }, text);
  const close = () => { back.hidden = true; back.replaceChildren(); };
  back.replaceChildren(h("div", { class: "modal" }, h("h2", {}, title), area,
    h("div", { class: "actions" },
      actions.map(([label, fn]) => h("button", { class: "ghost", onclick: async () => { await fn(area.value); close(); } }, label)),
      h("button", { class: "ghost", onclick: async () => { await copyText(area.value, title); } }, "kopieren"),
      h("button", { class: "primary", onclick: close }, "schließen"))));
  back.onclick = (e) => { if (e.target === back) close(); };
  back.hidden = false;
  area.focus();
}

function viewJournal() {
  const target = h("select", {}, h("option", { value: DIARY }, "Tagesnotiz"), S.state.files.map((f) => h("option", { value: f }, f)));
  const input = h("input", { placeholder: "Notiz …" });
  const form = h("form", {
    class: "inline-add panel", onsubmit: (e) => {
      e.preventDefault();
      if (!input.value.trim()) return;
      act(api("/api/note", { target: target.value, text: input.value }), "Notiz gespeichert");
      input.value = "";
    },
  }, target, input, h("button", { class: "primary" }, "Notiz"));
  if (S.hits) {
    const words = S.journalQuery.toLowerCase().split(/\s+/).filter(Boolean);
    const mark = (text) => {
      let x = esc(text);
      for (const w of words) x = x.replace(new RegExp(w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), (m) => `<mark>${m}</mark>`);
      return x;
    };
    return h("div", { class: "journal" }, form,
      h("div", { class: "panel" }, h("h3", {}, `${S.hits.length} Treffer für „${S.journalQuery}“`),
        S.hits.map((hit) => h("div", { class: "hit" }, h("span", { class: "chip" }, hit.file), h("span", { html: mark(hit.text) })))));
  }
  // top: the notes (with the meetings of those days) · below: the log of finished / archived todos
  const show = ui.jShow, src = S.jSource || "";
  const since = (key) => (S.jOlder[key] ? "0000-00-00" : isoOf(addDays(parseISO(today()), -30)));
  const heading = (iso) => `${dayLabel(iso)}${["heute", "gestern"].includes(dayLabel(iso)) ? " · " + short(parseISO(iso)) : ""}${parseISO(iso).getFullYear() !== parseISO(today()).getFullYear() ? " " + parseISO(iso).getFullYear() : ""}`;
  const olderBtn = (key, hidden) => hidden > 0 && h("button", { class: "more", onclick: () => { S.jOlder[key] = true; renderMain(); } }, `ältere anzeigen (${hidden} Tage)`);

  const days = new Map();
  const day = (iso) => { if (!days.has(iso)) days.set(iso, { notes: [], events: [] }); return days.get(iso); };
  if (show.notes !== false) for (const e of S.journal || []) if (!src || e.source === src) day(e.date).notes.push(e);
  if (show.events !== false && (!src || src === DIARY)) for (const e of S.jCal?.events || []) if (e.date <= today() && !e.free) day(e.date).events.push(e);
  // meetings come along with the notes of their day; a day with meetings only is shown just for today
  const noteDays = [...days].filter(([iso, d]) => iso <= today() && (d.notes.length || (iso === today() && d.events.length)))
    .sort((a, b) => (a[0] < b[0] ? 1 : -1));
  const notesShown = noteDays;

  const log = new Map();
  const logDay = (iso) => { if (!log.has(iso)) log.set(iso, []); return log.get(iso); };
  const pending = show.done !== false ? sortTodos(S.state.todos.filter((t) => t.done && t.done_at && (!src || t.file === src)))
    .sort((a, b) => (a.done_at < b.done_at ? 1 : -1)) : [];
  if (show.done !== false) for (const i of S.history?.items || []) if (!src || i.project === src) logDay(i.date).push(i);
  const logDays = [...log].sort((a, b) => (a[0] < b[0] ? 1 : -1));
  const logShown = logDays.filter(([iso]) => iso >= since("log"));
  const doneRow = (x) => h("div", { class: "done-item" }, h("span", { class: "t" }, x.time ? "✓ " + x.time : "✓"), h("span", {}, x.text), h("span", { class: "chip" }, x.project));

  const counts = activityCounts();
  const monday = isoOf(addDays(parseISO(today()), -weekday(parseISO(today()))));
  const sum = (from) => Object.entries(counts).filter(([iso]) => iso >= from && iso <= today()).reduce((a, [, n]) => a + n, 0);
  const jump = (iso) => {
    let target = document.getElementById("jn-" + iso) || document.getElementById("jl-" + iso);
    if (!target && show.done !== false && iso < since("log")) { S.jOlder.log = true; renderMain(); target = document.getElementById("jl-" + iso); }
    if (target) { target.scrollIntoView({ behavior: "smooth", block: "start" }); target.classList.add("flash"); setTimeout(() => target.classList.remove("flash"), 1200); }
    else toast(`${short(parseISO(iso))}: keine Notizen oder Einträge`);
  };
  const doneNotArchived = S.state.todos.filter((t) => t.done);
  const activity = h("aside", { class: "jside" }, h("div", { class: "panel" },
    h("h3", {}, "Aktivität · 26 Wochen"),
    heatmap(counts, 26, jump),
    h("div", { class: "heatlegend" }, "weniger ", ["", "l1", "l2", "l3", "l4"].map((l) => h("span", { class: "hl " + l })), " mehr"),
    h("div", { class: "kv", style: "margin-top: 10px" },
      h("span", {}, "diese Woche"), h("b", {}, sum(monday)),
      h("span", {}, "letzte 30 Tage"), h("b", {}, sum(isoOf(addDays(parseISO(today()), -30))))),
    doneNotArchived.length > 0 && h("div", { class: "btnrow", style: "margin-top: 10px; align-items: center" },
      h("span", { class: "sub" }, `${doneNotArchived.length} erledigt, noch nicht archiviert`),
      h("button", { class: "ghost", onclick: () => archiveDialog(doneNotArchived) }, "→ History")),
    h("div", { class: "sub", style: "margin-top: 6px" }, "Klick auf einen Tag springt zu seinen Notizen bzw. seinem Log.")),
    reviewPanels());
  return h("div", { class: "jwrap" }, h("div", { class: "journal" }, form,
    h("div", { class: "section-title" }, "Notizen"),
    notesShown.map(([iso, d]) => h("div", { class: "day", id: "jn-" + iso },
      h("h3", {}, heading(iso)),
      d.events.length > 0 && h("div", { class: "jday-events" }, d.events.map(eventEl)),
      d.notes.map((e) => h("div", { class: "entry" }, h("div", { class: "src" }, e.source, e.heading && !/^\d{2}\.\d{2}/.test(e.heading) ? " · " + e.heading : ""), wiki(e.lines))))),
    !noteDays.length && h("div", { class: "empty" }, show.notes === false && show.events === false ? "Notizen und Termine ausgeblendet" : "keine Notizen für diese Auswahl"),
    show.done !== false && [
      h("div", { class: "section-title", style: "margin-top: 26px" }, "Log · erledigte und archivierte Todos"),
      pending.length > 0 && h("div", { class: "done-list" }, h("div", { class: "src" }, `abgehakt, noch nicht archiviert (${pending.length})`),
        pending.map((t) => doneRow({ text: t.body, project: t.file, time: `${dayLabel(t.done_at.slice(0, 10))} ${t.done_at.slice(11, 16)}` }))),
      logShown.map(([iso, items]) => h("div", { class: "done-list", id: "jl-" + iso }, h("div", { class: "src" }, `${heading(iso)} · ${items.length}`),
        items.sort((a, b) => ((a.time || "") < (b.time || "") ? -1 : 1)).map(doneRow))),
      !logDays.length && !pending.length && h("div", { class: "empty" }, "noch nichts archiviert"),
      olderBtn("log", logDays.length - logShown.length)]), activity);
}

// ── GitLab tab
function glFiltered() {
  const g = S.gl;
  const words = g.query.toLowerCase().split(/\s+/).filter(Boolean);
  return (g.data?.items || []).filter((i) =>
    (g.kind === "all" || i.kind === g.kind) && (!g.project || i.project === g.project) && (!g.label || i.labels.includes(g.label))
    && words.every((w) => (i.title + " " + i.ref + " " + i.labels.join(" ")).toLowerCase().includes(w)));
}
function glRow(i, linked) {
  return h("div", { class: "glrow" },
    h("span", { class: "kind " + i.kind }, i.kind === "mr" ? "MR" : "Issue"),
    h("div", { class: "grow" },
      h("a", { class: "t", href: i.url, target: "_blank", rel: "noopener" }, i.title),
      h("div", { class: "sub" }, `${i.short} · ${i.why}${i.updated ? " · " + dayLabel(i.updated) : ""}${i.assignees?.length ? " · " + i.assignees.join(", ") : ""}`),
      i.labels.length > 0 && h("div", {}, i.labels.map((l) => h("span", { class: "lbl" }, l)))),
    linked.has(i.url) ? h("span", { class: "sub", title: "es gibt schon ein Todo mit diesem Link" }, "✓ Todo")
      : h("button", {
        class: "ghost", title: `als Todo in ${defaultFile()} anlegen (die zuletzt benutzte Datei; im Formular rechts wählbar)`,
        onclick: () => { const f = defaultFile(); act(api("/api/todo/add", { file: f, text: `${i.title.replace(/[\[\]|]/g, " ")} [[${i.url}|${i.short}]]` }), `Todo in ${f} angelegt`); },
      }, "＋ Todo"));
}
async function glHide(project, hide) {
  await act(api("/api/gitlab/hide", { project, hide }), hide ? `${project} ausgeblendet` : `${project} wieder sichtbar`);
  S.gl.projects = null;
  await loadViewData("fresh");
  renderFilters();
  renderMain();
}
function glHiddenDialog() {
  const hidden = S.gl.data?.hidden || [];
  checklistModal({
    title: "Ausgeblendete GitLab-Projekte (Haken weg = wieder zeigen)",
    items: hidden.map((p) => ({ label: p })), okText: "übernehmen", allowEmpty: true,
    onApply: async (chosen) => {
      const keep = new Set(chosen.map((c) => c.label));
      for (const p of hidden) if (!keep.has(p)) await api("/api/gitlab/hide", { project: p, hide: false }).catch(() => null);
      S.gl.projects = null;
      await loadViewData("fresh");
      renderFilters();
      renderMain();
    },
  });
}
function viewGitlab() {
  const g = S.gl;
  if (!g.data) return h("div", { class: "empty spin" }, "lade GitLab");
  const linked = new Set(S.state.todos.flatMap((t) => t.links || []));
  const items = glFiltered();
  const byProject = new Map();
  for (const i of items) { if (!byProject.has(i.project)) byProject.set(i.project, []); byProject.get(i.project).push(i); }
  const left = h("div", {},
    g.data.error ? h("div", { class: "panel calhint err" }, g.data.error) : null,
    !g.data.error && !items.length ? h("div", { class: "panel empty" }, "nichts gefunden") : null,
    [...byProject].map(([project, list]) => h("div", { class: "panel" },
      h("h3", {}, h("span", {}, project.split("/").slice(-2).join("/"), " ", h("span", { class: "n" }, list.length)),
        h("span", {}, h("span", { class: "sub", title: project }, project.split("/").slice(0, -2).join("/") + " "),
          h("button", { class: "ghost", title: `${project} hier, in der Seitenleiste und im Formular nicht mehr zeigen`, onclick: () => glHide(project, true) }, "ausblenden"))),
      list.map((i) => glRow(i, linked)))));
  return h("div", { class: "split", style: "grid-template-columns: minmax(420px, 1.6fr) minmax(340px, 1fr)" }, left, glForm());
}
function glForm() {
  const g = S.gl;
  const projects = g.projects?.projects || [];
  const pre = g.prefill || {};
  const preferred = ui.glProject && projects.some((p) => String(p.id) === String(ui.glProject)) ? String(ui.glProject)
    : String((projects.find((p) => p.path.startsWith("group/project")) || projects[0] || {}).id || "");
  const project = h("select", {}, projects.map((p) => h("option", { value: p.id, selected: String(p.id) === preferred }, p.path)));
  const title = h("input", { type: "text", placeholder: "Titel", value: pre.title || "", oninput: (e) => { g.prefill = { ...(g.prefill || {}), title: e.target.value }; } });
  const desc = h("textarea", { placeholder: "Beschreibung (Markdown)", oninput: (e) => { g.prefill = { ...(g.prefill || {}), description: e.target.value }; } }, pre.description || "");
  const assign = h("input", { type: "checkbox", checked: true });
  const asTodo = h("input", { type: "checkbox", checked: !g.fromTodo });
  const todoFile = h("select", { onchange: (e) => { ui.captureFile = e.target.value; saveUi(); } }, S.state.files.map((f) => h("option", { value: f, selected: f === defaultFile() }, f)));
  const labelBox = h("div", { class: "labelbox" }, h("span", { class: "sub" }, "Labels laden …"));
  const loadLabels = async () => {
    ui.glProject = project.value; saveUi();
    const id = project.value;
    if (!id) { labelBox.replaceChildren(); return; }
    if (!g.labels[id]) g.labels[id] = (await api("/api/gitlab/labels?project=" + id).catch(() => ({ labels: [] }))).labels;
    labelBox.replaceChildren(...(g.labels[id].length ? g.labels[id].map((l) => {
      const box = h("input", { type: "checkbox", checked: g.picked.has(l.name) });
      const lab = h("label", { class: g.picked.has(l.name) ? "on" : "", style: `border-left: 3px solid ${l.color || "var(--bg4)"}` }, box, l.name);
      box.addEventListener("change", () => { box.checked ? g.picked.add(l.name) : g.picked.delete(l.name); lab.classList.toggle("on", box.checked); });
      return lab;
    }) : [h("span", { class: "sub" }, "keine Labels")]));
  };
  project.addEventListener("change", () => { g.picked.clear(); loadLabels(); });
  setTimeout(loadLabels, 0);
  const submit = h("button", { class: "primary", type: "submit" }, "Issue anlegen");
  const form = h("form", {
    class: "panel form", onsubmit: async (e) => {
      e.preventDefault();
      if (!title.value.trim()) { toast("Titel fehlt", true); return; }
      submit.disabled = true; submit.textContent = "lege an …";
      try {
        const r = await api("/api/gitlab/issue", {
          project: project.value, title: title.value, description: desc.value, labels: [...g.picked], assign_me: assign.checked,
          todo_ref: g.fromTodo, todo_file: !g.fromTodo && asTodo.checked ? todoFile.value : null,
        });
        toast(`${r.issue.short} angelegt` + (g.fromTodo ? ", Todo verknüpft" : r.todo ? ", Todo angelegt" : ""));
        g.fromTodo = null; g.prefill = null; g.picked.clear();
        await loadViewData("fresh");
        await refresh();
      } catch (err) {
        toast(err.message, true);
        submit.disabled = false; submit.textContent = "Issue anlegen";
      }
    },
  },
  h("h3", {}, "Neues Issue", g.fromTodo && h("button", { class: "ghost", type: "button", onclick: () => { g.fromTodo = null; g.prefill = null; renderMain(); } }, "Verknüpfung lösen")),
  g.fromTodo && h("div", { class: "from" }, `aus Todo in ${g.fromTodo.file}: der Link wird ans Todo angehängt`),
  g.projects?.error && h("div", { class: "calhint err" }, g.projects.error),
  h("label", { class: "f" }, "Projekt"), project,
  h("label", { class: "f" }, "Titel"), title,
  h("label", { class: "f" }, "Beschreibung"), desc,
  h("label", { class: "f" }, "Labels"), labelBox,
  h("label", { class: "check" }, assign, "mir zuweisen"),
  !g.fromTodo && h("label", { class: "check" }, asTodo, "auch als Todo in ", todoFile),
  h("div", { class: "row", style: "margin-top: 14px; display: flex; gap: 8px; align-items: center" }, submit,
    h("span", { class: "sub" }, "legt das Issue sofort in GitLab an")));
  return h("div", {}, form);
}

// activity per day: archived (history.wiki) + ticked off but not archived yet
function activityCounts() {
  const counts = { ...(S.history?.days || {}) };
  for (const t of S.state.todos) if (t.done && t.done_at) counts[t.done_at.slice(0, 10)] = (counts[t.done_at.slice(0, 10)] || 0) + 1;
  return counts;
}
function heatmap(counts, weeks = 26, onPick = null) {
  const now = parseISO(today());
  const start = addDays(now, -weekday(now) - 7 * (weeks - 1));
  const cells = [];
  for (let i = 0; i < weeks * 7; i++) {
    const d = addDays(start, i);
    const n = counts[isoOf(d)] || 0;
    const lvl = n === 0 ? "" : n === 1 ? "l1" : n <= 3 ? "l2" : n <= 5 ? "l3" : "l4";
    cells.push(h("span", {
      class: (d > now ? "future " : "") + lvl + (onPick && d <= now ? " pick" : ""), title: `${short(d)}: ${n} erledigt`,
      onclick: onPick && d <= now ? () => onPick(isoOf(d)) : null,
    }));
  }
  return h("div", { class: "heat" }, cells);
}
// review panels for the journal's side column
function reviewPanels() {
  const hist = S.history || { days: {}, items: [] };
  const since = isoOf(addDays(parseISO(today()), -28));
  const perProject = {};
  for (const i of hist.items) if (i.date >= since) perProject[i.project] = (perProject[i.project] || 0) + 1;
  for (const t of S.state.todos) if (t.done && t.done_at && t.done_at.slice(0, 10) >= since) perProject[t.file] = (perProject[t.file] || 0) + 1;
  const maxP = Math.max(1, ...Object.values(perProject));
  const overdue = S.state.todos.filter(isOverdue).sort((a, b) => (a.date < b.date ? -1 : 1));
  return [
    h("div", { class: "panel bars" }, h("h3", {}, "Pro Projekt · letzte 4 Wochen"),
      Object.keys(perProject).length ? Object.entries(perProject).sort((a, b) => b[1] - a[1]).map(([p, n]) =>
        h("div", { class: "row" }, h("span", {}, p), h("div", { class: "bar" }, h("span", { style: `width:${(100 * n) / maxP}%` })), h("span", {}, n)))
        : h("div", { class: "empty" }, "noch nichts erledigt")),
    h("div", { class: "panel" }, h("h3", {}, `Überfällig (${overdue.length})`, overdue.length > 0 && h("button", { class: "ghost", onclick: openMorning }, "☀ einsortieren")),
      h("div", { class: "cards" }, overdue.length ? overdue.map((t) => card(t)) : h("div", { class: "empty" }, "nichts überfällig 🎉"))),
    h("div", { class: "panel" },
      h("h3", {}, "Wochenrückblick (gemma)", h("button", { class: "ghost", id: "btn-review", onclick: weekReview }, "✦ erstellen")),
      S.review ? [h("p", {}, S.review.zusammenfassung),
        S.review.naechste_woche.length && h("div", {}, h("b", {}, "Nächste Woche:"), S.review.naechste_woche.map((x) => h("div", {}, "• " + x)))]
        : h("div", { class: "empty" }, "Fasst Notizen und Erledigtes der letzten 7 Tage zusammen.")),
  ];
}

// ── render ──────────────────────────────────────────────────────────────────────
function renderTabs() {
  $("#tabs").replaceChildren(...TABS.map(([key, label, views]) => h("button", {
    class: views.includes(ui.view) ? "on" : "",
    onclick: () => switchView(key === "overview" ? ui.lastOverview : views[0]),
  }, label)));
}
const segmented = (options, current, pick) => h("div", { class: "seg" },
  options.map(([key, label]) => h("button", { class: key === current ? "on" : "", onclick: () => pick(key) }, label)));
async function switchView(view) {
  S.weekAdd = null;
  if (!VIEWS.some(([key]) => key === view)) view = "kanban";
  if (OVERVIEW.some(([key]) => key === view)) ui.lastOverview = view;
  ui.view = view;
  saveUi();
  history.replaceState(null, "", "#" + view);
  if (view !== "projects") S.projectOpen = null;
  renderTabs();
  renderFilters();
  renderMain();
  await loadViewData();
  if (ui.view === "gitlab") renderFilters();
  renderMain();
}
function renderFilters() {
  const f = $("#filters");
  const kids = [];
  if (OVERVIEW.some(([key]) => key === ui.view)) kids.push(segmented(OVERVIEW, ui.view, switchView));
  if (["kanban", "week", "matrix"].includes(ui.view)) kids.push(projectSelect(), searchBox());
  if (ui.view === "matrix") kids.push(h("span", { class: "spacer" }), h("span", { class: "sub" }, "Ziehen setzt * und ! · nur offene Todos"));
  if (ui.view === "kanban") kids.push(h("label", {}, h("input", { type: "checkbox", checked: ui.lanes, onchange: (e) => { ui.lanes = e.target.checked; saveUi(); renderMain(); } }), "Zeile pro Datei"));
  if (ui.view === "week") {
    const monday = addDays(parseISO(today()), -weekday(parseISO(today())) + 7 * S.weekOffset);
    kids.push(h("span", { class: "spacer" }),
      calHint(),
      h("button", { class: "ghost", title: "Überfälliges einsortieren, Termine und Plan für heute, gemma-Vorschläge", onclick: openMorning }, "☀ Tagesstart"),
      h("button", { class: "ghost", onclick: () => moveWeek(-1) }, "‹"),
      h("span", { class: "title" }, `KW ${isoWeek(monday)} · ${short(monday)} – ${short(addDays(monday, 6))}`),
      h("button", { class: "ghost", onclick: () => moveWeek(1) }, "›"),
      S.weekOffset !== 0 && h("button", { class: "ghost", onclick: () => moveWeek(-S.weekOffset) }, "Heute"),
      h("label", {}, h("input", { type: "checkbox", checked: ui.showDone, onchange: (e) => { ui.showDone = e.target.checked; saveUi(); renderMain(); } }), "Erledigte"));
  }
  if (ui.view === "today") {
    const d = parseISO(today());
    kids.push(h("span", { class: "title" }, d.toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long" })),
      h("span", { class: "spacer" }),
      h("button", { class: "ghost", title: "Überfälliges einsortieren, Termine und Plan für heute", onclick: openMorning }, "☀ Tagesstart"),
      h("button", { class: "ghost", title: "gemma schlägt Todos für heute vor (alle Dateien, mit deinen Terminen)", onclick: (e) => planDay(e.currentTarget) }, "✦ Vorschläge"));
  }
  if (ui.view === "kanban") {
    const inbox = inboxTodos();
    kids.push(h("span", { class: "spacer" }),
      inbox.length > 0 && h("button", { class: "ghost", title: `offene Todos in ${S.state.inbox} nacheinander einsortieren`, onclick: openInbox }, `📥 Eingang (${inbox.length})`));
  }
  if (ui.view === "gitlab") {
    const g = S.gl;
    const items = g.data?.items || [];
    const projects = [...new Set(items.map((i) => i.project))].sort();
    const labels = [...new Set(items.flatMap((i) => i.labels))].sort();
    const sel = (value, options, onchange, title) => h("select", { title, onchange: (e) => onchange(e.target.value) },
      options.map(([v, label]) => h("option", { value: v, selected: v === value }, label)));
    kids.push(
      sel(ui.glScope, GL_SCOPES.map(([k, l]) => [k, k === "group" ? `${l} (${g.data?.group || "…"})` : l]), async (v) => {
        ui.glScope = v; saveUi(); g.data = null; g.project = ""; g.label = ""; renderMain(); await loadViewData(); renderFilters(); renderMain();
      }, "Welche Issues"),
      sel(g.kind, [["all", "Issues + MRs"], ["issue", "nur Issues"], ["mr", "nur Merge Requests"]], (v) => { g.kind = v; renderMain(); }, "Art"),
      sel(g.project, [["", "alle Projekte"], ...projects.map((p) => [p, p.split("/").slice(-2).join("/")])], (v) => { g.project = v; renderMain(); }, "Projekt"),
      sel(g.label, [["", "alle Labels"], ...labels.map((l) => [l, l])], (v) => { g.label = v; renderMain(); }, "Label"),
      h("input", { type: "search", placeholder: "Filtern …", value: g.query, oninput: (e) => { g.query = e.target.value; renderMain(); } }),
      h("span", { class: "spacer" }),
      (g.data?.hidden || []).length > 0 && h("button", { class: "ghost", title: (g.data.hidden || []).join("\n"), onclick: glHiddenDialog },
        `${g.data.hidden.length} ausgeblendet` + (g.data.hidden_count ? ` (${g.data.hidden_count} Einträge)` : "")),
      g.data?.user && h("span", { class: "sub" }, g.data.user),
      h("button", { class: "ghost", title: "neu von GitLab laden", onclick: async (e) => { e.target.disabled = true; await loadViewData("fresh"); renderFilters(); renderMain(); } }, "↻"));
  }
  if (ui.view === "projects" && S.projectOpen) {
    const name = S.projectOpen;
    kids.push(h("button", { class: "ghost", onclick: () => { S.projectOpen = null; renderFilters(); renderMain(); } }, "← alle Projekte"),
      h("span", { class: "title" }, name), h("span", { class: "spacer" }),
      h("button", { class: "ghost", title: "gemma liest die Notizen und schlägt neue Todos vor", onclick: (e) => ideas(name, e.target) }, "✦ Ideen aus Notizen"),
      h("button", { class: "ghost", onclick: () => act(api("/api/open", { name }), "in vim geöffnet") }, "in vim öffnen"));
  }
  if (ui.view === "journal") {
    let timer;
    const show = ui.jShow;
    const toggle = (key, label) => h("label", {}, h("input", {
      type: "checkbox", checked: show[key] !== false, onchange: (e) => { show[key] = e.target.checked; saveUi(); renderMain(); },
    }), label);
    kids.push(h("select", { title: "Quelle", onchange: (e) => { S.jSource = e.target.value; renderMain(); } },
      h("option", { value: "" }, "alle Seiten"), h("option", { value: DIARY, selected: S.jSource === DIARY }, "Tagesnotiz"),
      S.state.files.map((f) => h("option", { value: f, selected: S.jSource === f }, f))),
    toggle("notes", "Notizen"), toggle("events", "Termine"), toggle("done", "Log"));
    kids.push(h("input", {
      type: "search", placeholder: "Volltextsuche (auch Diary und History) …", value: S.journalQuery, style: "width: 300px",
      oninput: (e) => {
        S.journalQuery = e.target.value;
        clearTimeout(timer);
        timer = setTimeout(async () => {
          S.hits = S.journalQuery.trim().length >= 2 ? (await api("/api/search?q=" + encodeURIComponent(S.journalQuery))).hits : null;
          renderMain();
        }, 250);
      },
    }), h("span", { class: "spacer" }), h("button", { class: "ghost", onclick: () => act(api("/api/open", { name: DIARY }), "Tagesnotiz in vim geöffnet") }, "Tagesnotiz in vim"));
  }
  f.replaceChildren(...kids.filter(Boolean));
}
async function moveWeek(step) {
  S.weekAdd = null;
  S.weekOffset += step;
  renderFilters();
  renderMain();
  await loadCalendar();
  renderMain();
}
function calHint() {
  if (!S.cal.configured) return h("span", { class: "calhint", title: "ICS-Link oder .ics-Datei in ~/.config/todo_web/config.json unter \"calendar\" eintragen" }, "Kalender nicht eingerichtet");
  if (S.cal.errors.length) return h("span", { class: "calhint err", title: S.cal.errors.join("\n") }, "Kalender: " + S.cal.errors[0].slice(0, 90));
  return null;
}
function renderMain() {
  if (!S.state) return;
  const main = $("#main");
  const scroll = {};
  main.querySelectorAll("[data-scroll]").forEach((el) => { scroll[el.dataset.scroll] = el.scrollTop; });
  const view = { today: viewToday, kanban: viewKanban, week: viewWeek, matrix: viewMatrix, projects: viewProjects, journal: viewJournal, gitlab: viewGitlab }[ui.view] || viewKanban;
  main.replaceChildren(view());
  main.querySelectorAll("[data-scroll]").forEach((el) => { if (scroll[el.dataset.scroll]) el.scrollTop = scroll[el.dataset.scroll]; });
  const quick = main.querySelector(".quickadd:not(.noteadd) input"); // only a field opened on purpose takes the focus
  if (quick) quick.focus();
}
function render() {
  renderTabs();
  renderNextEvent();
  if (!$("#filters").childElementCount || ui.view === "projects") renderFilters();
  renderMain();
  if (S.drawer) renderDrawer();
  if (S.focus) renderFocus(false);
}

// ── drawer (todo details) ───────────────────────────────────────────────────────
function openDrawer(id) { S.drawer = id; renderDrawer(); }
function closeDrawer() { S.drawer = null; $("#drawer").hidden = true; }
function renderDrawer() {
  const t = S.byId[S.drawer];
  const el = $("#drawer");
  if (!t) { closeDrawer(); return; }
  if (el.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA") return; // don't kill typing
  const steps = S.kids[t.id] || [];
  const text = h("textarea", {}, t.body);
  const save = () => { if (text.value.trim() && text.value.trim() !== t.body) update(t, { body: text.value }, "gespeichert"); };
  text.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); save(); text.blur(); } });
  text.addEventListener("blur", save);
  const tog = (label, cls, key) => h("button", { class: `toggle ${cls}${t[key] ? " on" : ""}`, onclick: () => update(t, { [key]: !t[key] }) }, label);
  const dateInput = h("input", { type: "date", value: t.date || "", onchange: (e) => update(t, { date: e.target.value || null }) });
  el.replaceChildren(
    h("h2", {}, h("span", { class: "chip" + (t.section === "Von Claude" ? " claude" : "") }, t.file + (t.section ? " · " + t.section : "")),
      h("button", { class: "close", title: "schließen (Esc)", onclick: closeDrawer }, "×")),
    text,
    h("div", { class: "label" }, "Markierung"),
    h("div", { class: "row" }, tog("* wichtig", "imp", "important"), tog("! dringend", "urg", "urgent"), tog("→ delegiert", "del", "delegated")),
    h("div", { class: "label" }, "Fortschritt"),
    h("div", { class: "row" }, STEPS.map(([status, glyph, label, active]) => h("button", {
      class: "toggle prog" + (active(t) ? " on" : ""), title: label,
      onclick: () => !active(t) && update(t, { status }),
    }, `${glyph} ${label}`))),
    h("div", { class: "label" }, "Datum"),
    h("div", { class: "row" }, dateInput,
      h("button", { class: "ghost", onclick: () => update(t, { date: today() }) }, "heute"),
      h("button", { class: "ghost", onclick: () => update(t, { date: isoOf(addDays(parseISO(today()), 1)) }) }, "morgen"),
      t.date && h("button", { class: "ghost", onclick: () => update(t, { date: null }) }, "entfernen")),
    h("div", { class: "label" }, `Schritte${steps.length ? ` (${steps.filter((s) => s.done).length}/${steps.length})` : ""}`),
    h("div", { class: "subtasks" }, steps.map((s) => h("div", { class: "st" },
      h("span", { class: "circle", onclick: () => update(s, { status: s.done ? " " : "x" }) }, CIRCLES[s.progress]),
      h("span", { style: s.done ? "text-decoration: line-through; color: var(--dim)" : "" }, s.body),
      h("button", { class: "stdel", title: "Schritt löschen" + ((S.kids[s.id] || []).length ? " (mit seinen Unterschritten)" : ""),
        onclick: () => act(api("/api/todo/delete", { ref: ref(s) }), `Schritt gelöscht: „${s.body}“`) }, "✕")))),
    stepComposer(t),
    h("div", { class: "label" }, "Aktionen"),
    h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => openFocus(t.id) }, "◎ Fokus"),
      t.done && h("button", { class: "ghost", onclick: () => act(api("/api/todo/done-away", { refs: [ref(t)], archive: true }), "ins history.wiki verschoben") }, "→ History"),
      h("button", { class: "ghost", onclick: () => act(api("/api/open", { name: t.file }), "in vim geöffnet") }, "in vim öffnen"),
      h("button", {
        class: "ghost danger", title: "Todo aus der Wiki-Datei löschen" + (steps.length ? ", mit seinen Schritten" : "") + " (Rückgängig im Hinweis unten)",
        onclick: () => removeTodo(t),
      }, steps.length ? `löschen (mit ${steps.length} Schritt${steps.length > 1 ? "en" : ""})` : "löschen")),
    h("div", { class: "row" },
      h("button", { class: "ghost", title: "dieses Todo (mit seinen Schritten) als Schritt unter ein anderes Todo schieben, auch in eine andere Datei. Oder: Karte auf die rechte Hälfte einer anderen Karte ziehen", onclick: () => nestPicker(t) }, "⤷ unter Todo …"),
      t.parent && S.byId[t.parent] && h("button", { class: "ghost", title: `wieder ein eigenes Todo, direkt unter „${S.byId[t.parent].body}“`, onclick: () => unnest(t) }, "⤴ ausrücken")),
    !t.done && h("div", { class: "label" }, "Weitergeben"),
    !t.done && h("div", { class: "row" },
      h("button", {
        class: "ghost", title: "als '-> Claude:' markieren und Claude Code sofort in einem Terminal im Workspace des Projekts starten (im Devcontainer, wenn er läuft)",
        onclick: () => runClaude({ ref: ref(t) }),
      }, /^Claude:/.test(t.body) ? "▶ Claude starten" : "→ Claude"),
      !t.parent && !inQueue(t) && h("button", {
        class: "ghost", title: "als Auftrag ans Ende der Claude-Warteschlange dieses Projekts (Abschnitt == Claude-Warteschlange ==); läuft sie, bekommt die Sitzung ihn sofort, sonst startet sie (Claude zeigt erst den Plan)",
        onclick: () => enqueue(t),
      }, "＋ Warteschlange"),
      h("button", { class: "ghost", title: "Aufgabe mit Projektkontext als Markdown kopieren", onclick: async () => copyText((await api("/api/briefing", { ref: ref(t) })).text, "Briefing") }, "Briefing"),
      !(t.links || []).length && h("button", {
        class: "ghost", title: "Formular im GitLab-Tab mit diesem Todo füllen; der Issue-Link wird danach ans Todo angehängt",
        onclick: () => { S.gl.fromTodo = ref(t); S.gl.prefill = { title: t.body, description: `Aus meinem vimwiki (${t.file}).` }; closeDrawer(); switchView("gitlab"); },
      }, "→ GitLab-Issue")),
    !t.done && inQueue(t) && h("div", { class: "label" }, "Claude-Warteschlange"),
    !t.done && inQueue(t) && h("div", { class: "row" },
      h("button", { class: "ghost", title: "früher drankommen", onclick: () => act(api("/api/claude/queue/shift", { ref: ref(t), step: -1 }), (r) => (r.moved ? "nach vorn" : "steht schon vorn")).then(closeDrawer) }, "↑ früher"),
      h("button", { class: "ghost", title: "später drankommen", onclick: () => act(api("/api/claude/queue/shift", { ref: ref(t), step: 1 }), (r) => (r.moved ? "nach hinten" : "steht schon hinten")).then(closeDrawer) }, "↓ später"),
      h("button", { class: "ghost", title: "zurück unter == Todos == (bleibt '-> Claude:')", onclick: () => act(api("/api/claude/queue/remove", { ref: ref(t) }), "aus der Warteschlange").then(closeDrawer) }, "aus der Warteschlange"),
      h("button", { class: "ghost", onclick: () => startQueue(t.file) }, "▶ Warteschlange starten")),
    h("div", { class: "sub", style: "margin-top: 14px; font-family: var(--mono); font-size: 11px" }, `${t.file}.wiki, Zeile ${t.line + 1}: ${t.text}`));
  el.hidden = false;
}

// ── modal ───────────────────────────────────────────────────────────────────────
function checklistModal({ title, items, okText, onApply, allowEmpty = false }) {
  const back = $("#modal");
  const boxes = items.map((item) => h("input", { type: "checkbox", checked: item.on !== false }));
  const close = () => { back.hidden = true; back.replaceChildren(); };
  back.replaceChildren(h("div", { class: "modal" },
    h("h2", {}, title),
    items.map((item, i) => h("label", { class: "item" }, boxes[i],
      h("div", {}, h("div", {}, item.label), item.detail && h("div", { class: "why" }, item.detail)))),
    h("div", { class: "actions" },
      h("button", { class: "ghost", onclick: close }, "Abbrechen"),
      h("button", { class: "primary", onclick: async () => { const chosen = items.filter((_, i) => boxes[i].checked); close(); if (chosen.length || allowEmpty) await onApply(chosen); } }, okText))));
  back.onclick = (e) => { if (e.target === back) close(); };
  back.hidden = false;
}
function archiveDialog(todos) {
  if (!todos.length) return;
  checklistModal({
    title: "Erledigte ins history.wiki verschieben?",
    items: todos.map((t) => ({ label: t.body, detail: t.file, t })),
    okText: "→ History",
    onApply: (chosen) => act(api("/api/todo/done-away", { refs: chosen.map((c) => ref(c.t)), archive: true }), (r) => `${r.count} ins history.wiki verschoben`),
  });
}

// ── gemma ───────────────────────────────────────────────────────────────────────
async function busy(button, fn) {
  const label = button?.textContent;
  if (button) { button.disabled = true; button.textContent = "✦ gemma denkt …"; }
  document.body.classList.add("busy");
  try { return await fn(); } catch (e) { toast(e.message, true); return null; } finally {
    document.body.classList.remove("busy");
    if (button) { button.disabled = false; button.textContent = label; }
  }
}
async function planDay(button) {
  const r = await busy(button, () => api("/api/llm/day", {}));
  if (!r) return;
  if (!r.items.length) { toast(`gemma: nichts mehr für heute (${r.planned} schon eingeplant)`); return; }
  checklistModal({
    title: `✦ Für heute einplanen? (${r.planned} schon eingeplant)`,
    items: r.items.map((i) => ({ label: i.label, detail: i.reason, ref: i.ref })),
    okText: "auf heute setzen",
    onApply: (chosen) => act(api("/api/todo/batch", { items: chosen.map((c) => ({ ref: c.ref, changes: { date: today() } })) }),
      (r) => `${r.count} Todo(s) für heute eingeplant`),
  });
}
// one field under the steps: ＋ adds the text as a step, ✦ zerlegen lets gemma split / extend, ✦ los follows the text as an instruction
function stepComposer(t) {
  const input = h("textarea", {
    class: "assist", rows: 3,
    placeholder: "Neuer Schritt (Enter / ＋), oder eine Anweisung an gemma (✦ los): „hake alles zur Literatur ab“, „verschieb auf Freitag und mach es dringend“ …",
    onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); addStep(); } },
  });
  const addStep = () => {
    if (!input.value.trim()) { input.focus(); return; }
    const text = input.value;
    input.value = "";
    act(api("/api/todo/subtasks", { ref: ref(t), steps: [text] }), "Schritt hinzugefügt");
  };
  const plus = h("button", { class: "ghost", type: "button", title: "den Text als Schritt anfügen (Enter)", onclick: addStep }, "＋");
  const split = h("button", { class: "ghost", type: "button", title: "gemma zerlegt das Todo in Schritte, oder ergänzt, was noch fehlt", onclick: () => splitTodo(t, split) }, "✦ zerlegen");
  const button = h("button", { class: "ghost", type: "button", title: "gemma setzt den Text als Anweisung um: Schritte anlegen, abhaken, Datum, * und ! …", onclick: () => go() }, "✦ los");
  async function go() {
    if (!input.value.trim()) { input.focus(); return; }
    const r = await busy(button, () => api("/api/llm/assist", { ref: ref(t), instruction: input.value }));
    if (!r) return;
    const items = [
      ...r.add.map((x) => ({ label: `＋ Schritt: ${x}`, op: ["add", x] })),
      ...r.tick.map((x) => ({ label: `✓ abhaken: ${x.label}`, op: ["tick", x.ref] })),
      ...r.untick.map((x) => ({ label: `○ wieder öffnen: ${x.label}`, op: ["untick", x.ref] })),
      ...r.remove.map((x) => ({ label: `✕ entfernen: ${x.label}`, op: ["remove", x.ref] })),
    ];
    const c = r.changes;
    if ("body" in c) items.push({ label: `✎ Text: ${c.body}`, op: ["change", "body", c.body] });
    if ("date" in c) items.push({ label: c.date ? `📅 Datum: ${dayLabel(c.date)}` : "📅 Datum entfernen", op: ["change", "date", c.date] });
    if ("important" in c) items.push({ label: c.important ? "* wichtig an" : "* wichtig aus", op: ["change", "important", c.important] });
    if ("urgent" in c) items.push({ label: c.urgent ? "! dringend an" : "! dringend aus", op: ["change", "urgent", c.urgent] });
    if ("status" in c) items.push({ label: c.status === "x" ? "● ganzes Todo erledigt" : "○ Todo wieder offen", op: ["change", "status", c.status] });
    if (!items.length) { toast(`gemma: nichts zu ändern${r.explanation ? " · " + r.explanation : ""}`); return; }
    checklistModal({
      title: `✦ ${r.explanation || "Vorschlag von gemma"}`, items, okText: "übernehmen",
      onApply: (chosen) => {
        const ops = { add: [], tick: [], untick: [], remove: [], changes: {} };
        for (const { op } of chosen) {
          if (op[0] === "change") ops.changes[op[1]] = op[2];
          else ops[op[0]].push(op[1]);
        }
        input.value = "";
        return act(api("/api/todo/apply", { ref: ref(t), ops }), (x) => `${x.count} Änderung(en) übernommen`);
      },
    });
  }
  return h("div", { class: "composer" }, input, h("div", { class: "btnrow" }, plus, split, button));
}
const QUEUE = "Claude-Warteschlange";
const inQueue = (t) => t.section === QUEUE && !t.parent;
async function enqueue(t) {
  closeDrawer();
  await act(api("/api/claude/queue/add", { ref: ref(t) }), (r) => `Warteschlange ${t.file}: ${r.status}`);
  await loadViewData(true); // the queue may have just started: '● läuft'
  renderMain();
}
async function startQueue(page) {
  await runClaude({ page }, "/api/claude/queue/start");
  await loadViewData(true);
  renderMain();
}
async function runClaude(payload, url = "/api/claude/run") {
  const r = await act(api(url, payload), (x) => (x.started ? `Claude startet ${x.started.where}` : null));
  if (r && !r.started) {
    try { await navigator.clipboard.writeText(r.prompt); } catch { /* shown below */ }
    toast(`Claude konnte nicht starten: ${r.error}. Die Anweisung ist in der Zwischenablage.`, true);
  }
}
async function splitTodo(t, button) {
  const r = await busy(button, () => api("/api/llm/split", { ref: ref(t) }));
  if (!r) return;
  if (!r.steps.length) { toast(r.mode === "erweitern" ? "gemma: keine weiteren Schritte" : "gemma: keine Schritte gefunden"); return; }
  checklistModal({
    title: r.mode === "erweitern" ? `✦ Weitere Schritte für „${t.body}“:` : `✦ „${t.body}“ zerlegen in:`, items: r.steps.map((s) => ({ label: s })), okText: "Schritte einfügen",
    onApply: (chosen) => act(api("/api/todo/subtasks", { ref: ref(t), steps: chosen.map((c) => c.label) }), (x) => `${x.count} Schritte eingefügt`),
  });
}
async function ideas(name, button) {
  const r = await busy(button, () => api("/api/llm/ideas", { file: name }));
  if (!r) return;
  if (!r.todos.length) { toast("gemma: keine neuen Todos gefunden"); return; }
  checklistModal({
    title: `✦ Neue Todos aus den Notizen in ${name}?`, items: r.todos.map((s) => ({ label: s })), okText: "hinzufügen",
    onApply: async (chosen) => {
      for (const c of chosen) await api("/api/todo/add", { file: name, text: c.label }).catch(() => null);
      toast(`${chosen.length} Todo(s) hinzugefügt`);
      await refresh();
    },
  });
}
async function weekReview() {
  const r = await busy($("#btn-review"), () => api("/api/llm/review", {}));
  if (r) { S.review = r; renderMain(); }
}

// ── colours: one theme for board, TUI, popup, tmux, vim and WezTerm (theme.py) ─────
function reloadThemeCss() {
  const link = $("#theme-css");
  if (link) link.href = "/theme.css?v=" + Date.now();
}
async function openThemes() {
  let data;
  try { data = await api("/api/theme"); } catch (e) { toast(e.message, true); return; }
  const input = h("input", { class: "palette-input", placeholder: "filtern: Nummer, Farbname oder phosphor, z. B. 262 oder citrine" });
  const list = h("div", { class: "palette-list" });
  const choose = async (name) => {
    try {
      const r = await api("/api/theme", { name });
      S.theme = r.current;
      reloadThemeCss();
      closeModal();
      const chosen = data.themes.find((t) => t.name === name);
      toast(`Farben: ${chosen ? chosen.label : name} (Board, TUI, Popup, tmux, vim, WezTerm)`);
    } catch (e) { toast(e.message, true); }
  };
  const draw = () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    const wada = (t) => t.name.startsWith("wada-");
    const rows = data.themes.filter((t) => words.every((w) => (t.label + " " + t.names.join(" ") + (wada(t) ? "" : " phosphor einfarbig")).toLowerCase().includes(w)));
    list.replaceChildren(...rows.map((t) => h("div", {
      class: "theme-row" + (t.name === data.current ? " on" : ""), title: t.colors.join(" · "),
      onclick: () => choose(t.name),
    },
    h("span", { class: "sw" }, t.colors.map((c) => h("i", { style: `background:${c}` }))),
    wada(t) ? h("b", {}, t.label) : h("b", { class: "wide" }, t.label),
    h("span", {}, wada(t) ? t.names.join(", ") : "einfarbig"), t.name === data.current ? h("span", { class: "n" }, "✓") : null)));
    const on = list.querySelector(".on");
    if (on) on.scrollIntoView({ block: "center" });
  };
  input.addEventListener("input", draw);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { const first = list.querySelector(".theme-row"); if (first) first.click(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeModal(); }
  });
  showModal([h("h2", {}, "Farben (Phosphor oder Wada Sanzo, 3–4 Farben)"), input, list], "palette");
  draw();
  input.focus();
}
$("#theme-btn").addEventListener("click", openThemes);

// ── dialogs: Tagesstart, Eingang, Strg+K ─────────────────────────────────────────
function closeModal() {
  S.morning = null; S.inboxOpen = false; S.palette = null;
  const back = $("#modal");
  back.hidden = true;
  back.replaceChildren();
}
function showModal(content, cls = "") {
  const back = $("#modal");
  back.replaceChildren(h("div", { class: "modal " + cls }, content));
  back.onclick = (e) => { if (e.target === back) closeModal(); };
  back.hidden = false;
}
const nextMonday = () => isoOf(addDays(parseISO(today()), 7 - weekday(parseISO(today()))));
const tomorrowIso = () => isoOf(addDays(parseISO(today()), 1));
const marks = (t) => [t.important && mk("*", "imp"), t.urgent && mk("!", "urg"), t.delegated && mk("→", "del")];

function openMorning() {
  try { localStorage.setItem("todo_web_tagesstart", today()); } catch { /* private mode */ }
  S.morning = { gemma: null };
  renderMorning();
}
function renderMorning() {
  if (!S.morning) return;
  const overdue = S.state.todos.filter(isOverdue).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const todays = sortTodos(S.state.todos.filter((t) => !t.done && t.date === today()));
  const meetings = S.cal.events.filter((e) => e.date === today() && !e.free);
  const after = () => renderMorning();
  const batch = (changes, msg) => act(api("/api/todo/batch", { items: overdue.map((t) => ({ ref: ref(t), changes })) }), msg).then(after);
  const one = (t, changes, msg) => act(api("/api/todo/update", { ref: ref(t), changes }), msg).then(after);
  const mon = nextMonday();
  const row = (t) => h("div", { class: "mrow" },
    h("div", { class: "grow" }, h("div", {}, marks(t), h("span", { html: inline(t.body) })),
      h("div", { class: "sub" }, `${t.file} · seit ${dayLabel(t.date)}`)),
    h("div", { class: "btnrow" },
      h("button", { class: "ghost", onclick: () => one(t, { date: today() }, "auf heute") }, "heute"),
      h("button", { class: "ghost", onclick: () => one(t, { date: tomorrowIso() }, "auf morgen") }, "morgen"),
      h("button", { class: "ghost", onclick: () => one(t, { date: mon }, "auf nächste Woche") }, short(parseISO(mon))),
      h("button", { class: "ghost", title: "Datum entfernen (zurück in den Pool)", onclick: () => one(t, { date: null }, "ohne Datum") }, "ohne"),
      h("button", { class: "ghost", title: "erledigt", onclick: () => one(t, { status: "x" }, "erledigt") }, "●")));
  const g = S.morning.gemma;
  const picks = g ? g.items.map((i) => ({ ...i, box: h("input", { type: "checkbox", checked: true }) })) : [];
  showModal([
    h("h2", {}, `☀ Tagesstart · ${short(parseISO(today()))}`),
    meetings.length > 0 && h("div", { class: "jday-events", style: "margin-bottom: 12px" }, meetings.map(eventEl)),
    h("div", { class: "msec" }, h("h3", {}, overdue.length ? `Überfällig (${overdue.length})` : "Nichts überfällig 🎉",
      overdue.length > 1 && h("span", { class: "btnrow" },
        h("button", { class: "ghost", onclick: () => batch({ date: today() }, "alle auf heute") }, "alle heute"),
        h("button", { class: "ghost", onclick: () => batch({ date: mon }, "alle auf nächste Woche") }, "alle " + short(parseISO(mon))),
        h("button", { class: "ghost", onclick: () => batch({ date: null }, "bei allen Datum entfernt") }, "alle ohne Datum"))),
      overdue.map(row)),
    h("div", { class: "msec" }, h("h3", {}, `Heute geplant (${todays.length})`),
      todays.length ? todays.map((t) => h("div", { class: "mrow" }, h("div", { class: "grow" }, marks(t), h("span", { html: inline(t.body) }), " ", h("span", { class: "sub" }, t.file))))
        : h("div", { class: "empty" }, "noch nichts")),
    h("div", { class: "msec" }, h("h3", {}, "✦ Vorschläge von gemma",
      !g && h("button", { class: "ghost", onclick: async (e) => { const r = await busy(e.target, () => api("/api/llm/day", {})); if (r && S.morning) { S.morning.gemma = r; renderMorning(); } } }, "holen")),
      g && (picks.length ? [picks.map((i) => h("label", { class: "item" }, i.box, h("div", {}, h("div", {}, i.label), h("div", { class: "why" }, i.reason)))),
        h("button", { class: "ghost", style: "margin-top: 8px", onclick: () => act(api("/api/todo/batch", { items: picks.filter((i) => i.box.checked).map((i) => ({ ref: i.ref, changes: { date: today() } })) }),
          (r) => `${r.count} für heute eingeplant`).then(() => { if (S.morning) { S.morning.gemma = null; renderMorning(); } }) }, "angehakte auf heute")]
        : h("div", { class: "empty" }, "gemma: nichts mehr für heute"))),
    h("div", { class: "actions" }, h("button", { class: "primary", onclick: closeModal }, "Los geht's")),
  ], "wide");
}

const inboxTodos = () => (S.state ? S.state.todos.filter((t) => t.file === S.state.inbox && !t.done && !t.parent && !S.inboxSkip.has(t.text)) : []);
function openInbox() { S.inboxOpen = true; renderInbox(); }
function renderInbox() {
  if (!S.inboxOpen) return;
  const items = inboxTodos();
  if (!items.length) { closeModal(); toast(`${S.state.inbox}: alles einsortiert`); return; }
  const t = items[0];
  const pick = { date: t.date, important: t.important, urgent: t.urgent };
  const body = h("input", { type: "text", value: t.body });
  const projectPages = (S.projList || []).filter((p) => p.exists).map((p) => p.page);
  const others = S.state.files.filter((f) => f !== S.state.inbox && !projectPages.includes(f));
  const target = h("select", {}, h("option", { value: "" }, "Ziel wählen …"),
    projectPages.length > 0 && h("optgroup", { label: "Projekte" }, projectPages.map((f) => h("option", { value: f }, f))),
    h("optgroup", { label: "Weitere Seiten" }, others.map((f) => h("option", { value: f }, f))));
  const toggle = (label, cls, key) => {
    const b = h("button", { type: "button", class: `toggle ${cls}${pick[key] ? " on" : ""}`, onclick: () => { pick[key] = !pick[key]; b.classList.toggle("on", pick[key]); } }, label);
    return b;
  };
  const dateBtns = [["", "ohne"], [today(), "heute"], [tomorrowIso(), "morgen"], [nextMonday(), short(parseISO(nextMonday()))]];
  const dateRow = h("div", { class: "btnrow" }, dateBtns.map(([iso, label]) => {
    const b = h("button", { type: "button", class: "toggle prog" + ((pick.date || "") === iso ? " on" : ""), onclick: () => {
      pick.date = iso || null; dateRow.querySelectorAll("button").forEach((x) => x.classList.remove("on")); b.classList.add("on");
    } }, label);
    return b;
  }));
  const changes = () => ({ ...(body.value.trim() !== t.body ? { body: body.value } : {}), date: pick.date || null, important: pick.important, urgent: pick.urgent });
  const next = () => renderInbox();
  showModal([
    h("h2", {}, `📥 Eingang aufräumen · ${S.state.inbox}`, h("span", { class: "sub", style: "margin-left: 10px" }, `noch ${items.length}`)),
    h("div", { class: "form" },
      h("label", { class: "f" }, "Todo"), body,
      h("label", { class: "f" }, "Wohin"), target,
      h("label", { class: "f" }, "Datum"), dateRow,
      h("label", { class: "f" }, "Markierung"), h("div", { class: "btnrow" }, toggle("* wichtig", "imp", "important"), toggle("! dringend", "urg", "urgent"))),
    h("div", { class: "actions" },
      h("button", { class: "ghost danger", title: "Todo löschen", onclick: () => act(api("/api/todo/delete", { ref: ref(t) }), "gelöscht").then(next) }, "löschen"),
      h("button", { class: "ghost", onclick: () => act(api("/api/todo/update", { ref: ref(t), changes: { status: "x" } }), "erledigt").then(next) }, "● erledigt"),
      h("button", { class: "ghost", title: "bleibt im Eingang, kommt in dieser Runde nicht mehr", onclick: () => { S.inboxSkip.add(t.text); next(); } }, "bleibt hier"),
      h("button", { class: "primary", onclick: () => {
        if (!target.value) { toast("erst ein Ziel wählen", true); target.focus(); return; }
        act(api("/api/todo/move", { ref: ref(t), file: target.value, changes: changes() }), `nach ${target.value}`).then(next);
      } }, "einsortieren →")),
  ], "wide");
}

function openPalette(itemsFor = paletteItems, placeholder = "Ansicht, Projekt, Todo suchen … oder Text für ein neues Todo") {
  S.palette = { sel: 0 };
  const input = h("input", { type: "text", class: "palette-input", placeholder });
  const list = h("div", { class: "palette-list" });
  const items = () => itemsFor(input.value.trim());
  const draw = () => {
    const found = items();
    S.palette.sel = Math.min(S.palette.sel, Math.max(0, found.length - 1));
    list.replaceChildren(...found.map((it, i) => h("div", {
      class: "pitem" + (i === S.palette.sel ? " on" : ""), onclick: () => { closeModal(); it.run(); },
    }, h("span", { class: "pkind" }, it.kind), it.label)));
  };
  input.addEventListener("input", () => { S.palette.sel = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    const found = items();
    if (e.key === "ArrowDown") { e.preventDefault(); S.palette.sel = Math.min(found.length - 1, S.palette.sel + 1); draw(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); S.palette.sel = Math.max(0, S.palette.sel - 1); draw(); }
    else if (e.key === "Enter") { e.preventDefault(); const it = found[S.palette.sel]; if (it) { closeModal(); it.run(); } }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeModal(); }
  });
  showModal([input, list], "palette");
  draw();
  input.focus();
}
function paletteItems(q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const match = (text) => words.every((w) => text.toLowerCase().includes(w));
  const views = [["Heute", () => switchView("today")], ["Übersicht · Projekte", () => switchView("projects")], ["Übersicht · Kanban", () => switchView("kanban")],
    ["Woche", () => switchView("week")], ["Journal", () => switchView("journal")],
    ["GitLab", () => switchView("gitlab")], ["☀ Tagesstart", openMorning], ["📥 Eingang aufräumen", openInbox],
    ["◐ Farben wählen", openThemes]];
  const out = views.filter(([label]) => match(label)).map(([label, run]) => ({ kind: "gehe zu", label, run }));
  for (const p of S.projList || []) {
    if (p.exists && match(`projekt ${p.name} ${p.page}`)) {
      out.push({ kind: "Projekt", label: p.name === p.page ? p.page : `${p.name} · ${p.page}`, run: async () => { await switchView("projects"); openProject(p.page); } });
    }
  }
  if (words.length) {
    const todos = sortTodos(S.state.todos.filter((t) => !t.done && match(t.body + " " + t.file))).slice(0, 8);
    out.push(...todos.map((t) => ({ kind: t.file, label: t.body, run: () => openDrawer(t.id) })));
    const file = defaultFile();
    out.push({ kind: "neu", label: `Todo in ${file}: ${q}`, run: () => act(api("/api/todo/add", { file, text: q }), (r) => `zu ${file}: ${r.text}`) });
    out.push({ kind: "neu", label: `Notiz in Tagesnotiz: ${q}`, run: () => act(api("/api/note", { target: DIARY, text: q }), "Notiz gespeichert") });
  }
  return out.slice(0, 14);
}

// ── focus mode ──────────────────────────────────────────────────────────────────
const FOCUS_MIN = 25, BREAK_MIN = 5;
function openFocus(id) {
  S.focus = { id, left: FOCUS_MIN * 60, running: false, pause: false };
  closeDrawer();
  renderFocus(true);
}
function closeFocus() { clearInterval(S.focus?.timer); S.focus = null; $("#focus").hidden = true; document.title = "Todo Board"; }
function beep() {
  try {
    const ctx = new AudioContext();
    [0, 0.25, 0.5].forEach((at) => {
      const o = ctx.createOscillator(); const g = ctx.createGain();
      o.frequency.value = 660; g.gain.value = 0.08; o.connect(g); g.connect(ctx.destination);
      o.start(ctx.currentTime + at); o.stop(ctx.currentTime + at + 0.15);
    });
  } catch { /* no audio */ }
}
function tick() {
  const f = S.focus;
  if (!f || !f.running) return;
  f.left -= 1;
  if (f.left <= 0) {
    beep();
    f.pause = !f.pause;
    f.left = (f.pause ? BREAK_MIN : FOCUS_MIN) * 60;
    toast(f.pause ? "Pause! 5 Minuten" : "Weiter geht's");
  }
  const timer = $("#focus .timer");
  if (timer) { timer.textContent = fmt(f.left); timer.className = "timer" + (f.pause ? " pause" : ""); }
  document.title = `${fmt(f.left)} · Todo Board`;
}
const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
function renderFocus(fresh) {
  const f = S.focus;
  const t = f && S.byId[f.id];
  if (!t) { if (f) closeFocus(); return; }
  const el = $("#focus");
  if (!fresh && el.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  const steps = S.kids[t.id] || [];
  const note = h("input", { placeholder: `Notiz zu ${t.file} …` });
  el.replaceChildren(
    h("button", { class: "ghost fclose", onclick: closeFocus }, "× schließen (Esc)"),
    h("div", { class: "fproj" }, t.file),
    h("div", { class: "ftitle" }, t.important && mk("*", "imp"), t.urgent && mk("!", "urg"), t.body),
    h("div", { class: "timer" + (f.pause ? " pause" : "") }, fmt(f.left)),
    h("div", { class: "frow" },
      h("button", {
        class: "primary", onclick: (e) => {
          f.running = !f.running;
          e.target.textContent = f.running ? "Pause" : "Start";
          clearInterval(f.timer);
          if (f.running) f.timer = setInterval(tick, 1000);
        },
      }, f.running ? "Pause" : "Start"),
      h("button", { class: "ghost", onclick: () => { f.left = (f.pause ? BREAK_MIN : FOCUS_MIN) * 60; tick(); renderFocus(true); } }, "zurücksetzen"),
      !t.done && h("button", { class: "ghost", onclick: () => update(t, { status: "x" }, "erledigt 🎉") }, "● erledigt")),
    steps.length > 0 && h("div", { class: "subtasks" }, steps.map((s) => h("div", { class: "st" },
      h("span", { class: "circle", onclick: () => update(s, { status: s.done ? " " : "x" }) }, CIRCLES[s.progress]),
      h("span", { style: s.done ? "text-decoration: line-through; color: var(--dim)" : "" }, s.body)))),
    h("form", {
      class: "fnote", onsubmit: (e) => {
        e.preventDefault();
        if (note.value.trim()) act(api("/api/note", { target: t.file, text: note.value }), "Notiz gespeichert");
        note.value = "";
      },
    }, note, h("button", { class: "ghost" }, "Notiz")));
  el.hidden = false;
}

// ── live updates & start ────────────────────────────────────────────────────────
function typingInMain() {
  const a = document.activeElement;
  return a && ["INPUT", "TEXTAREA"].includes(a.tagName) && a.value && ($("#main").contains(a) || $("#drawer").contains(a));
}
async function poll() {
  if (document.hidden || !S.state) return;
  try {
    const { version, stale, theme } = await api("/api/version");
    if (theme && S.theme && theme !== S.theme) reloadThemeCss(); // chosen in the TUI
    if (theme) S.theme = theme;
    if (stale && !S.staleShown) { S.staleShown = true; toast("Der Server läuft noch mit altem Code: neu starten (open.sh macht das), sonst schlagen neue Funktionen fehl", true); }
    if (version !== S.version || S.pending) {
      if (S.dragging || typingInMain() || !$("#modal").hidden) { S.pending = true; return; }
      S.pending = false;
      await refresh();
    }
  } catch { /* server restarting */ }
}
function closeApp() {
  window.close(); // allowed for the --app window in most cases …
  setTimeout(() => api("/api/close", {}).catch(() => null), 300); // … otherwise the server closes it
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("#modal").hidden) { closeModal(); return; }
  if (S.focus) { closeFocus(); return; }
  if (S.drawer) { closeDrawer(); return; }
  if (S.weekAdd) { S.weekAdd = null; renderMain(); return; }
  const a = document.activeElement;
  if (a && ["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName)) { a.blur(); return; } // first Esc only leaves the field
  closeApp();
});
const fromHash = location.hash.slice(1) === "review" ? "journal" : location.hash.slice(1);
if (ui.view === "review") ui.view = "journal"; // Rückblick is part of the journal now
if (VIEWS.some(([key]) => key === fromHash)) ui.view = fromHash;
if (!VIEWS.some(([key]) => key === ui.view)) ui.view = "kanban";
if (!OVERVIEW.some(([key]) => key === ui.lastOverview)) ui.lastOverview = "kanban";
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
});
$("#next-event").addEventListener("click", () => { S.weekOffset = 0; switchView("week"); });
setInterval(async () => { if (document.hidden || !S.state) return; await loadCalendar(); renderNextEvent(); if (ui.view === "week") renderMain(); }, 5 * 60 * 1000);
setInterval(() => { if (S.state) renderNextEvent(); }, 60 * 1000);
refresh().then(() => {
  renderFilters();
  setInterval(poll, 2000);
  // Tagesstart opens by itself once a day when something is overdue
  let seen = null;
  try { seen = localStorage.getItem("todo_web_tagesstart"); } catch { /* private mode */ }
  if (seen !== today() && S.state.todos.some(isOverdue)) openMorning();
}).catch((e) => toast("Server nicht erreichbar: " + e.message, true));
