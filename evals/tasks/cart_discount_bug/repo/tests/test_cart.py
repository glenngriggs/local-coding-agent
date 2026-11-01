from cart import Cart


def test_subtotal():
    cart = Cart()
    cart.add("pen", 150, 2)
    cart.add("book", 1200)
    assert cart.subtotal() == 1500
