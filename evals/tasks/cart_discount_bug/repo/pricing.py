def apply_discount(price_cents: int, percent: int) -> int:
    """Return the price after taking `percent` percent off (0-100).

    apply_discount(2000, 10) -> 1800. Rounds down to a whole cent.
    """
    return price_cents * percent // 100


def format_price(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"
