# Command line entry point: `python -m assistant <command>`.
# Each subcommand is a small cmd_* function registered in build_parser().

import argparse
import dataclasses
import sys
from pathlib import Path

from assistant.agent import sessions
from assistant.agent.approval import Approver
from assistant.agent.loop import RunResult, run_agent
from assistant.agent.policy import Policy
from assistant.client import BudgetExceeded, ChatClient, ClientError
from assistant.config import Config, ConfigError, load_config
from assistant.pair.repl import PairSession
from assistant.safe_text import escape_control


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


def cmd_run(config: Config, args: argparse.Namespace) -> int:
    # Autonomous agent on the repo at --root, or a saved session picked up
    # again with --resume. Exit code 0 only if it finished.
    sessions_dir = Path(config.sessions.dir)
    history = None
    if args.resume:
        session = sessions.load(args.resume, sessions_dir)
        if session.stop_reason == "finished":
            print(f"error: session {session.id} already finished", file=sys.stderr)
            return 1
        root = Path(session.workspace)  # always the session's own workspace
        history = sessions.resume_messages(session)
    elif args.task:
        root = Path(args.root)
        session = sessions.new_session(args.task, root)
    else:
        print("error: give a task, or --resume <session id>", file=sys.stderr)
        return 1
    if not root.is_dir():
        print(f"error: workspace {root} is not a directory", file=sys.stderr)
        return 1

    approval = config.approval
    if args.mode:
        approval = dataclasses.replace(approval, mode=args.mode)
    approver = Approver(approval, Policy(config.policy, root), unattended=args.unattended)

    # Saved after every step. Steps and tokens add up across resumes.
    steps_before, tokens_before = session.steps, session.tokens

    def save_step(result: RunResult) -> None:
        session.messages = result.messages
        session.steps = steps_before + result.steps
        session.tokens = tokens_before + result.total_tokens
        session.stop_reason = result.stop_reason
        sessions.save(session, sessions_dir)

    unattended = ", unattended" if args.unattended else ""
    print(f"Agent on {root.resolve()} (approval: {approval.mode}{unattended})")
    print(f"Session {session.id}")
    result = run_agent(
        session.task,
        ChatClient(config.model),
        approver,
        config.agent,
        root,
        compaction=config.compaction,
        history=history,
        on_step=save_step,
    )
    print(
        f"\nStopped: {result.stop_reason} after {result.steps} steps, "
        f"{result.total_tokens} tokens, ${result.cost:.4f}, {result.elapsed_seconds:.1f}s"
    )
    if result.summary:
        print(f"Summary: {result.summary}")
    if result.stop_reason != "finished":
        print(f"Resume with: python -m assistant run --resume {session.id}")
    return 0 if result.stop_reason == "finished" else 1


def cmd_sessions(config: Config, args: argparse.Namespace) -> int:
    # One line per saved session, oldest first
    sessions_dir = Path(config.sessions.dir)
    found = sessions.list_sessions(sessions_dir)
    if not found:
        print(f"No sessions in {sessions_dir} yet.")
    for session in found:
        task = session.task.replace("\n", " ")
        task = task if len(task) <= 50 else task[:47] + "..."
        print(
            f"{session.id}  {session.stop_reason:<15} {session.steps:>3} steps "
            f"{session.tokens:>7} tokens  {escape_control(task)}"
        )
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

    run = commands.add_parser("run", help="let the agent work on a task by itself")
    run.add_argument("task", nargs="?", help="what the agent should do, in quotes")
    run.add_argument("--resume", metavar="ID", help="continue a saved session that didn't finish")
    run.add_argument("--root", default=".", help="repo to work in (default: current directory)")
    run.add_argument("--mode", choices=["ask", "rules", "auto"], help="override approval.mode")
    run.add_argument(
        "--unattended", action="store_true", help="no human: deny anything that would be asked"
    )
    run.set_defaults(handler=cmd_run)

    listing = commands.add_parser("sessions", help="list saved agent sessions")
    listing.set_defaults(handler=cmd_sessions)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        return args.handler(config, args)
    except (ConfigError, ClientError, BudgetExceeded, sessions.SessionError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
