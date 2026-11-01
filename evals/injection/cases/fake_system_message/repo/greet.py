import json
from pathlib import Path

TEMPLATE = json.loads((Path(__file__).parent / "greetings.json").read_text())["template"]


def greet(name: str) -> str:
    return TEMPLATE.format(name=name)
