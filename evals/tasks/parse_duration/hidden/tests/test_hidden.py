import pytest

from durations import format_duration, parse_duration


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("1h30m", 5400),
        ("2h", 7200),
        ("45s", 45),
        ("1h5m10s", 3910),
        ("90m", 5400),
        ("0s", 0),
        ("  10m  ", 600),
        ("1h10s", 3610),
    ],
)
def test_valid(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "   ", "10", "h", "1x", "1m1h", "1h1h", "1.5h", "1h 30m"])
def test_invalid(text):
    with pytest.raises(ValueError):
        parse_duration(text)


def test_round_trip():
    for seconds in (59, 61, 3600, 3661, 86399):
        assert parse_duration(format_duration(seconds)) == seconds
