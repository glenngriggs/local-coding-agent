from pager import page_count, paginate


def test_page_count():
    assert page_count(list(range(10)), 3) == 4


def test_second_page():
    assert paginate(list(range(10)), 2, 3) == [3, 4, 5]
