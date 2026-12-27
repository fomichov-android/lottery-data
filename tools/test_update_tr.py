"""Офлайн-тесты update_tr.py: python -m unittest discover -s tools"""

import datetime as dt
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import update_tr as tr  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
ARCHIVE = os.path.join(FIXTURES, "tr_archive_2026-12-01.csv")

SAMPLE = "\n".join([
    tr.HEADER,
    "144;2026;2026-12-01;2;18;25;29;34;42",
    "143;2026;2026-11-29;3;7;11;29;31;38",
    "142;2026;2026-11-26;10;17;28;32;33;42",
]) + "\n"


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def read_archive():
    with open(ARCHIVE, encoding="utf-8", newline="") as f:
        return f.read()


def d(s):
    return dt.date.fromisoformat(s)


def tr_time(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=tr.TR_TZ)


class ParsePageTest(unittest.TestCase):
    def test_regular_draw(self):
        html = fixture("tr_superloto_2026-12-01.html")
        self.assertEqual(
            tr.parse_draw_page(html, d("2026-12-01")),
            (144, d("2026-12-01"), [2, 18, 25, 29, 34, 42]),
        )

    def test_first_draw_of_year(self):
        html = fixture("tr_superloto_2026-01-01.html")
        self.assertEqual(
            tr.parse_draw_page(html, d("2026-01-01")),
            (1, d("2026-01-01"), [34, 36, 39, 45, 53, 55]),
        )

    def test_no_draw_page(self):
        # на дату без тиража сайт отвечает 404 с короткой страницей без блока шаров
        self.assertIsNone(tr.parse_draw_page(fixture("tr_superloto_2026-12-02_404.html"), d("2026-12-02")))
        self.assertIsNone(tr.parse_draw_page(None, d("2026-12-02")))

    def test_page_with_other_date_ignored(self):
        html = fixture("tr_superloto_2026-12-01.html")
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(tr.parse_draw_page(html, d("2026-12-02")))


class ValidateTest(unittest.TestCase):
    last = (144, d("2026-12-01"))

    def check(self, draws):
        tr.validate_new_draws(*self.last, draws)

    def test_ok(self):
        self.check([(145, d("2026-12-03"), [1, 2, 3, 4, 5, 60])])

    def test_duplicate_ball(self):
        with self.assertRaises(tr.UpdateError):
            self.check([(145, d("2026-12-03"), [1, 2, 3, 4, 5, 5])])

    def test_ball_61(self):
        with self.assertRaises(tr.UpdateError):
            self.check([(145, d("2026-12-03"), [1, 2, 3, 4, 5, 61])])

    def test_number_gap(self):
        with self.assertRaises(tr.UpdateError):
            self.check([(146, d("2026-12-03"), [1, 2, 3, 4, 5, 6])])

    def test_year_change(self):
        tr.validate_new_draws(156, d("2025-12-30"), [(1, d("2026-01-01"), [34, 36, 39, 45, 53, 55])])
        with self.assertRaises(tr.UpdateError):
            tr.validate_new_draws(156, d("2025-12-30"), [(157, d("2026-01-01"), [1, 2, 3, 4, 5, 6])])

    def test_date_not_after_last(self):
        with self.assertRaises(tr.UpdateError):
            self.check([(145, d("2026-12-01"), [1, 2, 3, 4, 5, 6])])
        with self.assertRaises(tr.UpdateError):
            self.check([(145, d("2026-11-30"), [1, 2, 3, 4, 5, 6])])

    def test_bad_csv_line(self):
        for line in ["145;2026;2026-12-03;1;2;3;4;5",          # 5 чисел
                     "145;2025;2026-12-03;1;2;3;4;5;6",        # год не совпадает с датой
                     "145;2026;2026-12-03;6;5;4;3;2;1",        # не по возрастанию
                     "145;2026;03.12.2026;1;2;3;4;5;6"]:       # формат даты
            with self.assertRaises(tr.UpdateError, msg=line):
                tr.parse_line(line)


class BuildContentTest(unittest.TestCase):
    def test_insert_after_header(self):
        new = ["146;2026;2026-12-06;1;2;3;4;5;6", "145;2026;2026-12-03;7;8;9;10;11;12"]
        out = tr.build_content(SAMPLE, new)
        header, rest = SAMPLE.split("\n", 1)
        self.assertEqual(out, header + "\n" + "\n".join(new) + "\n" + rest)
        self.assertTrue(out.encode("utf-8").endswith(rest.encode("utf-8")))


class CandidateDatesTest(unittest.TestCase):
    def test_before_cutoff_today_excluded(self):
        # последний тираж вт 01.12, сейчас чт 03.12 22:00 -> сегодня ещё не проверяем
        regular, other = tr.candidate_dates(d("2026-12-01"), tr_time("2026-12-03T22:00"))
        self.assertEqual(regular, [])
        self.assertEqual(other, [d("2026-12-02")])

    def test_after_cutoff_today_included(self):
        regular, other = tr.candidate_dates(d("2026-12-01"), tr_time("2026-12-03T23:05"))
        self.assertEqual(regular, [d("2026-12-03")])
        self.assertEqual(other, [d("2026-12-02")])


class CollectTest(unittest.TestCase):
    def run_collect(self, pages, now, last=(144, "2026-12-01")):
        calls = []

        def fetch(day):
            calls.append(day)
            return pages.get(day)

        with redirect_stdout(io.StringIO()):
            draws = tr.collect_new_draws(last[0], d(last[1]), tr_time(now), fetch)
        return draws, calls

    @staticmethod
    def page(number, date, balls):
        months = list(tr.MONTHS)
        return (f"<span class='f20'>Someday {date.day}th {months[date.month - 1]} {date.year} ({number})</span>"
                "<ul class='displayball'>" + "".join(f"<li>{b}" for b in balls) + "</ul>")

    def test_single_regular_day_only(self):
        day = d("2026-12-03")
        draws, calls = self.run_collect({day: self.page(145, day, [1, 2, 3, 4, 5, 6])}, "2026-12-03T23:10")
        self.assertEqual(draws, [(145, day, [1, 2, 3, 4, 5, 6])])
        self.assertEqual(calls, [day])  # других дней не запрашивали: прошёл один день тиражей

    def test_moved_draw_found_by_gap(self):
        # тираж перенесён на субботу 05.12: в воскресенье находим №146 -> разрыв -> проверяем остальные дни
        sat, sun = d("2026-12-05"), d("2026-12-06")
        pages = {sat: self.page(145, sat, [1, 2, 3, 4, 5, 6]), sun: self.page(146, sun, [7, 8, 9, 10, 11, 12])}
        draws, calls = self.run_collect(pages, "2026-12-06T23:30", last=(144, "2026-12-03"))
        self.assertEqual([x[0] for x in draws], [145, 146])
        self.assertIn(sat, calls)

    def test_end_to_end_dry_run(self):
        day = d("2026-12-03")
        out = io.StringIO()
        with redirect_stdout(out):
            code = tr.run_update(True, fast=lambda *a: [], now_tr=tr_time("2026-12-04T09:00"),
                                 fetch_page=lambda x: self.page(145, x, [1, 2, 3, 4, 5, 6]) if x == day else None,
                                 text=read_archive())
        self.assertEqual(code, 0)
        self.assertIn("+ 145;2026;2026-12-03;1;2;3;4;5;6", out.getvalue())


class ArchiveTest(unittest.TestCase):
    def test_published_archive_valid(self):
        # Рабочий файл public/superloto_tr.csv растёт; проверяем только целостность и начало истории
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tr.run_check(tr.DATA_FILE), 0)
        rows = tr.validate_archive(tr.read_data(tr.DATA_FILE))
        self.assertEqual(rows[-1][0:2], (1, d("2020-08-02")))

    def test_bundled_archive_valid(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tr.run_check(ARCHIVE), 0)
        with open(ARCHIVE, encoding="utf-8") as f:
            rows = tr.validate_archive(f.read())
        self.assertEqual(rows[0], (144, d("2026-12-01"), [2, 18, 25, 29, 34, 42]))
        self.assertEqual(rows[-1][0:2], (1, d("2020-08-02")))

    def test_archive_with_gap_rejected(self):
        broken = SAMPLE.replace("143;2026;2026-11-29;3;7;11;29;31;38\n", "")
        with self.assertRaises(tr.UpdateError):
            tr.validate_archive(broken)

    def test_crlf_rejected(self):
        with self.assertRaises(tr.UpdateError):
            tr.validate_archive(SAMPLE.replace("\n", "\r\n"))


if __name__ == "__main__":
    unittest.main()
