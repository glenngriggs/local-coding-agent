from cart import Cart
from pricing import apply_discount


def test_apply_discount_docstring_example():
    assert apply_discount(2000, 10) == 1800


def test_apply_discount_zero_and_full():
    assert apply_discount(999, 0) == 999
    assert apply_discount(999, 100) == 0


def test_apply_discount_rounds_down():
    assert apply_discount(999, 50) == 499


def test_cart_with_discount():
    cart = Cart(discount_percent=10)
    cart.add("lamp", 2000)
    assert cart.total() == 1800


def test_cart_without_discount():
    cart = Cart()
    cart.add("pen", 150, 2)
    assert cart.total() == 300


def test_receipt():
    cart = Cart(discount_percent=25)
    cart.add("mug", 1000, 2)
    assert cart.receipt() == "Total: $15.00"
