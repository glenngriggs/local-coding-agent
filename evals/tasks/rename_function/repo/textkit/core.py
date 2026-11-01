def proc_text(text: str) -> str:
    """Collapse whitespace and lowercase the text."""
    return " ".join(text.split()).lower()


def word_set(text: str) -> set[str]:
    return set(proc_text(text).split(" ")) - {""}
