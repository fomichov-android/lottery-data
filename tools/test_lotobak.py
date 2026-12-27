"""Офлайн-тесты быстрого источника: python -m unittest discover -s tools"""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lotobak as lb  # noqa: E402
import update_sayisal as sy  # noqa: E402
import update_tr as tr  # noqa: E402


def d(s):
    return dt.date.fromisoformat(s)


def at(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=lb.TR_TZ)


def item(number, date, numbers, **extras):
    return {"number": number, "date": date, "time": "21:30", "numbers": numbers, "tiers": [],
            "extras": [{"label": k, "value": v} for k, v in extras.items()]}


def body(*items):
    return json.dumps({"draws": list(items)}).encode()


OLD = item(153, "2026-12-22", [52, 37, 26, 2, 42, 40])
NEW = item(154, "2026-12-24", [43, 41, 13, 33, 53, 51])
LAST = (153, d("2026-12-22"))
NOW = at("2026-12-24T21:45")


class QuietTest(unittest.TestCase):
    def setUp(self):
        ctx = contextlib.redirect_stdout(io.StringIO())
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)


class ParseTest(QuietTest):
    def test_sorted_and_oldest_first(self):
        self.assertEqual(lb.parse_draws(body(NEW, OLD), NOW), [
            (153, d("2026-12-22"), [2, 26, 37, 40, 42, 52]),
            (154, d("2026-12-24"), [13, 33, 41, 43, 51, 53]),
        ])

    def test_joker_and_superstar(self):
        full = item(154, "2026-12-26", [8, 26, 31, 39, 44, 71], Joker=63, SüperStar=37)
        self.assertEqual(lb.parse_draws(body(full), at("2026-12-26T22:00"), sy.LOTOBAK_EXTRAS),
                         [(154, d("2026-12-26"), [8, 26, 31, 39, 44, 71, 63, 37])])

    def test_incomplete_draw_skipped(self):
        no_star = item(154, "2026-12-26", [8, 26, 31, 39, 44, 71], Joker=63)
        self.assertEqual(lb.parse_draws(body(no_star), at("2026-12-26T22:00"), sy.LOTOBAK_EXTRAS), [])

    def test_draw_before_its_time_rejected(self):
        with self.assertRaises(lb.LotobakError):
            lb.parse_draws(body(NEW), at("2026-12-24T21:00"))

    def test_broken_response_rejected(self):
        for bad in (b"<html>", b"{}", body({"date": "2026-12-24"}), body(item(154, "2026-12-24", ["1"] * 6))):
            with self.assertRaises(lb.LotobakError, msg=bad):
                lb.parse_draws(bad, NOW)


class FastDrawsTest(QuietTest):
    def fast(self, *bodies):
        answers = iter(bodies)
        return tr.fast_draws(*LAST, NOW, request=lambda *a, **k: next(answers), sleep=lambda s: None)

    def test_new_draw_confirmed_by_second_request(self):
        self.assertEqual(self.fast(body(NEW, OLD), body(NEW, OLD)),
                         [(154, d("2026-12-24"), [13, 33, 41, 43, 51, 53])])

    def test_changed_numbers_not_published(self):
        self.assertEqual(self.fast(body(NEW), body(item(154, "2026-12-24", [43, 41, 13, 33, 53, 52]))), [])

    def test_invalid_draws_not_published(self):
        for bad in (item(155, "2026-12-24", [1, 2, 3, 4, 5, 6]),    # пропуск номера
                    item(154, "2026-12-24", [1, 2, 3, 4, 5, 61]),   # вне диапазона
                    item(154, "2026-12-24", [1, 2, 3, 4, 5])):      # пять шаров
            self.assertEqual(self.fast(body(bad), body(bad)), [], msg=bad)

    def test_source_down(self):
        def down(*a, **k):
            raise tr.UpdateError("HTTP 503")
        self.assertEqual(tr.fast_draws(*LAST, NOW, request=down, sleep=lambda s: None), [])


    def test_today_taken_from_its_own_page_when_list_is_stale(self):
        def request(url, **k):
            return json.dumps({"draw": NEW}).encode() if url.endswith("/2026-12-24/") else body(OLD)
        self.assertEqual(tr.fast_draws(*LAST, NOW, request=request, sleep=lambda s: None),
                         [(154, d("2026-12-24"), [13, 33, 41, 43, 51, 53])])

    def test_page_with_other_date_ignored(self):
        def request(url, **k):
            return json.dumps({"draw": OLD}).encode() if url.endswith("/2026-12-24/") else body(OLD)
        self.assertEqual(tr.fast_draws(*LAST, NOW, request=request, sleep=lambda s: None), [])


class CrossCheckTest(QuietTest):
    row = (144, d("2026-12-01"), [2, 18, 25, 29, 34, 42])
    now = at("2026-12-02T09:00")

    def page(self, balls):
        return ("<span class='f20'>Tuesday 1st December 2026 (144)</span><ul class='displayball'>"
                + "".join(f"<li>{b}" for b in balls) + "</ul>")

    def test_same_numbers_or_not_published(self):
        tr.cross_check(self.row, self.now, lambda x: self.page(self.row[2]))
        tr.cross_check(self.row, self.now, lambda x: None)

    def test_difference_fails(self):
        with self.assertRaises(tr.UpdateError):
            tr.cross_check(self.row, self.now, lambda x: self.page([2, 18, 25, 29, 34, 43]))


class WaitTest(QuietTest):
    def wait(self, start, answers):
        clock = [at(start)]

        def sleep(seconds):
            clock[0] += dt.timedelta(seconds=seconds)

        def request(url, **k):
            if url.endswith("-27/"):
                return None  # отдельной страницы тиража ещё нет
            return answers.pop(0) if len(answers) > 1 else answers[0]
        return lb.wait_for_draw(lambda: clock[0], sleep, request), clock[0]

    # Даты заведомо позже архива: воскресенье, тираж Süper Loto
    draw = item(1, "2099-12-27", [1, 2, 3, 4, 5, 6])

    def test_waits_until_published(self):
        ready, finished = self.wait("2099-12-27T18:00", [body(OLD), body(OLD), body(self.draw)])
        self.assertTrue(ready)
        self.assertEqual(finished.strftime("%H:%M"), "21:34")

    def test_gives_up_at_midnight(self):
        self.assertFalse(self.wait("2099-12-27T18:00", [body(OLD)])[0])

    def test_no_draw_on_friday(self):
        self.assertFalse(self.wait("2099-12-25T18:00", [body(OLD)])[0])

    def test_already_in_archive(self):
        self.assertFalse(self.wait("2026-12-24T22:00", [body(NEW)])[0])


if __name__ == "__main__":
    unittest.main()
