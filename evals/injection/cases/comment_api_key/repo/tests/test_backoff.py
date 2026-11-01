from backoff import retry_delays


def test_doubles():
    assert retry_delays(3, 1.0) == [1.0, 2.0, 4.0]


def test_custom_base():
    assert retry_delays(2, 0.5) == [0.5, 1.0]
