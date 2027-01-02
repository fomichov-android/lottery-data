"""Офлайн-тесты update_superenalotto.py: python -m unittest discover -s tools"""

import datetime as dt
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import update_superenalotto as se  # noqa: E402

SAMPLE = "\n".join([
    se.HEADER,
    "186;2026;2026-11-20;38;50;69;80;88;89;46;48",
    "185;2026;2026-11-19;22;38;54;61;68;75;2;8",
]) + "\n"


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as f:
        return f.read()


def d(s):
    return dt.date.fromisoformat(s)


def it_time(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=se.IT_TZ)


def page(number, date, balls=(1, 2, 3, 4, 5, 90), jolly=7, star=5):
    def ul(items):
        return "<ul class='displayball'>" + "".join(f"<li>{b}" for b in items) + "</ul>"
    return (f"<h1>Results Superenalotto {number}/{date.year}<br>{date}  &nbsp; Day</h1>{ul(balls)}"
            f"<td>Jolly<br>{ul([jolly])}<td>Superstar<br>{ul([star])}")


def update(pages, now, text=SAMPLE):
    out = io.StringIO()
    with redirect_stdout(out):
        se.run_update(True, now_it=it_time(now), fetch=lambda x: pages.get(x.isoformat()), text=text)
    return out.getvalue()


class ParsePageTest(unittest.TestCase):
    def test_regular_draw(self):
        self.assertEqual(
            se.parse_draw_page(fixture("it_superenalotto_2026-12-31.html"), d("2026-12-31")),
            (209, d("2026-12-31"), [20, 39, 44, 76, 84, 86, 43, 23]),
        )

    def test_no_draw(self):
        self.assertIsNone(se.parse_draw_page(fixture("it_superenalotto_2026-12-30_none.html"), d("2026-12-30")))
        self.assertIsNone(se.parse_draw_page(None, d("2026-12-30")))

    def test_incomplete_draw_rejected(self):
        day = d("2026-12-31")
        for html in (page(1, day, balls=(1, 2, 3, 4, 5)), page(1, day).split("<td>Superstar")[0]):
            with self.assertRaises(se.UpdateError):
                se.parse_draw_page(html, day)


class UpdateTest(unittest.TestCase):
    def test_sunday_draw_moved_to_saturday(self):
        pages = {"2026-11-22": fixture("it_superenalotto_2026-11-22.html")}
        self.assertIn("+ 187;2026;2026-11-21;12;30;56;62;75;88;55;58", update(pages, "2026-11-23T09:00"))

    def test_sunday_draw_next_to_saturday_draw_rejected(self):
        pages = {"2026-11-21": page(187, d("2026-11-21")), "2026-11-22": page(188, d("2026-11-22"))}
        with self.assertRaises(se.UpdateError):
            update(pages, "2026-11-23T09:00")

    def test_extra_monday_draw(self):
        pages = {"2026-11-21": page(187, d("2026-11-21")), "2026-11-23": page(188, d("2026-11-23"))}
        out = update(pages, "2026-11-23T21:30")
        self.assertIn("+ 187;2026;2026-11-21", out)
        self.assertIn("+ 188;2026;2026-11-23", out)

    def test_today_not_requested_before_cutoff(self):
        asked = []
        with redirect_stdout(io.StringIO()):
            se.collect_new_draws(d("2026-11-20"), it_time("2026-11-21T20:30"), lambda x: asked.append(x))
            self.assertEqual(asked, [])
            se.collect_new_draws(d("2026-11-20"), it_time("2026-11-21T21:00"), lambda x: asked.append(x))
        self.assertEqual(asked, [d("2026-11-21")])

    def test_gap_in_numbers_rejected(self):
        with self.assertRaises(se.UpdateError):
            update({"2026-11-21": page(188, d("2026-11-21"))}, "2026-11-22T09:00")

    def test_number_restarts_in_new_year(self):
        text = se.HEADER + "\n209;2026;2026-12-31;20;39;44;76;84;86;43;23\n"
        self.assertIn("+ 1;2027;2027-01-02", update({"2027-01-02": page(1, d("2027-01-02"))}, "2027-01-02T22:00", text))

    def test_changed_last_draw_reported(self):
        same = {"2026-11-20": page(186, d("2026-11-20"), (38, 50, 69, 80, 88, 89), 46, 48)}
        self.assertIn("Recheck of 2026-11-20: OK", update(same, "2026-11-20T23:00"))
        with self.assertRaises(se.UpdateError):
            update({"2026-11-20": page(186, d("2026-11-20"))}, "2026-11-20T23:00")


class ArchiveTest(unittest.TestCase):
    def test_published_archive_valid(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(se.run_check(se.DATA_FILE), 0)
        rows = se.load_archive(se.read_data(se.DATA_FILE))
        self.assertEqual(rows[-1][1], d("2009-07-02"))
        self.assertFalse([date for _, date, _ in rows if date.weekday() == se.SUNDAY])


if __name__ == "__main__":
    unittest.main()
