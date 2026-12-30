"""barcheck: find common problems in daily price CSV files. Standard library only."""

import argparse
import csv
import json
import math
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

__version__ = "0.1.0"

PRICES = ("open", "high", "low", "close")
SPLITS = (1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50)
# Full-day NYSE closures since 2000 that no yearly rule predicts.
SPECIAL_CLOSURES = {
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11), date(2007, 1, 2), date(2012, 10, 29), date(2012, 10, 30),
    date(2018, 12, 5), date(2025, 1, 9),
}


class InputError(Exception):
    """The file can't be checked at all."""


@dataclass
class Issue:
    line: int  # line in the CSV; for missing days, the bar after the gap
    date: str
    check: str
    message: str


@dataclass
class Bar:
    line: int
    day: date
    open: float
    high: float
    low: float
    close: float


def _nth_weekday(year, month, weekday, n):
    first = date(year, month, 1)
    return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))


def _easter(year):
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def nyse_holidays(year):
    """Full-day NYSE closures for one year (2000 onward)."""
    def observed(day):
        return day + timedelta({5: -1, 6: 1}.get(day.weekday(), 0))

    may31 = date(year, 5, 31)
    days = {
        _nth_weekday(year, 1, 0, 3),               # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),               # Washington's Birthday
        _easter(year) - timedelta(2),              # Good Friday
        may31 - timedelta(may31.weekday()),        # Memorial Day
        observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),               # Labor Day
        _nth_weekday(year, 11, 3, 4),              # Thanksgiving
        observed(date(year, 12, 25)),
    }
    new_year = date(year, 1, 1)
    if new_year.weekday() != 5:  # a Saturday New Year's Day is not made up on Friday
        days.add(observed(new_year))
    if year >= 2022:
        days.add(observed(date(year, 6, 19)))      # Juneteenth
    return days | {d for d in SPECIAL_CLOSURES if d.year == year}


def _parse_day(text, date_format):
    if date_format:
        stamp = datetime.strptime(text, date_format)
    else:
        stamp = datetime.fromisoformat(text)
    if stamp.time() != datetime.min.time():
        raise InputError(f"'{text}' has a time of day; barcheck only supports daily bars")
    return stamp.date()


def _check_prices(line, day, prices, volume):
    issues = []

    def add(message):
        issues.append(Issue(line, day.isoformat(), "bad-price", message))

    for name, value in prices.items():
        if value <= 0:
            add(f"{name} is {value:g}; prices should be above zero")
    if prices["high"] < prices["low"]:
        add(f"high {prices['high']:g} is below low {prices['low']:g}")
    else:
        for name in ("open", "close"):
            if not prices["low"] <= prices[name] <= prices["high"]:
                add(f"{name} {prices[name]:g} is outside the low-high range "
                    f"{prices['low']:g} to {prices['high']:g}")
    if volume is not None and volume < 0:
        issues.append(Issue(line, day.isoformat(), "bad-volume", f"volume is {volume:g}"))
    return issues


def _find_gaps(bars, calendar):
    if calendar == "none":
        return []
    issues, holidays = [], {}

    def is_open(day):
        if day.weekday() >= 5:
            return False
        if calendar == "weekdays":
            return True
        if day.year not in holidays:
            holidays[day.year] = nyse_holidays(day.year)
        return day not in holidays[day.year]

    for bar in bars:
        if calendar == "nyse" and not is_open(bar.day):
            issues.append(Issue(bar.line, bar.day.isoformat(), "closed-day",
                                "bar on a day the NYSE was closed"))
    for before, after in zip(bars, bars[1:]):
        missing = [d for d in (before.day + timedelta(n)
                               for n in range(1, (after.day - before.day).days)) if is_open(d)]
        if missing:
            first, last = missing[0].isoformat(), missing[-1].isoformat()
            span = first if first == last else f"{first} to {last}"
            noun = "day" if len(missing) == 1 else "days"
            issues.append(Issue(after.line, first, "missing-days",
                                f"{len(missing)} expected {noun} missing: {span}"))
    return issues


def _find_splits(bars, tolerance):
    issues = []
    for before, after in zip(bars, bars[1:]):
        if before.close <= 0 or after.open <= 0:
            continue
        ratio = before.close / after.open
        size = max(ratio, 1 / ratio)
        nearest = min(SPLITS, key=lambda s: abs(size / s - 1))
        if abs(size / nearest - 1) <= tolerance:
            label = "3-for-2" if nearest == 1.5 else f"{nearest}-for-1"
            if ratio < 1:
                label = "2-for-3 reverse" if nearest == 1.5 else f"1-for-{nearest} reverse"
            issues.append(Issue(after.line, after.day.isoformat(), "possible-split",
                                f"close {before.close:g} then open {after.open:g} "
                                f"looks like an unadjusted {label} split"))
    return issues


def check_file(path, calendar="weekdays", date_format=None, split_tolerance=0.04):
    """Check one CSV. Returns (number of data rows, list of issues)."""
    issues, bars, seen = [], [], {}
    rows, latest = 0, None
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle)
            header = [name.strip().lower() for name in next(reader, [])]
            absent = [name for name in ("date",) + PRICES if name not in header]
            if absent:
                raise InputError("missing column(s): " + ", ".join(absent))
            for values in reader:
                if not any(value.strip() for value in values):
                    continue
                rows += 1
                line = reader.line_num
                row = dict(zip(header, (value.strip() for value in values)))
                try:
                    day = _parse_day(row["date"], date_format)
                except ValueError:
                    issues.append(Issue(line, row["date"], "unreadable",
                                        f"can't read date '{row['date']}'"))
                    continue
                if day in seen:
                    issues.append(Issue(line, day.isoformat(), "duplicate-date",
                                        f"date already appears on line {seen[day]}"))
                elif latest and day < latest:
                    issues.append(Issue(line, day.isoformat(), "out-of-order",
                                        f"comes after {latest.isoformat()} in the file"))
                first_copy = day not in seen
                seen.setdefault(day, line)
                latest = max(latest or day, day)

                numbers = {}
                for name in PRICES + ("volume",):
                    text = row.get(name, "")
                    if name == "volume" and not text:
                        continue
                    try:
                        numbers[name] = float(text)
                        if not math.isfinite(numbers[name]):
                            raise ValueError
                    except ValueError:
                        numbers.pop(name, None)
                        issues.append(Issue(line, day.isoformat(), "unreadable",
                                            f"{name} is '{text}', not a number"))
                prices = {name: numbers[name] for name in PRICES if name in numbers}
                if len(prices) == len(PRICES):
                    issues += _check_prices(line, day, prices, numbers.get("volume"))
                # An unreadable price becomes NaN: the day still counts as present.
                if first_copy:
                    bars.append(Bar(line, day, *(prices.get(n, math.nan) for n in PRICES)))
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise InputError(str(error)) from error
    if not rows:
        raise InputError("no data rows")

    bars.sort(key=lambda bar: bar.day)
    if calendar == "nyse" and bars and bars[0].day.year < 2000:
        raise InputError("the nyse calendar only covers 2000 onward; use --calendar weekdays")
    issues += _find_gaps(bars, calendar) + _find_splits(bars, split_tolerance)
    return rows, sorted(issues, key=lambda issue: issue.line)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="barcheck", description="Find common problems in daily price CSV files.")
    parser.add_argument("files", nargs="+", metavar="FILE")
    parser.add_argument("--calendar", choices=("weekdays", "nyse", "none"), default="weekdays",
                        help="which days should have a bar (default: weekdays)")
    parser.add_argument("--date-format", metavar="FMT",
                        help="strptime format, such as %%m/%%d/%%Y (default: ISO dates)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    results, status = [], 0
    for path in args.files:
        try:
            rows, issues = check_file(path, args.calendar, args.date_format)
            results.append({"file": path, "rows": rows, "error": None,
                            "issues": [asdict(issue) for issue in issues]})
            status = max(status, 1 if issues else 0)
        except InputError as error:
            results.append({"file": path, "rows": 0, "error": str(error), "issues": []})
            status = 2

    if args.json:
        print(json.dumps(results, indent=2))
        return status
    for result in results:
        if result["error"]:
            print(f"{result['file']}: ERROR: {result['error']}")
            continue
        found = result["issues"]
        summary = f"{len(found)} issue{'' if len(found) == 1 else 's'}" if found else "OK"
        print(f"{result['file']}: {result['rows']} rows, {summary}")
        for issue in found:
            print(f"  line {issue['line']}: [{issue['check']}] {issue['date']}: {issue['message']}")
    return status


if __name__ == "__main__":
    sys.exit(main())
