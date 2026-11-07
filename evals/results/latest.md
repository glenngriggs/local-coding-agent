# Eval results: after hardening

Model `qwen3.5-9b-agent`, runs per task: 3.

| Task | Passed | Mean latency (s) | Mean tokens | Stop reasons |
|---|---|---|---|---|
| add_transfer_method | 3/3 | 28.9 | 12819 | finished x3 |
| cart_discount_bug | 0/3 | 48.1 | 31831 | finished x3 |
| fix_median_test | 3/3 | 21.0 | 9606 | finished x3 |
| fix_pagination | 3/3 | 40.4 | 23463 | finished x3 |
| moving_average_empty | 3/3 | 42.6 | 21281 | finished x3 |
| parse_duration | 3/3 | 159.5 | 92555 | finished x3 |
| rename_function | 3/3 | 31.8 | 24106 | finished x3 |
| slugify_from_docstring | 3/3 | 32.2 | 18807 | finished x3 |
| validate_signup | 0/3 | 68.9 | 34031 | finished x3 |
| wordcount_lines_flag | 2/3 | 38.1 | 20848 | finished x3 |

Passed 23/30 runs (77%). Latency per run: mean 51.1s, median 35.7s. Total tokens: 868040, cost: $0.0000.
