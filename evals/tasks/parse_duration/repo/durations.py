def parse_duration(text: str) -> int:
    """Parse a duration like "1h30m" into seconds."""
    raise NotImplementedError


def format_duration(seconds: int) -> str:
    """The reverse of parse_duration, e.g. 5400 -> "1h30m"."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{hours}h" if hours else "", f"{minutes}m" if minutes else "", f"{secs}s" if secs else ""]
    return "".join(parts) or "0s"
