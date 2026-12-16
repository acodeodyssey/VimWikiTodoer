import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import model  # noqa: E402
import projects  # noqa: E402
import server  # noqa: E402

tm = model.tm
MON = date(2026, 11, 23)
POST = {"X-Todo-Web": "1"}

INDEX = """= Hauptseite =
    [[diary/diary|Tagesnotizen]]
=== Meetings ===
    [[Jour]]
    [[Hiwis]]
=== Projekte ===
== Coding ==
    [[ROS2]]
=== Demo ===
    [[DEMO]]
=== Diss ===
    [[Dissertationsprojekt]]
"""


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.root = Path(self.tmp.name)
        (root / "index.wiki").write_text(INDEX)
        for page in ("Jour", "Hiwis", "ROS2"):
            (root / f"{page}.wiki").write_text("- [ ] x\n")
        self.docs = root / "docs"
        (self.docs / "sub").mkdir(parents=True)
        (self.docs / "SAP.docx").write_text("x")
        (self.docs / "sub" / "plan.pdf").write_text("x")
        (self.docs / "~$SAP.docx").write_text("lock")
        (self.docs / "notes.bin").write_text("x")
        self.ws = root / "ws"
        self.ws.mkdir()
        (self.ws / "CLAUDE.md").write_text("rules")
        (root / "DEMO.wiki").write_text(
            "= DEMO =\n\n[[file:/x/PLANNING.md|PLANNING]] · Board\n\n== Todos ==\n- [ ] ! paper @26.11.\n    - [x] gliedern\n"
            "- [ ] mail an MB\n\n== Ideen ==\nIdee eins\n\n== Notizen ==\n\n=== 20.11.2026 ===\n- 10:00 telefonat\n")
        self._saved = (tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE, model.CONFIG_PATH)
        tm.th.VIMWIKI_DIR = str(root)
        tm.th.INDEX_FILE = str(root / "index.wiki")
        model.CONFIG_PATH = root / "config.json"
        self.client = server.app.test_client()
        # never touch the real tmux / Guake from tests
        self._no_tmux = mock.patch.object(projects, "_tmux", return_value=None)
        self._no_tmux.start()

    def tearDown(self):
        self._no_tmux.stop()
        tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE, model.CONFIG_PATH = self._saved
        self.tmp.cleanup()

    def post(self, path, data, headers=POST):
        return self.client.post(path, json=data, headers=headers, base_url="http://127.0.0.1:5124")

    def test_only_inside_the_projekte_section_when_there_is_one(self):
        (self.root / "index.wiki").write_text("== Meetings ==\n=== Jour ===\n[[Jour]]\n== Projekte ==\n=== Demo ===\n[[DEMO]]\n"
                                              "=== Zwei ===\n[[Jour]] [[Hiwis]]\n== Ausland ==\n=== Japan ===\n[[ROS2]]\n")
        self.assertEqual([p["page"] for p in projects.projects()], ["DEMO"])

    def test_projects_are_level3_headings_with_one_page(self):
        self.assertEqual(projects.projects(), [
            {"name": "Demo", "page": "DEMO", "exists": True},
            {"name": "Diss", "page": "Dissertationsprojekt", "exists": False},
        ])  # Meetings (two pages), Projekte (none) and '== Coding ==' (level 2) are not projects

    def test_steckbrief_round_trip_keeps_the_page(self):
        before = (self.root / "DEMO.wiki").read_text()
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Dokumente": [str(self.docs), "  "],
                                          "GitLab": "group/project", "Stichworte": "DEMO, Robotik"})
        text = (self.root / "DEMO.wiki").read_text()
        self.assertTrue(text.startswith(f"= DEMO =\nWorkspace:: {self.ws}\nDokumente:: {self.docs}\n"
                                        "GitLab:: group/project\nStichworte:: DEMO, Robotik\n\n[[file:/x/PLANNING.md|PLANNING]]"))
        self.assertEqual(text.split("== Todos ==")[1], before.split("== Todos ==")[1])
        info = projects.steckbrief("DEMO")
        self.assertEqual(info["GitLab"], ["group/project"])
        # own extra keys survive, removed fields go away
        (self.root / "DEMO.wiki").write_text(text.replace("GitLab::", "Betreuung:: Name\nGitLab::"))
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)]})
        info = projects.steckbrief("DEMO")
        self.assertEqual((info.get("Betreuung"), info.get("GitLab")), (["Name"], None))
        self.assertEqual(tm.load_todos([str(self.root / "DEMO.wiki")])[0][3], "! paper @26.11.")
        with self.assertRaises(model.Conflict):
            projects.set_steckbrief("ROS2", {"Workspace": ["x"]})  # not a project page

    def test_create_page_and_paths_stay_inside(self):
        projects.create_page("Dissertationsprojekt")
        self.assertTrue((self.root / "Dissertationsprojekt.wiki").read_text().startswith("= Diss =\n\nWorkspace:: \n"))
        self.assertTrue(projects.projects()[1]["exists"])
        with self.assertRaises(ValueError):
            projects.create_page("Dissertationsprojekt")
        with self.assertRaises(ValueError):
            projects.page_path("../../etc/passwd")

    def test_documents_and_open_only_inside_steckbrief_folders(self):
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Dokumente": [str(self.docs)]})
        det = projects.details("DEMO")
        self.assertEqual(sorted(d["rel"] for d in det["documents"]), ["SAP.docx", "sub/plan.pdf"])
        self.assertEqual(det["guides"], [str(self.ws / "CLAUDE.md")])
        with mock.patch("subprocess.Popen") as popen:
            projects.open_target("DEMO", "file", "sub/plan.pdf")
            self.assertEqual(popen.call_args[0][0], ["xdg-open", str(self.docs / "sub" / "plan.pdf")])
            projects.open_target("DEMO", "code")
            self.assertEqual(popen.call_args[0][0], ["code", str(self.ws)])
            for bad in ("../DEMO.wiki", "/etc/passwd", "sub/../../index.wiki"):
                with self.assertRaises(ValueError):
                    projects.open_target("DEMO", "file", bad)
            self.assertEqual(popen.call_count, 2)

    def test_briefing_claude_and_gemma(self):
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Agent": "claude (Devcontainer)"})
        paper = next(t for t in model.state(MON)["todos"] if t["body"] == "paper")
        text = projects.briefing("DEMO", paper, MON)
        for part in ("# Briefing: DEMO – Aufgabe", "## Aufgabe\npaper\nGeplant für 26.11.2026.", "- [x] gliedern",
                     "- Agent: claude (Devcontainer)", "Im Workspace zuerst lesen: " + str(self.ws / "CLAUDE.md"),
                     "## Offene Todos (2)", "- [ ] paper (dringend, geplant 26.11.2026)", "## Ideen\nIdee eins",
                     "### 2026-11-20\n- 10:00 telefonat"):
            self.assertIn(part, text)
        self.assertIn("/vimwiki/DEMO.wiki", projects.claude_prompt("DEMO"))  # devcontainer path
        prompt = projects.task_prompt("DEMO", paper, "/w/DEMO.wiki", MON)  # with steps: shown + rule to tick them
        self.assertIn("mit seinen Unter-Todos:\n```\n- [ ] ! paper @26.11.\n    - [x] gliedern\n```", prompt)
        self.assertIn("Unter-Todos (die eingerückten", prompt)
        mail = next(t for t in model.state(MON)["todos"] if t["body"] == "mail an MB")
        self.assertNotIn("Unter-Todos", projects.task_prompt("DEMO", mail, "/w/DEMO.wiki", MON).split("Kontext:")[0])
        mail = next(t for t in model.state(MON)["todos"] if t["body"] == "mail an MB")
        self.post("/api/todo/to-claude", {"ref": mail})
        claude = next(t for t in model.state(MON)["todos"] if "MB" in t["body"])
        self.assertEqual((claude["text"], claude["delegated"]), ("-> Claude: mail an MB", True))
        self.post("/api/todo/to-claude", {"ref": claude})  # twice: no 'Claude: Claude:'
        self.assertIn("- [ ] -> Claude: mail an MB\n", (self.root / "DEMO.wiki").read_text())
        with mock.patch.object(model.llm, "chat_json", return_value={"ergebnis": "Hallo MB,\n\nkurze Frage …"}) as chat:
            r = self.post("/api/llm/task", {"ref": claude}).get_json()
        self.assertEqual(r["ergebnis"], "Hallo MB,\n\nkurze Frage …")
        self.assertIn("Aufgabe: Claude: mail an MB", chat.call_args[0][1])
        self.post("/api/note", {"target": "DEMO", "text": "gemma zu „mail“:\nHallo MB,\n\nkurze Frage …"})
        self.assertRegex((self.root / "DEMO.wiki").read_text(),
                         r"- \d\d:\d\d gemma zu „mail“:\n    Hallo MB,\n    kurze Frage …\n")

    def test_claude_starts_in_container_or_on_host(self):
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Agent": "claude (Devcontainer)"})
        mail = next(t for t in model.state(MON)["todos"] if t["body"] == "mail an MB")
        with mock.patch.object(projects, "find_container", return_value=("cid1", "/demo_ws", "/vimwiki")), \
                mock.patch.object(projects, "container_claude", return_value="/root/claude"), \
                mock.patch("subprocess.Popen") as popen:
            r = self.post("/api/claude/run", {"ref": mail}).get_json()
        self.assertEqual(r["started"]["where"], "im Devcontainer, in einem neuen Terminal")  # no tmux client here
        self.assertIn("undo", r)
        cmd = popen.call_args[0][0]
        self.assertEqual(cmd[:11], ["mate-terminal", "--title", "Claude · DEMO", f"--working-directory={self.ws}", "-x",
                                    "docker", "exec", "-it", "-w", "/demo_ws", "cid1"])
        self.assertEqual(cmd[11:14], ["/root/claude", "--effort", "medium"])
        self.assertIn("Auftrag aus meinem Todo-Board (Projekt DEMO):\nmail an MB", cmd[14])
        self.assertIn("/vimwiki/DEMO.wiki als Zeile `- [ ] -> Claude: mail an MB`", cmd[14])
        self.assertIn("- [ ] -> Claude: mail an MB\n", (self.root / "DEMO.wiki").read_text())
        # no container running: host, with the host wiki path
        with mock.patch.object(projects, "find_container", return_value=None), \
                mock.patch.object(projects, "host_claude", return_value="/usr/bin/claude"), \
                mock.patch("subprocess.Popen") as popen:
            claude = next(t for t in model.state(MON)["todos"] if "MB" in t["body"])
            r = self.post("/api/claude/run", {"ref": claude}).get_json()
        self.assertEqual(r["started"]["where"], "auf dem Host (Devcontainer läuft nicht), in einem neuen Terminal")
        self.assertEqual(popen.call_args[0][0][3], f"--working-directory={self.ws}")
        self.assertEqual(popen.call_args[0][0][5:8], ["/usr/bin/claude", "--effort", "medium"])
        # nothing to start with: the prompt comes back for copying
        with mock.patch.object(projects, "find_container", return_value=None), mock.patch.object(projects, "host_claude", return_value=None):
            r = self.post("/api/claude/run", {"page": "DEMO"}).get_json()
        self.assertIsNone(r["started"])
        self.assertIn("Claude Code nicht gefunden", r["error"])
        self.assertIn("-> Claude:", r["prompt"])

    def test_claude_chat_opens_with_the_briefing_and_changes_nothing(self):
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Agent": "claude (Host)"})
        before = (self.root / "DEMO.wiki").read_text()
        with mock.patch.object(projects, "host_claude", return_value="/usr/bin/claude"), \
                mock.patch("subprocess.Popen") as popen:
            r = self.post("/api/claude/chat", {"page": "DEMO"}).get_json()
        self.assertEqual(r["started"]["where"], "auf dem Host, in einem neuen Terminal")
        self.assertNotIn("undo", r)
        cmd = popen.call_args[0][0]
        self.assertEqual(cmd[3], f"--working-directory={self.ws}")
        self.assertEqual(cmd[5:8], ["/usr/bin/claude", "--effort", "medium"])
        self.assertIn("warte dann auf meine Anweisungen", cmd[8])
        self.assertIn("# Briefing: DEMO", cmd[8])
        self.assertEqual((self.root / "DEMO.wiki").read_text(), before)
        with mock.patch.object(projects, "host_claude", return_value=None):
            r = self.post("/api/claude/chat", {"page": "DEMO"}).get_json()
        self.assertIsNone(r["started"])
        self.assertIn("# Briefing: DEMO", r["prompt"])

    def test_claude_goes_into_a_tmux_pane_when_a_session_is_attached(self):
        calls = []

        def fake_tmux(*args):
            calls.append(args)
            return {"list-clients": "1", "list-windows": "vim\t@1\nclaude\t@7", "split-window": "%9"}.get(args[0], "")
        with mock.patch.object(projects, "_tmux", side_effect=fake_tmux), mock.patch.object(projects, "_show_guake") as guake:
            where = projects.open_claude_terminal("Claude · DEMO", str(self.ws), ["/bin/claude"], "Auftrag `x`")
        self.assertEqual(where, "in tmux (Fenster „claude“)")
        split = next(c for c in calls if c[0] == "split-window")
        self.assertEqual(split[:7], ("split-window", "-t", "@7", "-c", str(self.ws), "-P", "-F"))
        self.assertEqual(split[8:11], ("sh", "-c", projects.PANE_SCRIPT))
        self.assertEqual(split[-1], "/bin/claude")
        prompt_file = Path(split[12])
        self.assertEqual(prompt_file.read_text(), "Auftrag `x`")  # the pane reads and deletes it
        self.assertEqual(prompt_file.stat().st_mode & 0o777, 0o600)
        prompt_file.unlink()
        self.assertIn(("select-pane", "-t", "%9", "-T", "Claude · DEMO"), calls)
        self.assertIn(("select-window", "-t", "@7"), calls)
        guake.assert_called_once()

    def test_claude_queue_section_order_and_back(self):
        wiki = self.root / "DEMO.wiki"
        todo = lambda body: next(t for t in model.state(MON)["todos"] if t["body"].endswith(body))
        r = self.post("/api/claude/queue/add", {"ref": todo("paper")}).get_json()
        self.assertEqual(r["status"], "eingereiht, Claude startet nicht: Workspace fehlt im Steckbrief")
        self.post("/api/claude/queue/add", {"ref": todo("mail an MB")})
        self.assertIn("== Todos ==\n\n== Claude-Warteschlange ==\n- [ ] ! -> Claude: paper @26.11.\n    - [x] gliedern\n"
                      "- [ ] -> Claude: mail an MB\n\n== Ideen ==", wiki.read_text())
        self.assertEqual(todo("mail an MB")["section"], "Claude-Warteschlange")
        r = self.post("/api/claude/queue/shift", {"ref": todo("mail an MB"), "step": -1}).get_json()
        self.assertTrue(r["moved"])
        self.assertIn("== Claude-Warteschlange ==\n- [ ] -> Claude: mail an MB\n- [ ] ! -> Claude: paper @26.11.\n"
                      "    - [x] gliedern\n\n== Ideen ==", wiki.read_text())
        self.assertFalse(self.post("/api/claude/queue/shift", {"ref": todo("mail an MB"), "step": -1}).get_json()["moved"])
        self.post("/api/claude/queue/remove", {"ref": todo("paper")})
        self.assertIn("== Todos ==\n- [ ] ! -> Claude: paper @26.11.\n    - [x] gliedern\n\n== Claude-Warteschlange ==\n"
                      "- [ ] -> Claude: mail an MB\n\n== Ideen ==", wiki.read_text())

    def test_claude_queue_session_start_and_new_tasks(self):
        projects.set_steckbrief("DEMO", {"Workspace": [str(self.ws)], "Agent": "claude (Host)"})
        panes = self.root / "panes.json"
        sent, running = [], {"cmd": "claude"}

        def fake_tmux(*args):
            sent.append(args)
            return {"list-clients": "main", "list-windows": "claude\t@7", "split-window": "%4",
                    "display-message": running["cmd"]}.get(args[0], "")
        todo = lambda body: next(t for t in model.state(MON)["todos"] if t["body"].endswith(body))
        with mock.patch.object(projects, "QUEUE_PANES", panes), mock.patch.object(projects, "_tmux", side_effect=fake_tmux), \
                mock.patch.object(projects, "_show_guake"), mock.patch.object(projects, "host_claude", return_value="/usr/bin/claude"):
            r = self.post("/api/claude/queue/start", {"page": "DEMO"}).get_json()
            self.assertIn("leer", r["error"])
            self.assertIn("== Claude-Warteschlange ==", r["prompt"])
            # nothing running: queueing a task starts the session
            r = self.post("/api/claude/queue/add", {"ref": todo("paper")}).get_json()
            self.assertEqual(r["status"], "Claude startet auf dem Host, in tmux (Fenster „claude“)")
            split = next(c for c in sent if c[0] == "split-window")
            prompt = Path(split[12]).read_text()
            Path(split[12]).unlink()
            self.assertIn("Zeig mir den Plan kurz und warte auf mein OK", prompt)
            self.assertIn('isolation: "worktree"', prompt)
            self.assertIn("/DEMO.wiki unter `== Claude-Warteschlange ==`", prompt)
            self.assertIn(("select-pane", "-t", "%4", "-T", "Claude · DEMO · Warteschlange"), sent)
            self.assertTrue(self.client.get("/api/project/details?page=DEMO").get_json()["queue_running"])
            self.assertIn("läuft schon", self.post("/api/claude/queue/start", {"page": "DEMO"}).get_json()["error"])
            # a new task goes straight into the running session
            r = self.post("/api/claude/queue/add", {"ref": todo("mail an MB")}).get_json()
            self.assertEqual(r["status"], "an die laufende Sitzung geschickt")
            self.assertIn(("send-keys", "-t", "%4", "-l", "Neu in der Warteschlange: mail an MB"), sent)
            self.assertIn(("send-keys", "-t", "%4", "Enter"), sent)
            self.assertEqual(sum(c[0] == "split-window" for c in sent), 1)  # no second session
            # Claude ended, the pane waits in sh: the queue counts as stopped, ▶ starten works again
            running["cmd"] = "sh"
            self.assertFalse(self.client.get("/api/project/details?page=DEMO").get_json()["queue_running"])
            self.assertIsNotNone(self.post("/api/claude/queue/start", {"page": "DEMO"}).get_json()["started"])

    def test_gemma_extends_existing_steps(self):
        paper = next(t for t in model.state(MON)["todos"] if t["body"] == "paper")
        with mock.patch.object(model.llm, "chat_json", return_value={"schritte": ["Gliedern", "Literatur prüfen", "Abgabe"]}) as chat:
            r = self.post("/api/llm/split", {"ref": paper}).get_json()
        self.assertEqual(r["mode"], "erweitern")
        self.assertEqual(r["steps"], ["Literatur prüfen", "Abgabe"])  # 'gliedern' exists already
        self.assertIn("Vorhandene Schritte:\n- gliedern", chat.call_args[0][1])
        mail = next(t for t in model.state(MON)["todos"] if t["body"] == "mail an MB")
        with mock.patch.object(model.llm, "chat_json", return_value={"schritte": ["Entwurf"]}):
            self.assertEqual(self.post("/api/llm/split", {"ref": mail}).get_json()["mode"], "zerlegen")

    def test_gemma_assist_proposes_and_applies(self):
        (self.root / "DEMO.wiki").write_text("== Todos ==\n- [ ] paper @26.11.\n    - [ ] gliedern\n    - [ ] literatur suchen\n    - [x] alt\n- [ ] anderes\n")
        paper = next(t for t in model.state(MON)["todos"] if t["body"] == "paper")
        answer = {"neue_schritte": ["Abbildungen", "gliedern"], "abhaken": [2, 3, 9], "wieder_oeffnen": [3], "entfernen": [],
                  "todo_text": "Paper schreiben", "datum": "27.11.", "wichtig": None, "dringend": True,
                  "todo_erledigt": None, "erklaerung": "Literatur abgehakt, Abbildungen ergänzt"}
        with mock.patch.object(model.llm, "chat_json", return_value=answer) as chat:
            r = self.post("/api/llm/assist", {"ref": paper, "instruction": "hake die literatur ab, füge abbildungen hinzu, freitag, dringend"}).get_json()
        prompt = chat.call_args[0][1]
        self.assertIn("Todo: paper (geplant 26.11.)", prompt)
        self.assertIn("1. [ ] gliedern\n2. [ ] literatur suchen\n3. [x] alt", prompt)
        self.assertEqual(r["add"], ["Abbildungen"])  # 'gliedern' exists already
        self.assertEqual([x["label"] for x in r["tick"]], ["literatur suchen"])  # 'alt' is done already, 9 doesn't exist
        self.assertEqual([x["label"] for x in r["untick"]], ["alt"])
        self.assertEqual(r["changes"], {"body": "Paper schreiben", "date": "2026-11-27", "urgent": True})
        ops = {"add": r["add"], "tick": [x["ref"] for x in r["tick"]], "untick": [], "remove": [],
               "changes": {"body": r["changes"]["body"], "urgent": True}}
        done = self.post("/api/todo/apply", {"ref": paper, "ops": ops}).get_json()
        self.assertEqual(done["count"], 3)
        self.assertEqual((self.root / "DEMO.wiki").read_text().split("- [ ] anderes")[0].replace(
            next(l for l in (self.root / "DEMO.wiki").read_text().splitlines() if "literatur" in l), "LIT"),
            "== Todos ==\n- [ ] ! Paper schreiben @26.11.\n    - [ ] gliedern\nLIT\n    - [x] alt\n    - [ ] Abbildungen\n")
        self.assertRegex((self.root / "DEMO.wiki").read_text(), r"    - \[x\] literatur suchen ✓\d\d\.\d\d\.\d{4} \d\d:\d\d\n")
        self.post("/api/undo", {"id": done["undo"]})  # one step back for everything
        self.assertEqual((self.root / "DEMO.wiki").read_text(), "== Todos ==\n- [ ] paper @26.11.\n    - [ ] gliedern\n    - [ ] literatur suchen\n    - [x] alt\n- [ ] anderes\n")
        self.assertEqual(self.post("/api/llm/assist", {"ref": paper, "instruction": "  "}).status_code, 400)

    def test_api_lists_projects_with_steckbrief(self):
        projects.set_steckbrief("DEMO", {"GitLab": "group/project"})
        data = self.client.get("/api/projects", base_url="http://127.0.0.1:5124").get_json()["projects"]
        self.assertEqual([(p["page"], p["steckbrief"].get("GitLab")) for p in data],
                         [("DEMO", ["group/project"]), ("Dissertationsprojekt", None)])
        self.assertEqual(self.post("/api/project/open", {"page": "DEMO", "kind": "file", "rel": "../x"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
