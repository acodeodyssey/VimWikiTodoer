import tempfile
from datetime import date
from unittest import mock
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import llm
import todo_menu as tm

MON = date(2026, 11, 23)  # a Monday


class TodoMenuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "index.wiki").write_text("= Index =\n[[Arbeit]]\n[[sub/Privat]]\n[[Missing]]\n- [ ] index task\n")
        (root / "Arbeit.wiki").write_text("- [ ] write paper\n- [x] send mail\n- [ ] review PR\n")
        (root / "sub").mkdir()
        (root / "sub" / "Privat.wiki").write_text("- [ ] buy milk\n")
        self._saved = (tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE)
        tm.th.VIMWIKI_DIR = str(root)
        tm.th.INDEX_FILE = str(root / "index.wiki")
        self.root = root

    def tearDown(self):
        tm.th.VIMWIKI_DIR, tm.th.INDEX_FILE = self._saved
        self.tmp.cleanup()

    def state(self, **kwargs):
        s = tm.MenuState(tm.wiki_files(), **kwargs)
        s.todos = tm.load_todos(s.files)
        return s

    def test_categories_skip_index_and_missing_files(self):
        s = self.state()
        self.assertEqual(s.categories, ["All", "Arbeit", "sub/Privat"])
        self.assertEqual(self.state(mode="add").categories, ["Arbeit", "sub/Privat"])
        self.assertNotIn("index task", [t[3] for t in s.rows()])

    def test_cycle_wraps_and_filters_by_category(self):
        s = self.state()
        self.assertEqual(len(s.rows()), 3)  # open todos only
        s.cycle(1)
        self.assertEqual(s.category, "Arbeit")
        self.assertEqual([t[3] for t in s.rows()], ["review PR", "write paper"])  # newest first
        s.show_done = True
        self.assertEqual(len(s.rows()), 3)
        s.cycle(2)
        self.assertEqual(s.category, "All")
        s.cycle(-1)
        self.assertEqual(s.category, "sub/Privat")

    def test_query_and_selection(self):
        s = self.state()
        s.query = "PR rev"
        self.assertEqual([t[3] for t in s.rows()], ["review PR"])
        s.query = ""
        s.move(10)
        self.assertEqual(s.selected, 2)
        s.move(-10)
        self.assertEqual(s.selected, 0)

    def test_toggle_and_append(self):
        s = self.state(start_category="Arbeit")
        s.set_mode("add")
        self.assertEqual(s.category, "Arbeit")
        tm.toggle_todo(s.rows()[0])
        tm.append_todo(s.category_file, "new thing")
        content = (self.root / "Arbeit.wiki").read_text()
        self.assertIn("- [x] review PR", content)
        self.assertTrue(content.endswith("- [ ] new thing\n"))
        self.assertIsNone(self.state().category_file)  # "All" can't receive todos

    def test_format_row(self):
        todo = (str(self.root / "sub" / "Privat.wiki"), 0, "x", "! -> buy milk")
        self.assertEqual(tm.format_row(todo, True),
                         ("●", tm.Markers(False, True, True, "buy milk"), None, "buy milk", "   · sub/Privat"))
        self.assertEqual(tm.format_row(todo, False)[4], "")
        dated = (todo[0], 0, " ", "* buy milk @26.11.")
        self.assertEqual(tm.format_row(dated, False, today=MON)[2:4], (date(2026, 11, 26), "buy milk"))

    def test_markers_round_trip(self):
        self.assertEqual(tm.parse_markers("* ! -> Name: parts"), (True, True, True, "Name: parts"))
        self.assertEqual(tm.parse_markers("-> ! * x"), (True, True, True, "x"))
        self.assertEqual(tm.parse_markers("! x"), (False, True, False, "x"))
        self.assertEqual(tm.parse_markers("* x"), (True, False, False, "x"))
        self.assertEqual(tm.parse_markers("→ x"), (False, False, True, "x"))
        self.assertEqual(tm.parse_markers("! ! x"), (False, True, False, "! x"))
        self.assertEqual(tm.parse_markers("wow! -> x"), (False, False, False, "wow! -> x"))
        self.assertEqual(tm.compose(True, True, True, "x"), "* ! -> x")
        self.assertEqual(tm.compose(False, False, False, "x"), "x")

    def test_progress_cycle_has_three_steps(self):
        seen = [" "]
        for _ in range(3):
            seen.append(tm.next_status(seen[-1]))
        self.assertEqual(seen, [" ", "o", "x", " "])
        self.assertEqual(tm.next_status("X"), " ")
        self.assertEqual((tm.next_status("."), tm.next_status("O")), ("x", "x"))  # old in-between states
        self.assertEqual("".join(tm.circle(c) for c in " .oOX"), "○◔◑◕●")

    def test_rewrite_keeps_indentation_and_markers(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("intro\n    - [ ] nested task\n- [ ] other\n")
        todo = tm.load_todos([str(path)])[0]
        tm.cycle_progress(todo)  # ○ → ◑
        tm.toggle_marker(tm.load_todos([str(path)])[0], "important")
        tm.toggle_marker(tm.load_todos([str(path)])[0], "urgent")
        tm.toggle_marker(tm.load_todos([str(path)])[0], "delegated")
        self.assertEqual(path.read_text(), "intro\n    - [o] * ! -> nested task\n- [ ] other\n")
        tm.toggle_marker(tm.load_todos([str(path)])[0], "important")
        self.assertIn("    - [o] ! -> nested task\n", path.read_text())

    def test_progress_states_are_loaded_and_toggled(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("- [O] almost\n- [X] big done\n")
        todos = tm.load_todos([str(path)])
        self.assertEqual([t[2] for t in todos], ["O", "X"])
        tm.toggle_todo(todos[0])
        tm.toggle_todo(todos[1])
        self.assertRegex(path.read_text(), r"^- \[x\] almost ✓\d\d\.\d\d\.\d{4} \d\d:\d\d\n- \[ \] big done\n$")

    def test_urgent_first_and_views(self):
        (self.root / "Arbeit.wiki").write_text("- [ ] a\n- [o] -> b\n- [ ] ! c\n")
        (self.root / "index.wiki").write_text("[[Zuerst]]\n[[Arbeit]]\n- [ ] ! ignored, index\n")
        (self.root / "Zuerst.wiki").write_text("- [ ] ! d\n")
        s = self.state()
        self.assertEqual([tm.parse_markers(t[3]).body for t in s.rows()], ["d", "c", "b", "a"])
        s.cycle_view()
        self.assertEqual(s.view, "urgent")
        self.assertEqual(len(s.rows()), 2)
        s.cycle_view()
        self.assertEqual(s.view, "important")
        self.assertEqual(s.rows(), [])
        s.cycle_view()
        self.assertEqual([t[3] for t in s.rows()], ["-> b"])
        s.cycle_view()
        self.assertEqual([t[3] for t in s.rows()], ["-> b"])  # [o] is in progress
        for view in ("due", "week", "undated", "all"):
            s.cycle_view()
            self.assertEqual(s.view, view)

    def test_sort_modes(self):
        (self.root / "Arbeit.wiki").write_text("- [ ] * imp\n- [ ] ! urg\n- [ ] plain\n- [ ] * ! both\n- [x] ! done\n")
        s = self.state(start_category="Arbeit", show_done=True)
        body = lambda: [tm.parse_markers(t[3]).body for t in s.rows()]
        self.assertEqual(s.sort, "date")  # no dates: like "urgent"
        self.assertEqual(body(), ["both", "urg", "imp", "plain", "done"])
        s.cycle_sort()
        self.assertEqual(s.sort, "urgent")
        self.assertEqual(body(), ["both", "urg", "imp", "plain", "done"])
        s.cycle_sort()
        self.assertEqual(s.sort, "important")
        self.assertEqual(body(), ["both", "imp", "urg", "plain", "done"])
        s.cycle_sort()
        self.assertEqual(s.sort, "newest")
        self.assertEqual(body(), ["both", "plain", "urg", "imp", "done"])  # done stays last
        s.cycle_sort()
        self.assertEqual(s.sort, "date")

    def test_select_follows_todo(self):
        (self.root / "Arbeit.wiki").write_text("- [ ] a\n- [ ] b\n")
        s = self.state(start_category="Arbeit")
        s.selected = 1
        todo = s.selected_todo()
        tm.toggle_marker(todo, "important")
        s.todos = tm.load_todos(s.files)
        s.select(todo[0], todo[1])
        self.assertEqual(s.selected, 0)
        self.assertEqual(s.selected_todo()[3], "* a")


    def test_done_listed_last_and_deleted(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("text\n- [x] old\n- [ ] a\n  - [X] nested old\n- [o] ! b\n")
        s = self.state(start_category="Arbeit", show_done=True)
        self.assertEqual([t[3] for t in s.rows()], ["! b", "a", "nested old", "old"])
        self.assertEqual(tm.delete_done(s.rows()), 2)
        self.assertEqual(path.read_text(), "text\n- [ ] a\n- [o] ! b\n")


    def test_archive_moves_done_todos_to_history(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("text\n- [x] old\n- [ ] a\n  - [X] * nested old\n")
        history = self.root / "history.wiki"
        s = self.state(start_category="Arbeit", show_done=True, today=MON)
        self.assertEqual(tm.archive_done(s.rows(), MON), 2)
        self.assertEqual(path.read_text(), "text\n- [ ] a\n")
        self.assertEqual(history.read_text(),
                         "= History =\n\n== 23.11.2026 ==\n- [x] old ([[Arbeit]])\n- [x] * nested old ([[Arbeit]])\n")
        # same day: no second heading; another day: a new one
        (self.root / "sub" / "Privat.wiki").write_text("- [x] milk\n")
        tm.archive_done(tm.load_todos([str(self.root / "sub" / "Privat.wiki")]), MON)
        self.assertTrue(history.read_text().endswith("- [x] * nested old ([[Arbeit]])\n- [x] milk ([[sub/Privat]])\n"))
        self.assertEqual(history.read_text().count("== 23.11.2026 =="), 1)  # same day: one heading
        # stale entry (line 1 is open now): nothing moved, no new heading
        self.assertEqual(tm.archive_done([(str(path), 1, "x", "a")], date(2026, 11, 24)), 0)
        self.assertNotIn("24.11.2026", history.read_text())
        self.assertEqual(path.read_text(), "text\n- [ ] a\n")

    def test_history_is_never_a_category(self):
        (self.root / "index.wiki").write_text("[[Arbeit]]\n[[history]]\n")
        (self.root / "history.wiki").write_text("- [x] archived\n")
        self.assertEqual(self.state().categories, ["All", "Arbeit"])

    def test_new_todos_go_into_the_todos_section(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("= A =\n== Todos ==\n- [ ] a\n=== sub ===\n- [ ] b\n\n== Notizen ==\nx\n")
        tm.append_todo(str(path), "neu")
        self.assertEqual(path.read_text(),
                         "= A =\n== Todos ==\n- [ ] a\n=== sub ===\n- [ ] b\n- [ ] neu\n\n== Notizen ==\nx\n")

    def test_done_time_is_recorded_and_removed(self):
        from datetime import datetime
        path = self.root / "Arbeit.wiki"
        path.write_text("- [ ] * paper @26.11.\n- [x] old done\n")
        at = datetime(2026, 11, 23, 14, 32)
        tm.rewrite_todo(tm.load_todos([str(path)])[0], status="x", now=at)
        self.assertEqual(path.read_text().splitlines()[0], "- [x] * paper @26.11. ✓23.11.2026 14:32")
        done = tm.load_todos([str(path)])[0]
        self.assertEqual(tm.split_done(done[3]), (at, "* paper @26.11."))
        self.assertEqual(tm.format_row(done, False, today=MON)[2:4], (date(2026, 11, 26), "paper"))  # shown without stamp
        tm.rewrite_todo(done, text=tm.set_date(done[3], date(2026, 11, 27), MON))  # edit while done: time stays
        self.assertEqual(path.read_text().splitlines()[0], "- [x] * paper ✓23.11.2026 14:32 @27.11.")
        tm.toggle_todo(tm.load_todos([str(path)])[0])  # reopen: stamp goes
        self.assertEqual(path.read_text().splitlines()[0], "- [ ] * paper @27.11.")
        tm.cycle_progress(tm.load_todos([str(path)])[1])  # old done todo → open: nothing to remove
        tm.cycle_progress(tm.load_todos([str(path)])[1])  # ◑: no stamp for unfinished
        self.assertEqual(path.read_text().splitlines()[1], "- [o] old done")
        path.write_text("- [x] legacy\n")
        tm.rewrite_todo(tm.load_todos([str(path)])[0], text="legacy renamed")  # done before stamps: no invented time
        self.assertEqual(path.read_text(), "- [x] legacy renamed\n")

    def test_archived_todos_keep_their_done_time(self):
        from datetime import datetime
        path = self.root / "Arbeit.wiki"
        path.write_text("- [ ] a\n")
        tm.rewrite_todo(tm.load_todos([str(path)])[0], status="x", now=datetime(2026, 11, 20, 9, 5))
        tm.archive_done(tm.load_todos([str(path)]), MON)
        self.assertIn("- [x] a ✓20.11.2026 09:05 ([[Arbeit]])", (self.root / "history.wiki").read_text())

    # ── notes

    def test_notes_go_under_todays_heading_newest_day_first(self):
        from datetime import datetime
        path = self.root / "Arbeit.wiki"
        path.write_text("- [ ] a\n\n== Notizen ==\n\n=== ältere Notizen ===\nalt\n")
        tm.add_note(str(path), "eins", datetime(2026, 11, 23, 9, 5))
        tm.add_note(str(path), "zwei", datetime(2026, 11, 23, 14, 30))
        tm.add_note(str(path), "morgen", datetime(2026, 11, 24, 8, 0))
        self.assertEqual(path.read_text(),
                         "- [ ] a\n\n== Notizen ==\n\n=== 24.11.2026 ===\n- 08:00 morgen\n"
                         "\n=== 23.11.2026 ===\n- 09:05 eins\n- 14:30 zwei\n"
                         "\n=== ältere Notizen ===\nalt\n")
        self.assertEqual(tm.todays_notes(str(path), date(2026, 11, 23)), ["- 09:05 eins", "- 14:30 zwei"])
        self.assertEqual(tm.load_todos([str(path)])[0][3], "a")  # todos untouched

    def test_notes_section_is_created_when_missing(self):
        from datetime import datetime
        path = self.root / "Arbeit.wiki"
        path.write_text("- [ ] a")  # no newline at the end
        tm.add_note(str(path), "x", datetime(2026, 11, 23, 9, 5))
        self.assertEqual(path.read_text(), "- [ ] a\n\n== Notizen ==\n\n=== 23.11.2026 ===\n- 09:05 x\n")

    def test_diary_notes_and_note_categories(self):
        from datetime import datetime
        diary = tm.diary_file(MON)
        tm.add_note(diary, "erste", datetime(2026, 11, 23, 9, 0), diary=True)
        tm.add_note(diary, "zweite", datetime(2026, 11, 23, 9, 30), diary=True)
        self.assertEqual(Path(diary).read_text(), "= 23.11.2026 =\n\n- 09:00 erste\n- 09:30 zweite\n")
        self.assertEqual(tm.todays_notes(diary, MON, diary=True), ["- 09:00 erste", "- 09:30 zweite"])
        s = self.state(mode="note")
        self.assertEqual(s.categories, ["Tagesnotiz", "Arbeit", "sub/Privat"])
        self.assertIsNone(s.category_file)
        self.assertEqual(s.rows(), [])
        s.set_mode("list")
        self.assertEqual(s.category, "All")

    def test_link_descriptions_and_diary_index(self):
        (self.root / "index.wiki").write_text("[[diary/diary|Tagesnotizen]]\n[[Arbeit|Job]] [[https://x.de|web]]\n")
        (self.root / "diary").mkdir()
        (self.root / "diary" / "diary.wiki").write_text("= Diary =\n")
        self.assertEqual(self.state().categories, ["All", "Arbeit"])

    def test_all_tab_groups_by_category_newest_first(self):
        s = self.state()  # Arbeit: write paper, review PR | Privat: buy milk
        self.assertEqual([t[3] for t in s.rows()], ["review PR", "write paper", "buy milk"])

    # ── dates & planning

    def test_dates_are_parsed_set_and_removed(self):
        self.assertEqual(tm.split_date("review PR @26.11.", MON), (date(2026, 11, 26), "review PR"))
        self.assertEqual(tm.split_date("x @05.01.", MON)[0], date(2027, 1, 5))  # nearest year
        self.assertEqual(tm.split_date("x @26.11.2027", MON)[0], date(2027, 11, 26))
        self.assertEqual(tm.split_date("mail a@b.de @31.02.", MON), (None, "mail a@b.de @31.02."))
        self.assertEqual(tm.set_date("* x @26.11.", date(2026, 11, 27), MON), "* x @27.11.")
        self.assertEqual(tm.set_date("* x @26.11.", None, MON), "* x")
        self.assertEqual(tm.set_date("x", date(2028, 3, 1), MON), "x @01.03.2028")

    def test_alt_arrows_walk_the_date(self):
        nov = lambda d: date(2026, 11, d)
        self.assertEqual(tm.shifted(None, 1, MON), MON)          # no date → today
        self.assertEqual(tm.shifted(nov(20), 1, MON), MON)       # overdue → today
        self.assertEqual(tm.shifted(MON, 1, MON), nov(24))
        self.assertEqual(tm.shifted(nov(25), -1, MON), nov(24))
        self.assertIsNone(tm.shifted(MON, -1, MON))              # today → no date
        self.assertIsNone(tm.shifted(nov(20), -1, MON))
        self.assertIsNone(tm.shifted(None, -1, MON))

    def test_typed_dates_are_normalized(self):
        n = lambda text: tm.normalize_dates(text, MON)
        self.assertEqual(n("a @heute"), "a @23.11.")
        self.assertEqual(n("a @morgen"), "a @24.11.")
        self.assertEqual(n("a @übermorgen"), "a @25.11.")
        self.assertEqual(n("a @fr"), "a @27.11.")
        self.assertEqual(n("a @Montag"), "a @30.11.")  # today's weekday means next week
        self.assertEqual(n("a @+10"), "a @03.12.")
        self.assertEqual(n("a @26.11"), "a @26.11.")
        self.assertEqual(n("@llm a@b.de @unbekannt"), "@llm a@b.de @unbekannt")

    def test_date_sort_and_filters(self):
        (self.root / "Arbeit.wiki").write_text(
            "- [ ] none\n- [ ] ! later @30.11.\n- [ ] past @20.11.\n- [ ] today @23.11.\n- [ ] * far @15.12.\n")
        s = self.state(start_category="Arbeit", today=MON)
        body = lambda: [tm.split_date(tm.parse_markers(t[3]).body, MON)[1] for t in s.rows()]
        s.sort = "date"
        self.assertEqual(body(), ["past", "today", "later", "far", "none"])
        for view, expected in (("due", ["past", "today"]), ("week", ["past", "today"]), ("undated", ["none"])):
            s.view = view
            self.assertEqual(body(), expected, view)

    def test_default_list_is_grouped_by_day(self):
        (self.root / "Arbeit.wiki").write_text(
            "- [ ] none\n- [ ] b @24.11.\n- [ ] ! a @24.11.\n- [ ] past @20.11.\n- [x] done @23.11.\n"
            "- [ ] far @15.12.\n- [ ] next week @04.12.\n")
        s = self.state(start_category="Arbeit", today=MON, show_done=True)
        self.assertEqual(s.sort, "date")
        groups = [("erledigt" if tm.is_done(t[2]) else tm.date_group(tm.todo_date(t, MON), MON)[1], t[3])
                  for t in s.rows()]
        self.assertEqual(groups, [
            ("überfällig", "past @20.11."),
            ("morgen · Di 24.11.", "! a @24.11."), ("morgen · Di 24.11.", "b @24.11."),
            ("Fr 04.12.", "next week @04.12."),
            ("später", "far @15.12."),
            ("ohne Datum", "none"),
            ("erledigt", "done @23.11."),
        ])

    def test_subtasks_go_below_existing_children(self):
        path = self.root / "Arbeit.wiki"
        path.write_text("- [ ] big\n    - [ ] old step\n- [ ] other\n")
        big = tm.load_todos([str(path)])[0]
        tm.insert_subtasks(big, ["one", "two"])
        self.assertEqual(path.read_text(),
                         "- [ ] big\n    - [ ] old step\n    - [ ] one\n    - [ ] two\n- [ ] other\n")
        path.write_text("x\n- [ ] new first\n- [ ] big\n")
        self.assertEqual(tm.fresh(big)[1], 2)  # found again although it moved
        path.write_text("- [ ] something else\n")
        self.assertIsNone(tm.fresh(big))

    # ── gemma answers are validated, never trusted

    def test_llm_parse_entry_is_validated(self):
        answer = {"text": " folien  fertig ", "datum": "2026-11-26", "dringend": True, "wichtig": "ja",
                  "datei": "Gibt es nicht"}
        with mock.patch.object(llm, "chat_json", return_value=answer):
            result = llm.parse_entry("bis do folien, dringend", ["Arbeit", "DEMO"], "Arbeit", MON)
        self.assertEqual(result, {"text": "folien fertig", "datum": "26.11.2026", "dringend": True,
                                  "wichtig": False, "datei": "Arbeit"})

    def test_llm_lists_are_cleaned(self):
        with mock.patch.object(llm, "chat_json", return_value={"auswahl": [
                {"nr": 2, "grund": "überfällig"}, {"nr": 2}, {"nr": 9}, {"nr": "x"}, "junk"]}):
            self.assertEqual(llm.suggest_day(["a", "b"], [], MON), [(1, "überfällig")])
        with mock.patch.object(llm, "chat_json", return_value={"schritte": ["- [ ] 1. Folien gliedern", 3, "folien gliedern", ""]}):
            self.assertEqual(llm.decompose("folien", "X"), ["Folien gliedern"])
        with mock.patch.object(llm, "chat_json", return_value={"todos": "kein array"}):
            with self.assertRaises(llm.LLMError):
                llm.next_steps("notes", "X", [], MON)
        self.assertEqual(llm.notes_excerpt("a" * 10, limit=20), "a" * 10)
        self.assertEqual(len(llm.notes_excerpt("a" * 100, limit=20)), 20 + len("\n[…]\n"))


if __name__ == "__main__":
    unittest.main()
