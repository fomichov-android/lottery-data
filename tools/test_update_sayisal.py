"""Офлайн-тесты update_sayisal.py: python -m unittest discover -s tools"""

import datetime as dt
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import update_sayisal as sy  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")

SAMPLE = "\n".join([
    sy.HEADER,
    "3;2026;2026-01-07;13;24;44;79;80;89;39;44",
    "2;2026;2026-01-05;4;12;37;50;64;89;41;7",
    "1;2026;2026-01-03;30;47;58;68;70;78;37;89",
]) + "\n"


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def d(s):
    return dt.date.fromisoformat(s)


def tr_time(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=sy.TR_TZ)


class ParsePageTest(unittest.TestCase):
    def test_regular_draw(self):
        self.assertEqual(
            sy.parse_draw_page(fixture("tr_sayisal_2026-12-16.html"), d("2026-12-16")),
            (150, d("2026-12-16"), [19, 31, 57, 59, 72, 73, 1, 68]),
        )

    def test_first_draw_of_year(self):
        self.assertEqual(
            sy.parse_draw_page(fixture("tr_sayisal_2026-01-03.html"), d("2026-01-03")),
            (1, d("2026-01-03"), [30, 47, 58, 68, 70, 78, 37, 89]),
        )

    def test_without_superstar(self):
        # до 20.10.2021 SuperStar не разыгрывался
        self.assertEqual(
            sy.parse_draw_page(fixture("tr_sayisal_2021-10-18.html"), d("2021-10-18")),
            (125, d("2021-10-18"), [23, 26, 34, 44, 46, 56, 49, None]),
        )

    def test_seven_main_balls_rejected(self):
        with self.assertRaises(sy.UpdateError):
            sy.parse_draw_page(fixture("tr_sayisal_2023-04-12.html"), d("2023-04-12"))

    def test_no_draw_page(self):
        self.assertIsNone(sy.parse_draw_page(fixture("tr_superloto_2026-12-02_404.html"), d("2026-12-17")))
        self.assertIsNone(sy.parse_draw_page(None, d("2026-12-17")))

    def test_page_with_other_date_ignored(self):
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(sy.parse_draw_page(fixture("tr_sayisal_2026-12-16.html"), d("2026-12-14")))


class LineTest(unittest.TestCase):
    def test_roundtrip(self):
        for line in ["150;2026;2026-12-16;19;31;57;59;72;73;1;68", "125;2021;2021-10-18;23;26;34;44;46;56;49;"]:
            self.assertEqual(sy.format_line(*sy.parse_line(line)), line)

    def test_bad_lines(self):
        for line in ["150;2026;2026-12-16;19;31;57;59;72;73;1",       # нет SuperStar
                     "150;2026;2026-12-16;19;31;57;59;72;73;73;68",   # Joker совпадает с числом
                     "150;2026;2026-12-16;19;31;57;59;72;91;1;68",    # 91 вне диапазона
                     "150;2026;2026-12-16;19;31;57;59;72;73;1;91",    # SuperStar вне диапазона
                     "150;2026;2026-12-16;31;19;57;59;72;73;1;68",    # не по возрастанию
                     "150;2025;2026-12-16;19;31;57;59;72;73;1;68"]:   # год не совпадает
            with self.assertRaises(sy.UpdateError, msg=line):
                sy.parse_line(line)

    def test_superstar_may_repeat_main_ball(self):
        # SuperStar — отдельный барабан, может совпасть с основным числом
        sy.parse_line("139;2026;2026-11-21;3;33;35;51;52;54;61;51")


class CandidateDatesTest(unittest.TestCase):
    def test_regular_days_mon_wed_sat(self):
        # последний тираж ср 16.12, сейчас сб 19.12 23:10 -> регулярный только суббота
        regular, other = sy.candidate_dates(d("2026-12-16"), tr_time("2026-12-19T23:10"))
        self.assertEqual(regular, [d("2026-12-19")])
        self.assertEqual(other, [d("2026-12-17"), d("2026-12-18")])


class CollectTest(unittest.TestCase):
    @staticmethod
    def page(number, date, balls, joker, star):
        months = list(sy.MONTHS)
        return (f"<td><br>Saturday {date.day}th {months[date.month - 1]} {date.year} ({number})<BR>"
                "<ul class='displayball'>" + "".join(f"<li>{b}" for b in balls) + "</ul>"
                f"<td>Joker <ul class='displayball'><li>{joker}</ul>"
                f"<td>Super<br>Star <ul class='displayball'><li>{star}</ul>")

    def test_end_to_end_dry_run(self):
        day = d("2026-01-10")
        out = io.StringIO()
        with redirect_stdout(out):
            code = sy.run_update(True, fast=lambda *a: [], now_tr=tr_time("2026-01-11T09:00"),
                                 fetch_page=lambda x: self.page(4, x, [1, 2, 3, 4, 5, 90], 7, 5) if x == day else None,
                                 text=SAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("+ 4;2026;2026-01-10;1;2;3;4;5;90;7;5", out.getvalue())

    def test_joker_equal_to_main_ball_rejected(self):
        day = d("2026-01-10")
        with redirect_stdout(io.StringIO()), self.assertRaises(sy.UpdateError):
            sy.run_update(True, fast=lambda *a: [], now_tr=tr_time("2026-01-11T09:00"),
                          fetch_page=lambda x: self.page(4, x, [1, 2, 3, 4, 5, 90], 5, 5) if x == day else None,
                          text=SAMPLE)


class ArchiveTest(unittest.TestCase):
    def test_published_archive_valid(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(sy.run_check(sy.DATA_FILE), 0)
        rows = sy.validate_archive(sy.read_data(sy.DATA_FILE))
        self.assertEqual(rows[-1], (1, d("2020-08-03"), [4, 34, 39, 42, 47, 61, 72, None]))

    def test_crlf_rejected(self):
        with self.assertRaises(sy.UpdateError):
            sy.validate_archive(SAMPLE.replace("\n", "\r\n"))


if __name__ == "__main__":
    unittest.main()
