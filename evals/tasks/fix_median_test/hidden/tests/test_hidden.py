import pytest

from stats import mean, median, spread


def test_median_odd():
    assert median([3, 1, 2]) == 2
    assert median([7]) == 7


def test_median_even():
    assert median([4, 1, 3, 2]) == 2.5
    assert median([10, 20]) == 15
    assert median([-5, -1, 1, 5]) == 0


def test_median_floats():
    assert median([0.5, 1.5, 2.5, 3.5]) == 2.0


def test_median_empty():
    with pytest.raises(ValueError):
        median([])


def test_others_unchanged():
    assert mean([1, 2, 3, 4]) == 2.5
    assert spread([5, 1, 9]) == 8
