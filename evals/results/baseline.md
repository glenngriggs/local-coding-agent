# Eval results: baseline

Model `qwen3.5-9b-agent`, runs per task: 3.

| Task | Passed | Mean latency (s) | Mean tokens | Stop reasons |
|---|---|---|---|---|
| add_transfer_method | 3/3 | 12.6 | 5213 | finished x3 |
| cart_discount_bug | 1/3 | 41.9 | 20834 | finished x3 |
| fix_median_test | 3/3 | 20.2 | 7639 | finished x3 |
| fix_pagination | 3/3 | 18.1 | 6865 | finished x3 |
| moving_average_empty | 3/3 | 32.6 | 19436 | too_many_errors x2, finished x1 |
| parse_duration | 1/3 | 117.7 | 47933 | repeated_call x1, too_many_errors x2 |
| rename_function | 3/3 | 48.3 | 21913 | finished x3 |
| slugify_from_docstring | 3/3 | 46.1 | 17790 | too_many_errors x1, finished x2 |
| validate_signup | 0/3 | 75.7 | 37625 | finished x3 |
| wordcount_lines_flag | 3/3 | 34.3 | 16930 | too_many_errors x2, finished x1 |

Passed 23/30 runs (77%). Latency per run: mean 44.7s, median 38.1s. Total tokens: 606535, cost: $0.0000.
