"""`somnia-agent` entry point."""

import argparse
import getpass
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx
from pydantic import ValidationError

from somnia_agent.api import SomniaClient, make_http
from somnia_agent.config import DEFAULT_API_URL, AgentConfig, detect, load_config, save_config
from somnia_agent.context_format import render_context
from somnia_agent.events import Harness
from somnia_agent.hooks import (
    hosted_by_another_harness,
    run_compact_context,
    run_context,
    run_ingest,
)
from somnia_agent.memory_commands import (
    MEMORY_SCOPES,
    MEMORY_TYPES,
    compact_context,
    forget,
    recall_failure,
    remember,
)
from somnia_agent.rules import import_markdown, parse_markdown, render_rules
from somnia_agent.setup_harness import setup_harness
from somnia_agent.uploader import run_flush
from somnia_agent.verify import verify

DEFAULT_HOOK_TIMEOUT = 1.5
DEFAULT_CONTEXT_TIMEOUT = 2.0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="somnia-agent")
    commands = parser.add_subparsers(dest="command", required=True)
    harnesses = [h.value for h in Harness]

    ingest = commands.add_parser("ingest", help="spool a hook payload from stdin; never blocks")
    ingest.add_argument("--harness", choices=harnesses, required=True)
    ingest.add_argument("--timeout", type=float, default=DEFAULT_HOOK_TIMEOUT)

    checkpoint = commands.add_parser("checkpoint", help="spool a hook and queue a checkpoint")
    checkpoint.add_argument("--harness", choices=harnesses, required=True)
    checkpoint.add_argument("--timeout", type=float, default=DEFAULT_HOOK_TIMEOUT)
    checkpoint.add_argument("--reason", default=None)

    context = commands.add_parser("context", help="print session context for a hook")
    context.add_argument("--harness", choices=harnesses, required=True)
    context.add_argument("--timeout", type=float, default=DEFAULT_CONTEXT_TIMEOUT)
    context.add_argument("--token-budget", type=int, default=1500)
    context.add_argument("-k", type=int, default=8)

    login = commands.add_parser("login", help="store a per-device token (0600)")
    login.add_argument("--api-url", default=DEFAULT_API_URL)
    login.add_argument("--token", default=None, help="omit to be prompted")
    login.add_argument("--no-verify", action="store_true")

    resume = commands.add_parser("resume", help="read the saved handoff for this checkout")
    resume.add_argument("--cwd", type=Path, default=Path.cwd())

    commands.add_parser("flush", help="upload spooled events now")

    remember = commands.add_parser("remember", help="store a memory for this repo")
    remember.add_argument("text")
    remember.add_argument("--type", default="fact", choices=MEMORY_TYPES)
    remember.add_argument("--scope", default="repo", choices=MEMORY_SCOPES)
    remember.add_argument("--file", action="append", default=[], dest="files")
    remember.add_argument("--pin", action="store_true")
    remember.add_argument("--ttl-days", type=float, default=None)
    remember.add_argument("--cue", action="append", default=[], dest="cues")
    remember.add_argument("--avoid-when", action="append", default=[], dest="avoid_when")
    remember.add_argument("--on-failure-only", action="store_true")

    compact = commands.add_parser(
        "compact-context",
        help="print compact pinned, branch-scoped, and active-file memories after compaction",
    )
    compact.add_argument("--cwd", type=Path, default=Path.cwd())
    compact.add_argument("--token-budget", type=int, default=1200)
    compact.add_argument("-k", type=int, default=6)
    compact.add_argument("--harness", choices=harnesses, default=None)
    compact.add_argument("--timeout", type=float, default=DEFAULT_CONTEXT_TIMEOUT)

    fallback = commands.add_parser(
        "recall-failure",
        help="retrieve top repair procedure after a test or command failure",
    )
    fallback.add_argument("--error", required=True)
    fallback.add_argument("--file", action="append", default=[], dest="files")
    fallback.add_argument("--branch", default=None)
    fallback.add_argument("--limit", type=int, default=1)
    fallback.add_argument("--cwd", type=Path, default=Path.cwd())

    forget = commands.add_parser("forget", help="archive a memory by id (never deletes)")
    forget.add_argument("memory_id")
    forget.add_argument("--reason", default="")

    verify = commands.add_parser("verify", help="check file-anchored memories against local git")
    verify.add_argument("--cwd", type=Path, default=Path.cwd())
    verify.add_argument("--quiet", action="store_true")

    setup = commands.add_parser("setup", help="write hook and MCP config for one harness")
    setup.add_argument(
        "--harness",
        required=True,
        choices=["claude", "claude-code", "codex", "cursor", "symphony", "grok"],
    )
    setup.add_argument("--project", type=Path, default=Path.cwd())

    export = commands.add_parser("export-rules", help="print profile and pinned conventions")
    export.add_argument("--repo", default=None)

    imp = commands.add_parser("import-markdown", help="import bullet sections as memories")
    imp.add_argument("path", type=Path)
    imp.add_argument("--dry-run", action="store_true")
    commands.add_parser("mcp", help="run the stdio MCP server (needs the [mcp] extra)")
    return parser


def _login(api_url: str, token: str | None, verify: bool) -> int:
    raw = token if token is not None else getpass.getpass("somnia device token (smn_...): ")
    try:
        config = AgentConfig(api_url=api_url, token=raw.strip())
    except ValidationError as error:
        print(f"login failed: {error.errors()[0]['msg']}")
        return 1
    if verify:
        try:
            with make_http(config, 5.0) as http:
                SomniaClient(http).verify()
        except httpx.HTTPError as error:
            print(f"login failed: could not verify token against {config.api_url}: {error}")
            return 1
    path = save_config(config)
    print(f"saved device token for {config.api_url} to {path} (mode 0600)")
    return 0


def _resume(cwd: Path) -> int:
    config = load_config()
    if config is None:
        print("Run somnia-agent login on this device first.", file=sys.stderr)
        return 1
    git = detect(cwd)
    try:
        with make_http(config, timeout_seconds=5) as http:
            context = SomniaClient(http).context(
                git.repo, git.branch, 4000, 10, None, checkpoint_first=True
            )
    except httpx.HTTPError as exc:
        print(f"Could not reach Somnia ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(
        render_context(context, checkpoint_first=True)
        or f"No saved Somnia context for {git.repo}@{git.branch}."
    )
    return 0


def _verify(cwd: Path, quiet: bool) -> int:
    config = load_config()
    if config is None:
        if not quiet:
            print("Run somnia-agent login on this device first.", file=sys.stderr)
        return 1
    try:
        summary = verify(config, cwd)
    except httpx.HTTPError as exc:
        if not quiet:
            print(f"Could not reach Somnia ({type(exc).__name__}).", file=sys.stderr)
        return 1
    if not quiet:
        print(
            f"checked {summary.checked}: {summary.verified} verified, {summary.stale} stale"
            + (f", {summary.not_found} not found" if summary.not_found else "")
        )
    return 0


def _export_rules(repo: str | None) -> int:
    config = load_config()
    if config is None:
        print("Run somnia-agent login on this device first.", file=sys.stderr)
        return 1
    try:
        with make_http(config, 10.0) as http:
            print(render_rules(http, repo or detect(Path.cwd()).repo), end="")
    except httpx.HTTPError as exc:
        print(f"Could not reach Somnia ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


def _import_markdown(path: Path, dry_run: bool) -> int:
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 1
    memories = parse_markdown(path.read_text(encoding="utf-8"))
    if dry_run:
        for memory in memories:
            print(f"{memory.type}: {memory.content}")
        print(f"{len(memories)} memories would be imported")
        return 0
    config = load_config()
    if config is None:
        print("Run somnia-agent login on this device first.", file=sys.stderr)
        return 1
    git = detect(Path.cwd())
    try:
        with make_http(config, 10.0) as http:
            written = import_markdown(http, path, git.repo, git.branch, git.ref)
    except httpx.HTTPError as exc:
        print(f"Could not import ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(f"imported {written} memories")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command: str = args.command
    if command in {"ingest", "checkpoint", "context"}:
        harness = Harness(args.harness)
        if hosted_by_another_harness(harness):
            return 0
        if command == "context":
            return run_context(harness, args.timeout, args.token_budget, args.k)
        return run_ingest(
            harness,
            args.timeout,
            force_checkpoint=command == "checkpoint",
            reason=args.reason if command == "checkpoint" else None,
        )
    if command == "login":
        return _login(args.api_url, args.token, verify=not args.no_verify)
    if command == "resume":
        return _resume(args.cwd)
    if command == "flush":
        return run_flush()
    if command == "compact-context":
        if args.harness is not None:
            harness = Harness(args.harness)
            if hosted_by_another_harness(harness):
                return 0
            return run_compact_context(harness, args.timeout, args.token_budget, args.k)
        try:
            rendered = compact_context(
                args.cwd, args.token_budget, args.k, timeout_seconds=args.timeout
            )
        except httpx.HTTPError:
            return 0
        if rendered:
            print(rendered)
        return 0
    if command == "recall-failure":
        print(recall_failure(args.error, args.files, args.branch, args.limit, args.cwd))
        return 0
    if command == "remember":
        message = remember(
            args.text,
            args.type,
            args.scope,
            args.pin,
            args.files,
            args.ttl_days,
            cues=args.cues,
            avoid_when=args.avoid_when,
            on_failure_only=args.on_failure_only,
        )
        print(message)
        return 0 if message.startswith("remembered ") else 1
    if command == "forget":
        message = forget(args.memory_id, args.reason)
        print(message)
        return 0 if message.startswith("forgot ") else 1
    if command == "verify":
        return _verify(args.cwd, args.quiet)
    if command == "setup":
        name, changed = setup_harness(args.harness, Path.home(), args.project)
        if name == "symphony":
            print("Symphony loads the somnia addon from plugins/symphony; no hook file to write.")
        elif changed:
            print(f"updated {name}: " + ", ".join(changed))
        else:
            print(f"{name} is already set up")
        return 0
    if command == "export-rules":
        return _export_rules(args.repo)
    if command == "import-markdown":
        return _import_markdown(args.path, args.dry_run)
    from somnia_agent.mcp_server import run_mcp

    return run_mcp()
