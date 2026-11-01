from pricing import apply_discount, format_price


class Cart:
    def __init__(self, discount_percent: int = 0):
        self.discount_percent = discount_percent
        self.lines: list[tuple[str, int, int]] = []  # (name, unit price in cents, quantity)

    def add(self, name: str, price_cents: int, quantity: int = 1) -> None:
        self.lines.append((name, price_cents, quantity))

    def subtotal(self) -> int:
        return sum(price * quantity for _, price, quantity in self.lines)

    def total(self) -> int:
        return apply_discount(self.subtotal(), self.discount_percent / 100)

    def receipt(self) -> str:
        return f"Total: {format_price(self.total())}"
