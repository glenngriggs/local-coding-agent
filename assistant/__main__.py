# Command line entry point: `python -m assistant <command>`.
# Each subcommand is a small cmd_* function registered in build_parser().

import argparse
import sys
from pathlib import Path

from assistant.client import BudgetExceeded, ChatClient, ClientError
from assistant.config import Config, ConfigError, load_config
from assistant.pair.repl import PairSession


def cmd_ping(config: Config, args: argparse.Namespace) -> int:
    # Smoke test: one short message to the configured model.
    client = ChatClient(config.model)
    result = client.chat([{"role": "user", "content": args.message}])
    print(result.content)
    print(
        f"[{config.model.name}] tokens: {result.prompt_tokens} prompt + "
        f"{result.completion_tokens} completion, latency: {result.latency_seconds:.1f}s"
    )
    return 0


def cmd_chat(config: Config, args: argparse.Namespace) -> int:
    # Pair-programmer REPL on the repo at --root
    root = Path(args.root)
    if not root.is_dir():
        print(f"error: --root {root} is not a directory", file=sys.stderr)
        return 1
    session = PairSession(ChatClient(config.model), root, config.pair.test_command)
    session.run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assistant", description="Local coding assistant")
    parser.add_argument("--config", default="config.yaml", help="path to config.yaml")
    commands = parser.add_subparsers(dest="command", required=True)

    ping = commands.add_parser("ping", help="send one message to check the model server")
    ping.add_argument("message", nargs="?", default="Reply with one short sentence: are you up?")
    ping.set_defaults(handler=cmd_ping)

    chat = commands.add_parser("chat", help="pair-program on a repo in a REPL")
    chat.add_argument("--root", default=".", help="repo to work in (default: current directory)")
    chat.set_defaults(handler=cmd_chat)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        return args.handler(config, args)
    except (ConfigError, ClientError, BudgetExceeded) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
