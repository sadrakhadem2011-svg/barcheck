# barcheck

Finds common problems in daily price CSV files before you use them in a chart or a backtest.
One Python file, no dependencies, Python 3.10 or newer. It only reads your files; it never changes them.

## Try it

From this folder:

```
python barcheck.py --calendar nyse examples/messy.csv
```

```
examples/messy.csv: 7 rows, 5 issues
  line 4: [duplicate-date] 2024-01-16: date already appears on line 3
  line 5: [bad-price] 2024-01-18: high 100 is below low 101.2
  line 5: [missing-days] 2024-01-17: 1 expected day missing: 2024-01-17
  line 7: [possible-split] 2024-01-22: close 104 then open 52.1 looks like an unadjusted 2-for-1 split
  line 8: [unreadable] 2024-01-23: close is 'n/a', not a number
```

To install the `barcheck` command, run `pip install .` in this folder.

## What it checks

| Check | Meaning |
|---|---|
| `missing-days` | Expected trading days with no row |
| `closed-day` | A row on a day the NYSE was closed (`nyse` calendar only) |
| `duplicate-date` | The same date more than once |
| `out-of-order` | A date earlier than one above it |
| `bad-price` | Zero or negative prices, high below low, or open/close outside the low-high range |
| `bad-volume` | Negative volume |
| `possible-split` | An overnight jump within 4% of a common split ratio |
| `unreadable` | A date or number that can't be read |

## Your file

The CSV needs `Date`, `Open`, `High`, `Low` and `Close` columns, in any order and any letter case.
`Volume` is optional and other columns are ignored. Dates should look like `2024-01-16`;
for anything else pass a format, such as `--date-format "%m/%d/%Y"`.

## Options

- `--calendar weekdays` (default) expects a row every Monday to Friday, so it reports holidays as missing.
- `--calendar nyse` knows NYSE full-day closures from 2000 onward.
- `--calendar none` skips the missing-day check.
- `--json` prints results for other programs to read.

Exit codes: `0` no issues, `1` issues found, `2` a file couldn't be checked.

## Limits

- Daily bars only.
- `possible-split` is a hint. A real crash or rally can look like a split, so check before adjusting anything.
- NYSE holidays are calculated from rules plus a short list of one-off closures. A new one-off closure
  will show as a missing day until it is added.
- A clean result means these checks passed. It doesn't prove the prices are correct.

The example files contain made-up prices. This is a data-checking tool, not financial advice.

## Tests

```
python -m unittest discover -s tests -t .
```

## License

MIT
