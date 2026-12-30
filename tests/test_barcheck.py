import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

import barcheck

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
HEADER = "Date,Open,High,Low,Close,Volume\n"


class BarcheckTest(unittest.TestCase):
    def check(self, body, header=HEADER, **options):
        handle, path = tempfile.mkstemp(suffix=".csv")
        self.addCleanup(os.remove, path)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(header + body)
        return barcheck.check_file(path, **options)[1]

    def kinds(self, body, **options):
        return [issue.check for issue in self.check(body, **options)]

    def test_clean_example(self):
        self.assertEqual(barcheck.check_file(EXAMPLES / "clean.csv", "nyse"), (5, []))

    def test_messy_example(self):
        issues = barcheck.check_file(EXAMPLES / "messy.csv", "nyse")[1]
        self.assertEqual([(i.line, i.check) for i in issues], [
            (4, "duplicate-date"), (5, "bad-price"), (5, "missing-days"),
            (7, "possible-split"), (8, "unreadable")])

    def test_holiday_depends_on_calendar(self):
        body = "2024-01-12,10,11,9,10,1\n2024-01-16,10,11,9,10,1\n"
        self.assertEqual(self.kinds(body), ["missing-days"])
        self.assertEqual(self.kinds(body, calendar="nyse"), [])
        self.assertEqual(self.kinds(body, calendar="none"), [])

    def test_bar_on_closed_day(self):
        self.assertEqual(self.kinds("2024-12-25,10,11,9,10,1\n", calendar="nyse"), ["closed-day"])

    def test_out_of_order_is_not_also_a_gap(self):
        body = "2024-01-17,10,11,9,10,1\n2024-01-16,10,11,9,10,1\n2024-01-18,10,11,9,10,1\n"
        self.assertEqual(self.kinds(body), ["out-of-order"])

    def test_bad_numbers(self):
        self.assertEqual(self.kinds("2024-01-16,10,11,9,12,1\n"), ["bad-price"])
        self.assertEqual(self.kinds("2024-01-16,10,11,0,10,1\n"), ["bad-price"])
        self.assertEqual(self.kinds("2024-01-16,10,11,9,10,-1\n"), ["bad-volume"])
        self.assertEqual(self.kinds("2024-01-16,10,nan,9,10,1\n"), ["unreadable"])
        self.assertEqual(self.kinds("not-a-date,10,11,9,10,1\n"), ["unreadable"])

    def test_short_row(self):
        self.assertEqual(self.kinds("2024-01-16,10,11,9\n"), ["unreadable"])

    def test_reverse_split_and_ordinary_drop(self):
        first = "2024-01-16,10,11,9,10,1\n"
        issues = self.check(first + "2024-01-17,100,101,99,100,1\n")
        self.assertIn("1-for-10 reverse", issues[0].message)
        self.assertEqual(self.kinds(first + "2024-01-17,8,8.5,7.5,8,1\n"), [])

    def test_date_format_and_missing_volume(self):
        self.assertEqual(self.check("01/16/2024,10,11,9,10\n", header="date,open,high,low,close\n",
                                    date_format="%m/%d/%Y"), [])

    def test_files_that_cannot_be_checked(self):
        for header, body in (("Date,Close\n", "2024-01-16,10\n"), (HEADER, ""), ("", ""),
                             (HEADER, "2024-01-16 09:30:00,10,11,9,10,1\n")):
            with self.subTest(header=header, body=body), self.assertRaises(barcheck.InputError):
                self.check(body, header=header)

    def test_nyse_holidays(self):
        # Published NYSE full-day closures.
        self.assertEqual(sorted(barcheck.nyse_holidays(2024)), [
            date(2024, 1, 1), date(2024, 1, 15), date(2024, 2, 19), date(2024, 3, 29),
            date(2024, 5, 27), date(2024, 6, 19), date(2024, 7, 4), date(2024, 9, 2),
            date(2024, 11, 28), date(2024, 12, 25)])
        for good_friday in (date(2000, 4, 21), date(2008, 3, 21), date(2019, 4, 19),
                            date(2021, 4, 2), date(2022, 4, 15), date(2023, 4, 7),
                            date(2025, 4, 18), date(2026, 4, 3)):
            self.assertIn(good_friday, barcheck.nyse_holidays(good_friday.year))
        self.assertNotIn(date(2021, 12, 31), barcheck.nyse_holidays(2021))
        self.assertIn(date(2023, 1, 2), barcheck.nyse_holidays(2023))

    def test_exit_codes_and_json(self):
        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                return barcheck.main([str(a) for a in args]), out.getvalue()

        clean, messy = EXAMPLES / "clean.csv", EXAMPLES / "messy.csv"
        self.assertEqual(run("--calendar", "nyse", clean)[0], 0)
        code, text = run("--calendar", "nyse", "--json", clean, messy)
        self.assertEqual(code, 1)
        self.assertEqual([len(r["issues"]) for r in json.loads(text)], [0, 5])
        self.assertEqual(run(EXAMPLES / "nope.csv", messy)[0], 2)


if __name__ == "__main__":
    unittest.main()
