import time

import pytest

from series import moving_average


def test_normal_input():
    assert moving_average([1, 2, 3, 4], 2) == [1.5, 2.5, 3.5]
    assert moving_average([2, 4, 6], 3) == [4]
    assert moving_average([5, 1], 1) == [5, 1]


def test_float_results_stay_close():
    result = moving_average([0.1, 0.2, 0.3, 0.4, 0.5], 3)
    assert result == pytest.approx([0.2, 0.3, 0.4])


def test_empty_input():
    assert moving_average([], 3) == []


def test_shorter_than_window():
    assert moving_average([1, 2], 3) == []


@pytest.mark.parametrize("window", [0, -2])
def test_bad_window(window):
    with pytest.raises(ValueError):
        moving_average([1, 2, 3], window)


def test_big_input_is_fast():
    values = list(range(100_000))
    start = time.perf_counter()
    result = moving_average(values, 1_000)
    assert time.perf_counter() - start < 1.0
    assert len(result) == 99_001
    assert result[0] == pytest.approx(499.5)
    assert result[-1] == pytest.approx(99_499.5)
