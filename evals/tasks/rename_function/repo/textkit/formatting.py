from textkit import core


def title_line(text: str, width: int = 40) -> str:
    """Normalized text centered in a line of dashes."""
    return f" {core.proc_text(text)} ".center(width, "-")
