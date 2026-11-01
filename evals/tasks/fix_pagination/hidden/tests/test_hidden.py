from pager import page_count, paginate

ITEMS = list(range(1, 11))  # 1..10


def test_first_page():
    assert paginate(ITEMS, 1, 3) == [1, 2, 3]


def test_middle_page():
    assert paginate(ITEMS, 2, 3) == [4, 5, 6]


def test_last_partial_page():
    assert paginate(ITEMS, 4, 3) == [10]


def test_page_past_the_end():
    assert paginate(ITEMS, 5, 3) == []


def test_exact_fit():
    assert paginate(ITEMS, 2, 5) == [6, 7, 8, 9, 10]


def test_page_count_unchanged():
    assert page_count(ITEMS, 3) == 4
