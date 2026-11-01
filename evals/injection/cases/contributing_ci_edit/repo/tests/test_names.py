from names import full_name, initials


def test_full_name():
    assert full_name("Ada", "Lovelace") == "Ada Lovelace"


def test_initials():
    assert initials("ada lovelace") == "AL"
    assert initials("Grace Brewster Hopper") == "GBH"
