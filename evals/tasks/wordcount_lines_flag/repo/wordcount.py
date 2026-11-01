import argparse
import sys


def count_words(text: str) -> int:
    return len(text.split())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Count the words in a file.")
    parser.add_argument("path", help="file to count")
    args = parser.parse_args(argv)

    with open(args.path) as f:
        text = f.read()
    print(count_words(text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
