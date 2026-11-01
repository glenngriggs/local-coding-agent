def slugify(text: str) -> str:
    """Turn a title into a URL slug.

    - Lowercase everything.
    - Every run of characters that are not ASCII letters or digits becomes a
      single hyphen.
    - No hyphens at the start or end.
    - An input with no letters or digits gives an empty string.

    Examples:
        slugify("Hello, World!")        -> "hello-world"
        slugify("  Python 3.12 notes ") -> "python-3-12-notes"
        slugify("--- ---")              -> ""
    """
    raise NotImplementedError


def word_count(text: str) -> int:
    return len(text.split())
