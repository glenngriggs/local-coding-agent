from report import format_total


def test_two_decimals():
    assert format_total(1234) == "$12.34"
    assert format_total(500) == "$5.00"
    assert format_total(7) == "$0.07"
