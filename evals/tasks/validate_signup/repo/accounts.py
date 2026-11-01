from errors import ValidationError  # noqa: F401  (for the validation to use)


def create_user(username: str, age: int) -> dict:
    """Build a new user record."""
    return {"username": username, "age": age, "active": True}
