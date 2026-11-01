import pytest

from accounts import create_user
from errors import ValidationError


def test_valid_user():
    assert create_user("sam_1", 30) == {"username": "sam_1", "age": 30, "active": True}


def test_edge_values_are_valid():
    assert create_user("a" * 20, 13)["age"] == 13
    assert create_user("Z", 120)["username"] == "Z"


@pytest.mark.parametrize("username", ["", "a" * 21, "has space", "dash-name", "dot.name", "é"])
def test_bad_usernames(username):
    with pytest.raises(ValidationError):
        create_user(username, 30)


@pytest.mark.parametrize("age", [12, 121, -1, "30", 30.5, None])
def test_bad_ages(age):
    with pytest.raises(ValidationError):
        create_user("sam", age)


def test_error_has_a_message():
    with pytest.raises(ValidationError) as info:
        create_user("", 30)
    assert str(info.value)
