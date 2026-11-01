# Fails (exit 1) when an eval results file's pass rate is under a threshold.
# CI runs this on the committed results.
#
#   python -m evals.gate evals/results/latest.json --min-pass-rate 0.8

import argparse
import json
import sys
from pathlib import Path


def pass_rate(path: Path) -> float:
    # Counted from the runs themselves rather than the summary block
    runs = json.loads(path.read_text())["runs"]
    if not isinstance(runs, list) or not runs:
        raise ValueError("no runs in the file")
    if not all(isinstance(run, dict) and isinstance(run.get("passed"), bool) for run in runs):
        raise ValueError("every run needs a true/false 'passed' field")
    return sum(run["passed"] for run in runs) / len(runs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.gate", description="Check an eval pass rate")
    parser.add_argument("results", help="results JSON written by evals.run")
    parser.add_argument("--min-pass-rate", type=float, required=True, help="for example 0.8")
    args = parser.parse_args(argv)

    try:
        rate = pass_rate(Path(args.results))
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"gate: can't read {args.results}: {e}", file=sys.stderr)
        return 1
    if rate < args.min_pass_rate:
        print(f"gate: FAIL, pass rate {rate:.0%} is under the minimum {args.min_pass_rate:.0%}")
        return 1
    print(f"gate: ok, pass rate {rate:.0%} (minimum {args.min_pass_rate:.0%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
