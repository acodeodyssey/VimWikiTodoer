import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import model  # noqa: E402
import server  # noqa: E402

tm = model.tm
MON = date(2026, 11, 23)
POST = {"X-Todo-Web": "1"}


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.root = Path(self.tmp.name)
        (root / "index.wiki").write_text("[[DEMO]]\n[[Privat]]\n")
        (root / "DEMO.wiki").write_text(
            "= DEMO =\n\n== Todos ==\n- [ ] * paper @26.11.\n    - [x] gliedern\n    - [ ] schreiben\n- [o] user management\n"
            "\n== Von Claude ==\n%% kommentar\n- [ ] ! branches mergen\n\n== Ideen ==\nIdee eins\n\n"
            "== Notizen ==\n\n=== 20.11.2026 ===\n- 10:00 telefonat\n\n=== ältere Notizen ===\nalt\n")
        (root / "Privat.wiki").write_text("== 27.10 ==\nmeeting notiz\n\n- [ ] -> Bea: steuer\n- [x] fahrrad\n")
        self._saved = (tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE)
        tm.th.VIMWIKI_DIR = str(root)
        tm.th.INDEX_FILE = str(root / "index.wiki")
        self.client = server.app.test_client()
        self._config = model.CONFIG_PATH
        model.CONFIG_PATH = root / "config" / "config.json"
        model._gitlab_cache.clear()

    def tearDown(self):
        tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE = self._saved
        model.CONFIG_PATH = self._config
        self.tmp.cleanup()

    def todo(self, body):
        return next(t for t in model.state(MON)["todos"] if t["body"] == body)

    def post(self, path, data, headers=POST):
        return self.client.post(path, json=data, headers=headers, base_url="http://127.0.0.1:5124")

    # ── reading
    def test_state_has_sections_parents_and_markers(self):
        st = model.state(MON)
        self.assertEqual(st["files"], ["DEMO", "Privat"])
        paper = self.todo("paper")
        self.assertEqual((paper["important"], paper["date"], paper["section"]), (True, "2026-11-26", "Todos"))
        self.assertEqual(self.todo("gliedern")["parent"], paper["id"])
        self.assertIsNone(self.todo("user management")["parent"])
        self.assertEqual(self.todo("user management")["progress"], 2)
        claude = self.todo("branches mergen")
        self.assertEqual((claude["section"], claude["urgent"]), ("Von Claude", True))
        self.assertTrue(self.todo("Bea: steuer")["delegated"])

    def test_journal_finds_dated_blocks(self):
        tm.add_note(tm.diary_file(MON), "diary eintrag", diary=True)
        entries = model.journal(MON)
        self.assertEqual([(e["date"], e["source"]) for e in entries],
                         [("2026-11-23", "Tagesnotiz"), ("2026-11-20", "DEMO"), ("2026-10-27", "Privat")])
        self.assertEqual(entries[2]["lines"], ["meeting notiz", "- [ ] -> Bea: steuer", "- [x] fahrrad"])
        self.assertIsNone(model.heading_date("Python 3.10", MON))
        self.assertEqual(model.heading_date("Termin mit Name 08.06", MON), date(2026, 6, 8))
        self.assertEqual(model.heading_date("14.07.26", MON), date(2026, 7, 14))
        self.assertEqual(model.heading_date("20.12", MON), date(2026, 12, 20))  # within 30 days: this year
        self.assertEqual(model.heading_date("20.02", MON), date(2026, 2, 20))  # far future → last year

    def test_sections_search_history(self):
        titles = [s["title"] for s in model.sections(str(self.root / "DEMO.wiki"))]
        self.assertEqual(titles, ["DEMO", "Todos", "Von Claude", "Ideen", "Notizen"])
        self.assertEqual([h["file"] for h in model.search("telefonat")], ["DEMO"])
        (self.root / "history.wiki").write_text("= History =\n\n== 23.11.2026 ==\n- [x] a ([[DEMO]])\n- [x] * b ([[Privat|P]])\n")
        stats = model.history_stats(MON)
        self.assertEqual(stats["days"], {"2026-11-23": 2})
        self.assertEqual([i["project"] for i in stats["items"]], ["DEMO", "Privat"])
        status = self.root / "STATUS.md"
        status.write_text("# S\n\n## Wartet auf deine Entscheidung\n\n- [ ] pushen\n\n## Risiko\n- x\n")
        self.assertEqual(model.md_section(status, "Wartet auf"), "- [ ] pushen")

    # ── writing through the API
    def test_update_status_markers_date_and_body(self):
        paper = self.todo("paper")
        self.assertEqual(self.post("/api/todo/update", {"ref": paper, "changes": {"status": "o"}}).status_code, 200)
        paper = self.todo("paper")
        self.post("/api/todo/update", {"ref": paper, "changes": {"urgent": True, "date": "2026-11-27"}})
        paper = self.todo("paper")
        self.assertEqual(paper["text"], "* ! paper @27.11.")
        self.post("/api/todo/update", {"ref": paper, "changes": {"body": "paper fertig @fr", "important": False}})
        friday = tm.date_token(tm.relative_date("fr", date.today()))  # the server resolves @fr from the real today
        self.assertIn(f"- [o] ! paper fertig {friday}\n", (self.root / "DEMO.wiki").read_text())
        self.post("/api/todo/update", {"ref": self.todo("paper fertig"), "changes": {"date": None}})
        self.assertIn("- [o] ! paper fertig\n", (self.root / "DEMO.wiki").read_text())

    def test_stale_ref_is_a_conflict(self):
        paper = self.todo("paper")
        (self.root / "DEMO.wiki").write_text("== Todos ==\n- [ ] ganz anders\n")
        r = self.post("/api/todo/update", {"ref": paper, "changes": {"status": "x"}})
        self.assertEqual(r.status_code, 409)
        self.assertEqual((self.root / "DEMO.wiki").read_text(), "== Todos ==\n- [ ] ganz anders\n")

    def test_add_note_subtasks_archive(self):
        r = self.post("/api/todo/add", {"file": "DEMO", "text": "neu @morgen"})
        self.assertEqual(r.status_code, 200)
        text = (self.root / "DEMO.wiki").read_text()
        self.assertLess(text.index("- [ ] neu @"), text.index("== Von Claude =="))  # into == Todos ==
        self.post("/api/note", {"target": "DEMO", "text": "web notiz"})
        self.assertRegex((self.root / "DEMO.wiki").read_text(), r"== Notizen ==\n\n=== \d\d\.\d\d\.\d{4} ===\n- \d\d:\d\d web notiz\n")
        self.post("/api/todo/subtasks", {"ref": self.todo("user management"), "steps": ["a", " ", "b"]})
        self.assertIn("- [o] user management\n    - [ ] a\n    - [ ] b\n", (self.root / "DEMO.wiki").read_text())
        r = self.post("/api/todo/done-away", {"refs": [self.todo("fahrrad"), self.todo("gliedern")], "archive": True})
        self.assertEqual(r.get_json()["count"], 2)
        self.assertNotIn("fahrrad", (self.root / "Privat.wiki").read_text())
        self.assertIn("- [x] fahrrad ([[Privat]])", (self.root / "history.wiki").read_text())

    # ── safety
    def test_writes_need_header_local_host_and_origin(self):
        paper = self.todo("paper")
        data = {"ref": paper, "changes": {"status": "x"}}
        self.assertEqual(self.post("/api/todo/update", data, headers={}).status_code, 403)
        self.assertEqual(self.post("/api/todo/update", data, headers={**POST, "Origin": "https://evil.example"}).status_code, 403)
        r = self.client.post("/api/todo/update", json=data, headers=POST, base_url="http://evil.example:5124")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/api/state", base_url="http://rebind.example:5124").status_code, 403)
        self.assertFalse(self.todo("paper")["done"])
        self.assertEqual(self.post("/api/open", {"name": "../../etc/passwd"}).status_code, 404)

    def test_version_changes_on_save_and_static_pages_load(self):
        before = self.client.get("/api/version", base_url="http://127.0.0.1:5124").get_json()["version"]
        self.post("/api/note", {"target": "Tagesnotiz", "text": "x"})
        after = self.client.get("/api/version", base_url="http://localhost:5124").get_json()["version"]
        self.assertNotEqual(before, after)
        for path in ("/", "/static/app.js", "/static/style.css"):
            self.assertEqual(self.client.get(path, base_url="http://127.0.0.1:5124").status_code, 200, path)

    def test_close_ends_only_the_app_profile(self):
        with mock.patch.object(server.subprocess, "run") as run:
            self.assertEqual(self.post("/api/close", {}).status_code, 200)
            self.assertEqual(self.post("/api/close", {}, headers={}).status_code, 403)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args[0][0], ["pkill", "-TERM", "-f", f"--user-data-dir={server.PROFILE}"])

    # ── settings, calendar, GitLab
    def test_config_template_is_private_and_env_free(self):
        with mock.patch.dict(model.os.environ, {"GITLAB_TOKEN": ""}, clear=False):
            cfg = model.config()
        self.assertTrue(model.CONFIG_PATH.exists())
        self.assertEqual(model.CONFIG_PATH.stat().st_mode & 0o777, 0o600)
        self.assertEqual((cfg["calendar"], cfg["gitlab_token"]), ([], ""))
        model.CONFIG_PATH.write_text('{"calendar": "~/x.ics", "gitlab_token": "abc", "gitlab_url": "https://git.example/"}')
        cfg = model.config()
        self.assertEqual((cfg["calendar"], cfg["gitlab_token"], cfg["gitlab_url"]), (["~/x.ics"], "abc", "https://git.example"))

    def test_broken_config_is_reported_not_ignored(self):
        model.config()
        model.CONFIG_PATH.write_text('{\n  "calendar": [https://x.example/c.ics],\n  "gitlab_token": "t"\n}')
        data = self.client.get("/api/calendar?start=2026-11-23&end=2026-11-23", base_url="http://127.0.0.1:5124").get_json()
        self.assertTrue(data["configured"])
        self.assertIn("kein gültiges JSON (Zeile 2)", data["errors"][0])
        self.assertIn("kein gültiges JSON", model.gitlab_issues()["error"])

    def test_calendar_endpoint_reads_configured_file(self):
        ics = self.root / "cal.ics"
        ics.write_text("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Jour fixe\nDTSTART;TZID=W. Europe Standard Time:20261124T100000\n"
                       "DTEND;TZID=W. Europe Standard Time:20261124T110000\nEND:VEVENT\nEND:VCALENDAR\n")
        model.config()  # template
        model.CONFIG_PATH.write_text('{"calendar": ["%s"]}' % ics)
        data = self.client.get("/api/calendar?start=2026-11-23&end=2026-11-29", base_url="http://127.0.0.1:5124").get_json()
        self.assertEqual([(e["date"], e["title"]) for e in data["events"]], [("2026-11-24", "Jour fixe")])
        self.assertTrue(data["configured"])
        self.assertEqual(self.client.get("/api/calendar?start=2026-01-01&end=2026-12-31",
                                         base_url="http://127.0.0.1:5124").status_code, 400)

    def test_gitlab_token_only_goes_to_the_configured_host(self):
        model.config()
        model.CONFIG_PATH.write_text('{"gitlab_token": "t", "gitlab_url": "https://gitlab.example.com"}')
        calls = []

        def fake(path, settings, max_age=300, timeout=8):
            calls.append(settings["gitlab_url"] + path)
            return {"state": "closed", "title": "Motivieren"}
        with mock.patch.object(model, "_gitlab", side_effect=fake):
            links = model.gitlab_links([
                "https://gitlab.example.com/group/project/demo_decision/-/work_items/1",
                "https://evil.example/mas/x/-/issues/2",
                "https://gitlab.example.com.evil.example/a/-/issues/3"])
        self.assertEqual(list(links), ["https://gitlab.example.com/group/project/demo_decision/-/work_items/1"])
        self.assertEqual(links[list(links)[0]]["short"], "demo_decision#1")
        self.assertEqual(calls, ["https://gitlab.example.com/api/v4/projects/group%2Fproject%2Fdemo_decision/issues/1"])

    def test_gitlab_issues_and_todo_links(self):
        model.config()
        model.CONFIG_PATH.write_text('{"gitlab_token": "t"}')
        issue = {"title": "Motivieren", "web_url": "https://gitlab.example.com/g/p/-/issues/1",
                 "references": {"full": "g/p#1"}, "labels": ["Feature"], "state": "opened"}

        def fake(path, settings, max_age=300, timeout=8):
            if path == "/api/v4/user":
                return {"id": 7, "username": "jl"}
            if "merge_requests" in path:
                return [] if "reviewer_id=7" in path else [{**issue, "title": "MR", "web_url": "u/-/merge_requests/2",
                                                             "references": {"full": "g/p!2"}}]
            return [issue]
        with mock.patch.object(model, "_gitlab", side_effect=fake):
            data = model.gitlab_issues()
        self.assertEqual(([i["short"] for i in data["issues"]], [m["short"] for m in data["merge_requests"]]), (["p#1"], ["p!2"]))
        with mock.patch.object(model, "_gitlab", side_effect=model.GitLabError("Token ungültig")):
            self.assertEqual(model.gitlab_issues()["error"], "Token ungültig")
        self.post("/api/todo/add", {"file": "DEMO", "text": "Motivieren [[https://gitlab.example.com/g/p/-/issues/1|p#1]]"})
        todo = self.todo("Motivieren [[https://gitlab.example.com/g/p/-/issues/1|p#1]]")
        self.assertEqual(todo["links"], ["https://gitlab.example.com/g/p/-/issues/1"])

    def gitlab_fake(self, path, settings, max_age=300, timeout=8):
        if path == "/api/v4/user":
            return {"id": 7, "username": "jl"}
        if path.startswith("/api/v4/projects?"):
            return [{"id": 42, "path_with_namespace": "group/project/demo_core", "name": "demo_core"}]
        if "/labels" in path:
            return [{"name": "Feature", "color": "#0f0"}]
        if "merge_requests" in path:
            return []
        return [{"title": "Alt", "web_url": "https://g/x/-/issues/1", "references": {"full": "group/project/demo_core#1"},
                 "labels": ["Bug"], "updated_at": "2026-11-20T10:00:00Z", "assignees": [{"username": "jl"}]}]

    def test_gitlab_tab_list_and_create_issue(self):
        model.config()
        model.CONFIG_PATH.write_text('{"gitlab_token": "t"}')
        posted = []

        def fake_post(path, payload, settings):
            posted.append((settings["gitlab_url"] + path, payload))
            return {"title": payload["title"], "web_url": "https://gitlab.example.com/group/project/demo_core/-/issues/9",
                    "references": {"full": "group/project/demo_core#9"}, "labels": ["Feature"]}
        with mock.patch.object(model, "_gitlab", side_effect=self.gitlab_fake), \
                mock.patch.object(model, "_gitlab_post", side_effect=fake_post):
            listing = self.client.get("/api/gitlab/list?scope=assigned", base_url="http://127.0.0.1:5124").get_json()
            self.assertEqual([(i["project"], i["updated"], i["assignees"]) for i in listing["items"]],
                             [("group/project/demo_core", "2026-11-20", ["jl"])])
            self.assertEqual(self.client.get("/api/gitlab/list?scope=nope", base_url="http://127.0.0.1:5124").status_code, 400)
            # unknown project is refused before anything is sent
            r = self.post("/api/gitlab/issue", {"project": 99, "title": "x"})
            self.assertEqual(r.status_code, 400)
            self.assertEqual(posted, [])
            # new issue + new todo
            r = self.post("/api/gitlab/issue", {"project": 42, "title": " Neues  Ding ", "description": "d",
                                                "labels": ["Feature", ""], "assign_me": True, "todo_file": "DEMO"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(posted[0], ("https://gitlab.example.com/api/v4/projects/42/issues",
                                         {"title": "Neues Ding", "description": "d", "labels": "Feature", "assignee_ids": [7]}))
            self.assertIn("- [ ] Neues Ding [[https://gitlab.example.com/group/project/demo_core/-/issues/9|demo_core#9]]",
                          (self.root / "DEMO.wiki").read_text())
            # issue from an existing todo: the link is appended to that todo, date kept at the end
            paper = self.todo("paper")
            self.post("/api/gitlab/issue", {"project": 42, "title": "paper", "assign_me": False, "todo_ref": paper})
            self.assertNotIn("assignee_ids", posted[1][1])
            self.assertIn("- [ ] * paper [[https://gitlab.example.com/group/project/demo_core/-/issues/9|demo_core#9]] @26.11.",
                          (self.root / "DEMO.wiki").read_text())
        # without the header nothing is created
        self.assertEqual(self.post("/api/gitlab/issue", {"project": 42, "title": "x"}, headers={}).status_code, 403)

    def test_hidden_gitlab_projects(self):
        model.config()
        model.CONFIG_PATH.write_text('{"gitlab_token": "t", "calendar": ["x.ics"]}')
        self.assertEqual(self.post("/api/gitlab/hide", {"project": "other/resources/hardware/", "hide": True}).get_json()["hidden"],
                         ["other/resources/hardware"])
        saved = model.json.loads(model.CONFIG_PATH.read_text())
        self.assertEqual((saved["gitlab_token"], saved["calendar"]), ("t", ["x.ics"]))  # rest of the file kept
        self.assertEqual(model.CONFIG_PATH.stat().st_mode & 0o777, 0o600)
        hw = {"title": "Akku", "web_url": "https://g/hw/-/issues/5", "references": {"full": "other/resources/hardware#5"}, "labels": []}

        def fake(path, settings, max_age=300, timeout=8):
            if path.startswith("/api/v4/projects?"):
                return [{"id": 1, "path_with_namespace": "other/resources/hardware"}, {"id": 42, "path_with_namespace": "group/project/demo_core"}]
            if path == "/api/v4/user":
                return {"id": 7, "username": "jl"}
            if "merge_requests" in path:
                return []
            return [hw, {**hw, "web_url": "https://g/c/-/issues/1", "references": {"full": "group/project/demo_core#1"}}]
        with mock.patch.object(model, "_gitlab", side_effect=fake):
            listing = model.gitlab_list("assigned")
            self.assertEqual(([i["project"] for i in listing["items"]], listing["hidden_count"]), (["group/project/demo_core"], 1))
            self.assertEqual([i["short"] for i in model.gitlab_issues()["issues"]], ["demo_core#1"])
            self.assertEqual([p["id"] for p in model.gitlab_projects()], [42])
        self.post("/api/gitlab/hide", {"project": "other/resources/hardware", "hide": False})
        self.assertEqual(model.config()["gitlab_hide"], [])
        self.assertTrue(model.hidden_project("other/resources/hardware/sub", ["other/resources/hardware"]))
        self.assertFalse(model.hidden_project("other/resources/hardware2", ["other/resources/hardware"]))

    def test_done_time_in_state_and_history(self):
        paper = self.todo("paper")
        self.post("/api/todo/update", {"ref": paper, "changes": {"status": "x"}})
        paper = self.todo("paper")
        self.assertTrue(paper["done"])
        self.assertRegex(paper["done_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")
        self.assertEqual(paper["body"], "paper")  # stamp not part of the shown text
        (self.root / "history.wiki").write_text("== 23.11.2026 ==\n- [x] a ✓20.11.2026 09:05 ([[DEMO]])\n- [x] b ([[DEMO]])\n")
        stats = model.history_stats(MON)
        self.assertEqual(stats["days"], {"2026-11-20": 1, "2026-11-23": 1})
        self.assertEqual([(i["text"], i["time"]) for i in stats["items"]], [("b", None), ("a", "09:05")])

    def test_create_issue_reports_missing_write_permission(self):
        model.config()
        model.CONFIG_PATH.write_text('{"gitlab_token": "t"}')
        with mock.patch.object(model, "_gitlab", side_effect=self.gitlab_fake), \
                mock.patch.object(model, "_gitlab_post", side_effect=model.GitLabError("GitLab: HTTP 403: Work Item: Create fehlt")):
            r = self.post("/api/gitlab/issue", {"project": 42, "title": "x", "todo_file": "DEMO"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("Work Item: Create", r.get_json()["error"])
        self.assertNotIn("- [ ] x [[", (self.root / "DEMO.wiki").read_text())  # no todo for a failed issue

    # ── undo, batch, move, delete, auto archive
    def test_undo_restores_and_refuses_after_outside_changes(self):
        wiki = self.root / "DEMO.wiki"
        before = wiki.read_text()
        r = self.post("/api/todo/update", {"ref": self.todo("paper"), "changes": {"status": "x"}}).get_json()
        self.assertIn("undo", r)
        self.assertNotEqual(wiki.read_text(), before)
        self.assertEqual(self.post("/api/undo", {"id": r["undo"]}).get_json()["undone"], "Änderung")
        self.assertEqual(wiki.read_text(), before)
        self.assertEqual(self.post("/api/undo", {"id": r["undo"]}).status_code, 409)  # only once
        r = self.post("/api/todo/add", {"file": "DEMO", "text": "neu"}).get_json()
        wiki.write_text(wiki.read_text() + "edited in vim\n")
        self.assertEqual(self.post("/api/undo", {"id": r["undo"]}).status_code, 409)
        self.assertIn("edited in vim", wiki.read_text())

    def test_batch_is_one_undo_step(self):
        refs = [self.todo("paper"), self.todo("user management")]
        r = self.post("/api/todo/batch", {"items": [{"ref": x, "changes": {"date": "2026-11-30"}} for x in refs]
                                          + [{"ref": {"file": "DEMO", "line": 99, "text": "weg"}, "changes": {}}]}).get_json()
        self.assertEqual(r["count"], 2)  # the stale one is skipped
        self.assertEqual(self.todo("user management")["date"], "2026-11-30")
        self.post("/api/undo", {"id": r["undo"]})
        self.assertIsNone(self.todo("user management")["date"])

    def test_move_and_delete_take_their_steps_along(self):
        self.post("/api/todo/move", {"ref": self.todo("paper"), "file": "Privat", "changes": {"date": "2026-12-01", "urgent": True}})
        demo, privat = (self.root / "DEMO.wiki").read_text(), (self.root / "Privat.wiki").read_text()
        self.assertNotIn("paper", demo)
        self.assertNotIn("gliedern", demo)
        self.assertIn("- [ ] * ! paper @01.12.\n    - [x] gliedern\n    - [ ] schreiben\n", privat)
        self.post("/api/todo/delete", {"ref": self.todo("paper")})
        self.assertNotIn("paper", (self.root / "Privat.wiki").read_text())
        self.assertNotIn("gliedern", (self.root / "Privat.wiki").read_text())
        self.assertEqual(self.post("/api/todo/move", {"ref": self.todo("fahrrad"), "file": "Nope"}).status_code, 409)

    def test_nest_under_another_todo_and_back(self):
        wiki = self.root / "DEMO.wiki"
        before = wiki.read_text()
        # 'paper' (with its steps) below 'user management', which comes after it in the same file
        r = self.post("/api/todo/nest", {"ref": self.todo("paper"), "parent": self.todo("user management")}).get_json()
        self.assertIn("== Todos ==\n- [o] user management\n    - [ ] * paper @26.11.\n        - [x] gliedern\n"
                      "        - [ ] schreiben\n\n== Von Claude ==", wiki.read_text())
        self.assertEqual(self.todo("paper")["parent"], self.todo("user management")["id"])
        self.post("/api/undo", {"id": r["undo"]})
        self.assertEqual(wiki.read_text(), before)
        # a step goes under another todo, then back out to its parent's level
        self.post("/api/todo/nest", {"ref": self.todo("schreiben"), "parent": self.todo("branches mergen")})
        self.assertIn("- [ ] ! branches mergen\n    - [ ] schreiben\n\n", wiki.read_text())
        self.post("/api/todo/unnest", {"ref": self.todo("schreiben")})
        self.assertIn("- [ ] ! branches mergen\n- [ ] schreiben\n\n", wiki.read_text())
        self.assertIsNone(self.todo("schreiben")["parent"])
        # across files: Privat's last line has no newline at the end
        (self.root / "Privat.wiki").write_text("- [ ] -> Bea: steuer\n- [x] fahrrad")
        self.post("/api/todo/nest", {"ref": self.todo("paper"), "parent": self.todo("fahrrad")})
        self.assertEqual((self.root / "Privat.wiki").read_text(),
                         "- [ ] -> Bea: steuer\n- [x] fahrrad\n    - [ ] * paper @26.11.\n        - [x] gliedern\n")
        self.assertNotIn("paper", wiki.read_text())
        # not below itself or its own step, not out of the top level
        self.assertEqual(self.post("/api/todo/nest", {"ref": self.todo("paper"), "parent": self.todo("gliedern")}).status_code, 400)
        self.assertEqual(self.post("/api/todo/unnest", {"ref": self.todo("user management")}).status_code, 400)

    def test_auto_archive_after_configured_days(self):
        model.config()
        model.CONFIG_PATH.write_text('{"auto_archive_days": 7}')
        (self.root / "Privat.wiki").write_text("- [x] alt ✓10.11.2026 09:00\n- [x] frisch ✓20.11.2026 09:00\n- [x] ohne Zeit\n- [ ] offen\n")
        model._last_auto_archive["at"] = 0
        self.assertEqual(model.auto_archive(MON, every=0), 1)
        self.assertEqual((self.root / "Privat.wiki").read_text(), "- [x] frisch ✓20.11.2026 09:00\n- [x] ohne Zeit\n- [ ] offen\n")
        self.assertIn("alt ✓10.11.2026 09:00 ([[Privat]])", (self.root / "history.wiki").read_text())
        model.CONFIG_PATH.write_text('{"auto_archive_days": 0}')
        self.assertEqual(model.auto_archive(date(2027, 1, 1), every=0), 0)  # switched off
        self.assertEqual(self.client.get("/api/state", base_url="http://127.0.0.1:5124").get_json()["inbox"], "Quick Notes")

    def test_llm_parse_endpoint(self):
        answer = {"text": "Folien", "datum": "26.11.", "dringend": True, "wichtig": False, "datei": "Privat"}
        with mock.patch.object(model.llm, "chat_json", return_value=answer):
            r = self.post("/api/llm/parse", {"text": "bis do folien dringend", "current": "DEMO"})
        data = r.get_json()
        self.assertEqual(data["file"], "Privat")
        self.assertTrue(data["text"].startswith("! Folien @26.11."))
        with mock.patch.object(model.llm, "chat_json", side_effect=model.llm.LLMError("weg")):
            self.assertEqual(self.post("/api/llm/parse", {"text": "x"}).status_code, 502)


if __name__ == "__main__":
    unittest.main()
