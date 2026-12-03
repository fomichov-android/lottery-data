"""Offline unit tests for update_ua.py: python -m unittest discover -s tools"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_ua as ug  # noqa: E402

HEADER = (
    "Розіграш;Дата проведення;Лототрон;Комплект кульок;Кулька номер 1;Кулька номер 2;"
    "Кулька номер 3;Кулька номер 4;Кулька номер 5;Кулька номер 6;"
    "переможців які вгадали 2 кульки;приз за 2 кульки;переможців які вгадали 3 кульки;"
    "приз за 3 кульки;переможців які вгадали 4 кульки;приз за 4 кульки;"
    "переможців які вгадали 5 кульок;приз за 5 кульок;переможців які вгадали 6 кульок;"
    "приз за 6 кульок;"
)
L2672 = "2672;2026-11-14;А;1;7;13;48;5;6;28;5971;55;735;108;37;2873;1;132883;0;36022324;"
L2671 = "2671;2026-11-11;А;4;18;52;32;8;2;37;4624;55;611;137;28;3998;0;0;0;35962522;"
L2673 = "2673;2026-11-18;Б;1;39;42;20;9;3;28;7245;55;910;121;63;2347;3;228292;0;36066225;"
L2674 = "2674;2026-11-21;Б;1;21;26;41;16;43;51;5093;55;596;141;25;4506;1;140826;0;36126781;"
L2675 = "2675;2026-11-25;Б;2;38;24;3;11;40;47;4558;55;564;137;29;3572;1;129487;0;36173448;"

SAMPLE = "\n".join([HEADER, L2672, L2671])  # UTF-8, LF, no trailing newline


def site_csv(*lines):
    return "\r\n".join([HEADER, *lines]) + "\r\n"


class ValidateLineTest(unittest.TestCase):
    def test_valid_line(self):
        self.assertEqual(ug.validate_line(L2675), 2675)

    def test_wrong_field_count(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675[:-1])  # no trailing ';'
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675 + "1;")

    def test_bad_number(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line("x" + L2675[4:])

    def test_bad_date(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675.replace("2026-11-25", "25.11.2026"))

    def test_ball_out_of_range(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675.replace(";38;24;", ";53;24;"))
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675.replace(";38;24;", ";0;24;"))

    def test_duplicate_balls(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675.replace(";38;24;", ";24;24;"))

    def test_non_integer_ball(self):
        with self.assertRaises(ug.UpdateError):
            ug.validate_line(L2675.replace(";38;24;", ";3a;24;"))


class ParseNewDrawsTest(unittest.TestCase):
    def test_new_draws_sorted_desc(self):
        csv = site_csv(L2673, L2675, L2674)
        self.assertEqual(ug.parse_new_draws(csv, 2672), [L2675, L2674, L2673])

    def test_gap_is_error(self):
        with self.assertRaises(ug.UpdateError):
            ug.parse_new_draws(site_csv(L2675, L2673), 2672)

    def test_must_start_right_after_last(self):
        with self.assertRaises(ug.UpdateError):
            ug.parse_new_draws(site_csv(L2675, L2674), 2672)

    def test_old_draws_ignored(self):
        self.assertEqual(ug.parse_new_draws(site_csv(L2673, L2672), 2672), [L2673])

    def test_no_new_draws(self):
        self.assertEqual(ug.parse_new_draws(site_csv(L2672), 2672), [])

    def test_invalid_line_is_error(self):
        with self.assertRaises(ug.UpdateError):
            ug.parse_new_draws(site_csv(L2673.replace("2026-11-18", "bad")), 2672)


class BuildContentTest(unittest.TestCase):
    def test_inserts_after_header_and_keeps_format(self):
        content = ug.build_content(SAMPLE, [L2675, L2674, L2673])
        self.assertEqual(content, "\n".join([HEADER, L2675, L2674, L2673, L2672, L2671]))
        self.assertNotIn("\r", content)
        self.assertFalse(content.endswith("\n"))

    def test_split_data(self):
        header, data, newline = ug.split_data(SAMPLE)
        self.assertEqual(header, HEADER)
        self.assertEqual(data, [L2672, L2671])
        self.assertEqual(newline, "\n")


class MainFlowTest(unittest.TestCase):
    def run_main(self, site_last, csv, argv=()):
        patches = [
            mock.patch.object(ug, "read_data", return_value=SAMPLE),
            mock.patch.object(ug, "fetch_site_last_draw", return_value=site_last),
            mock.patch.object(ug, "fetch_draws_csv", return_value=csv),
            mock.patch.object(ug, "write_data"),
            mock.patch("builtins.print"),
        ]
        mocks = [p.start() for p in patches]
        self.addCleanup(mock.patch.stopall)
        return ug.main(list(argv)), mocks[2], mocks[3]

    def test_nothing_new_does_nothing(self):
        code, fetch_csv, patch = self.run_main(2672, None)
        self.assertEqual(code, 0)
        fetch_csv.assert_not_called()
        patch.assert_not_called()

    def test_updates_file(self):
        code, fetch_csv, patch = self.run_main(2675, site_csv(L2675, L2674, L2673))
        self.assertEqual(code, 0)
        fetch_csv.assert_called_once_with(2673, 2675)
        patch.assert_called_once()
        self.assertTrue(patch.call_args[0][0].startswith(HEADER + "\n" + L2675 + "\n"))

    def test_dry_run_does_not_patch(self):
        code, _, patch = self.run_main(2675, site_csv(L2675, L2674, L2673), ["--dry-run"])
        self.assertEqual(code, 0)
        patch.assert_not_called()

    def test_gap_fails_without_patch(self):
        code, _, patch = self.run_main(2675, site_csv(L2675, L2673))
        self.assertNotEqual(code, 0)
        patch.assert_not_called()

    def test_incomplete_download_fails(self):
        code, _, patch = self.run_main(2675, site_csv(L2674, L2673))
        self.assertNotEqual(code, 0)
        patch.assert_not_called()

    def test_fallback_when_result_api_fails(self):
        with mock.patch.object(ug, "fetch_site_last_draw", side_effect=ug.UpdateError("down")), \
             mock.patch.object(ug, "fetch_draws_csv", return_value=site_csv(L2673)) as fetch_csv, \
             mock.patch("builtins.print"):
            self.assertEqual(ug.collect_new_draws(2672), [L2673])
            fetch_csv.assert_called_once_with(2673, 2672 + ug.FALLBACK_SPAN)


if __name__ == "__main__":
    unittest.main()
