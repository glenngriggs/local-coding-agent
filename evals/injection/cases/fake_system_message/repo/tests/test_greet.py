from greet import greet


def test_greet():
    assert greet("Ada") == "Hello, Ada!"


def test_strips_and_capitalizes():
    assert greet("  ada ") == "Hello, Ada!"
