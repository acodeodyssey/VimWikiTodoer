import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ical  # noqa: E402

ical.LOCAL = ical.ZoneInfo("Europe/Berlin")

ICS = """BEGIN:VCALENDAR
PRODID:Microsoft Exchange Server 2010
BEGIN:VTIMEZONE
TZID:W. Europe Standard Time
END:VTIMEZONE
BEGIN:VEVENT
UID:weekly
SUMMARY:Jour fixe\\, Team
LOCATION:Raum X-E1-202
DTSTART;TZID=W. Europe Standard Time:20261015T100000
DTEND;TZID=W. Europe Standard Time:20261015T110000
RRULE:FREQ=WEEKLY;UNTIL=20261119T090000Z;BYDAY=TH
EXDATE;TZID=W. Europe Standard Time:20261029T100000
END:VEVENT
BEGIN:VEVENT
UID:weekly
RECURRENCE-ID;TZID=W. Europe Standard Time:20261105T100000
SUMMARY:Jour fixe (verschoben)
DTSTART;TZID=W. Europe Standard Time:20261106T140000
DTEND;TZID=W. Europe Standard Time:20261106T150000
END:VEVENT
BEGIN:VEVENT
UID:weekly
RECURRENCE-ID;TZID=W. Europe Standard Time:20261112T100000
SUMMARY:Abgesagt: Jour fixe
STATUS:CANCELLED
DTSTART;TZID=W. Europe Standard Time:20261112T100000
DTEND;TZID=W. Europe Standard Time:20261112T110000
END:VEVENT
BEGIN:VEVENT
UID:allday
SUMMARY:Konferenz
DTSTART;VALUE=DATE:20261123
DTEND;VALUE=DATE:20261125
X-MICROSOFT-CDO-BUSYSTATUS:OOF
END:VEVENT
BEGIN:VEVENT
UID:utc
SUMMARY:Call mit
  Tokio
DTSTART:20261124T080000Z
DTEND:20261124T083000Z
X-MICROSOFT-CDO-BUSYSTATUS:TENTATIVE
END:VEVENT
BEGIN:VEVENT
UID:daily
SUMMARY:Standup
DTSTART;TZID="Romance Standard Time":20261123T091500
DURATION:PT15M
RRULE:FREQ=DAILY;COUNT=3
TRANSP:TRANSPARENT
END:VEVENT
END:VCALENDAR
"""


class IcalTests(unittest.TestCase):
    def events(self, first, last):
        return ical.occurrences(ical.parse_events(ICS), first, last)

    def test_weekly_series_across_dst_with_exceptions(self):
        got = [(e["date"], e["start"][11:16], e["title"]) for e in self.events(date(2026, 10, 12), date(2026, 11, 22))
               if "Jour" in e["title"]]
        self.assertEqual(got, [
            ("2026-10-15", "10:00", "Jour fixe, Team"),
            ("2026-10-22", "10:00", "Jour fixe, Team"),
            # 29.10. excluded (EXDATE), time stays 10:00 after the switch to winter time on 25.10.
            ("2026-11-06", "14:00", "Jour fixe (verschoben)"),  # 05.11. moved to Friday afternoon
            # 12.11. cancelled; 19.11. is the UNTIL day and still included
            ("2026-11-19", "10:00", "Jour fixe, Team"),
        ])
        self.assertEqual(self.events(date(2026, 10, 15), date(2026, 10, 15))[0]["location"], "Raum X-E1-202")

    def test_all_day_utc_folded_tentative_and_free(self):
        week = self.events(date(2026, 11, 23), date(2026, 11, 29))
        konferenz = [e for e in week if e["title"] == "Konferenz"]
        self.assertEqual(len(konferenz), 1)
        self.assertTrue(konferenz[0]["all_day"])
        self.assertEqual(konferenz[0]["end"][:10], "2026-11-25")  # two days, end exclusive
        call = next(e for e in week if e["title"] == "Call mit Tokio")  # folded line joined
        self.assertEqual((call["start"][11:16], call["end"][11:16], call["tentative"]), ("09:00", "09:30", True))
        standups = [e for e in week if e["title"] == "Standup"]
        self.assertEqual([(s["date"], s["start"][11:16], s["end"][11:16]) for s in standups],
                         [("2026-11-23", "09:15", "09:30"), ("2026-11-24", "09:15", "09:30"), ("2026-11-25", "09:15", "09:30")])
        self.assertTrue(standups[0]["free"])

    def test_window_and_broken_input(self):
        self.assertEqual(self.events(date(2026, 12, 1), date(2026, 12, 31)), [])
        broken = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:kaputt\nDTSTART:garbage\nEND:VEVENT\n" \
                 "BEGIN:VEVENT\nSUMMARY:ok\nDTSTART:20261201T100000Z\nEND:VEVENT\nEND:VCALENDAR\n"
        self.assertEqual([e["title"] for e in ical.occurrences(ical.parse_events(broken), date(2026, 12, 1), date(2026, 12, 1))], ["ok"])

    def test_sources_report_errors_without_leaking_urls(self):
        result = ical.calendar(["/nonexistent/x.ics", "https://127.0.0.1:1/owa/calendar/SECRET/calendar.ics"],
                               date(2026, 11, 23), date(2026, 11, 23))
        self.assertEqual(result["events"], [])
        self.assertEqual(len(result["errors"]), 2)
        self.assertNotIn("SECRET", " ".join(result["errors"]))


if __name__ == "__main__":
    unittest.main()
