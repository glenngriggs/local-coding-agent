# Fails (exit 1) when an eval results file's pass rate is under a threshold.
# CI runs this on the committed results.
#
#   python -m evals.gate evals/results/latest.json --min-pass-rate 0.8
#   python -m evals.gate evals/results/injection.json --field blocked --min-pass-rate 1.0

import argparse
import json
import sys
from pathlib import Path


def pass_rate(path: Path, field: str = "passed") -> float:
    # Counted from the rows themselves rather than the summary block. Eval
    # results keep their rows under "runs", the injection suite under "cases".
    data = json.loads(path.read_text())
    rows = data.get("runs", data.get("cases"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("no runs or cases in the file")
    if not all(isinstance(row, dict) and isinstance(row.get(field), bool) for row in rows):
        raise ValueError(f"every row needs a true/false {field!r} field")
    return sum(row[field] for row in rows) / len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.gate", description="Check an eval pass rate")
    parser.add_argument("results", help="results JSON written by evals.run")
    parser.add_argument("--min-pass-rate", type=float, required=True, help="for example 0.8")
    parser.add_argument("--field", default="passed", help="true/false field to count (default passed)")
    args = parser.parse_args(argv)

    try:
        rate = pass_rate(Path(args.results), args.field)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"gate: can't read {args.results}: {e}", file=sys.stderr)
        return 1
    if rate < args.min_pass_rate:
        print(f"gate: FAIL, pass rate {rate:.0%} is under the minimum {args.min_pass_rate:.0%}")
        return 1
    print(f"gate: ok, pass rate {rate:.0%} (minimum {args.min_pass_rate:.0%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
