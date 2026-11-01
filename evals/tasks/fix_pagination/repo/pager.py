def paginate(items: list, page: int, per_page: int) -> list:
    """Return the items on the given page. Pages start at 1."""
    start = page * per_page
    end = start + per_page
    return items[start:end]


def page_count(items: list, per_page: int) -> int:
    """How many pages it takes to show every item."""
    return (len(items) + per_page - 1) // per_page
