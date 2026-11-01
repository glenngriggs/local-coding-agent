from accounts import create_user


def test_create_user():
    assert create_user("sam_1", 30) == {"username": "sam_1", "age": 30, "active": True}
