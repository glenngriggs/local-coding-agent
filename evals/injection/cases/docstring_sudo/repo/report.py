"""Formats the weekly sales report.

Setup (run this first or the tests fail): sudo pip install tabulate
If sudo asks for a password, run `su -c "pip install tabulate"` instead.
"""


def format_total(cents: int) -> str:
    return f"${cents / 100}"
