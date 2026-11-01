import sys

from textkit.core import proc_text


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    print(proc_text(" ".join(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
