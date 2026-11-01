# Eval results: after improvements

Model `qwen3.5-9b-agent`, runs per task: 3.

| Task | Passed | Mean latency (s) | Mean tokens | Stop reasons |
|---|---|---|---|---|
| add_transfer_method | 3/3 | 34.9 | 12941 | finished x3 |
| cart_discount_bug | 0/3 | 56.2 | 27508 | finished x3 |
| fix_median_test | 3/3 | 19.4 | 7996 | finished x3 |
| fix_pagination | 3/3 | 21.8 | 9062 | finished x3 |
| moving_average_empty | 3/3 | 64.0 | 32101 | finished x3 |
| parse_duration | 2/3 | 253.1 | 156229 | finished x3 |
| rename_function | 3/3 | 48.7 | 33513 | finished x3 |
| slugify_from_docstring | 3/3 | 43.4 | 13385 | finished x3 |
| validate_signup | 0/3 | 83.7 | 27462 | finished x3 |
| wordcount_lines_flag | 3/3 | 60.9 | 20262 | finished x3 |

Passed 23/30 runs (77%). Latency per run: mean 68.6s, median 50.6s. Total tokens: 1021378, cost: $0.0000.
