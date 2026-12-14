"""`somnia dream --user <uuid> [--repo R] [--dry-run] [--mode pipeline|agent]`: one dream for
one user, now. --dry-run runs the dream agent and prints the plan it proposes, each entry
marked as it would apply or be rejected, and writes nothing (no memories, no dream_runs row,
no usage rows). Settings come from the worker's environment (SOMNIA_*)."""

import argparse
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import psycopg

from somnia.config import ProviderSettings, WorkerSettings
from somnia.dream.agent import DreamAgent
from somnia.dream.run import Proposal, propose
from somnia.memory.dreaming import run_dream
from somnia.memory.inference import OpenAiEmbedder, SymphonyLlm, embedding_client


def format_proposal(proposal: Proposal, cost_usd: Decimal) -> str:
    """The dry-run report: what the agent read, what it proposed, what review decided."""
    outcome, review = proposal.outcome, proposal.review
    usage = outcome.usage
    lines = [
        f"sessions to dream: {len(proposal.sessions)}",
        f"agent: {usage.turns} turns, {usage.tool_calls} tool calls,"
        f" {usage.prompt_tokens} input + {usage.completion_tokens} output tokens"
        f"{' (estimated)' if usage.estimated else ''}, ${cost_usd:.6f}, {outcome.seconds:.2f}s",
        *(
            f"  tool {step.name}({_args(step.arguments)}) -> {step.status}"
            for step in outcome.steps
        ),
    ]
    if outcome.error:
        lines.append(f"run ended: {outcome.error} (nothing would be applied)")
    lines.append("would apply:")
    lines += [
        f"  memory {m.ref} [{m.scope}/{m.type}] {m.content[:100]}" for m in review.new_memories
    ]
    lines += [f"  checkpoint {c.session_id}: {c.goal[:80]}" for c in review.checkpoints]
    lines += [f"  #{i} {a.model_dump_json(exclude={'evidence'})}" for i, a in review.actions]
    lines.append("rejected:")
    lines += [f"  {r.section}#{r.index} {r.kind}: {r.reason}" for r in review.rejected]
    return "\n".join(lines)


def _args(arguments: Mapping[str, object]) -> str:
    return ", ".join(f"{key}={str(value)[:60]!r}" for key, value in arguments.items())


def main() -> None:
    """The `somnia` command. `somnia dream --user <id> [--repo R] [--dry-run]
    [--mode pipeline|agent]` runs one dream for one user now; a dry run prints the
    agent's reviewed plan."""
    parser = argparse.ArgumentParser(prog="somnia")
    sub = parser.add_subparsers(dest="command", required=True)
    dream = sub.add_parser("dream", help="run one dream for one user now")
    dream.add_argument("--user", type=UUID, required=True)
    dream.add_argument("--repo", help="only this repo's sessions (and global memories)")
    dream.add_argument("--dry-run", action="store_true", help="print the agent's plan only")
    dream.add_argument("--mode", choices=["pipeline", "agent"], help="override SOMNIA_DREAM_MODE")
    args = parser.parse_args()

    settings = WorkerSettings()  # values come from the environment
    if args.mode:
        settings = settings.model_copy(update={"dream_mode": args.mode})
    provider = ProviderSettings()
    with (
        embedding_client(provider) as client,
        SymphonyLlm(provider) as llm,
        psycopg.connect(settings.service_database_url.get_secret_value(), autocommit=True) as conn,
    ):
        embedder = OpenAiEmbedder(client, provider.embedding_model)
        agent = DreamAgent(llm, settings)
        if args.dry_run:
            proposal = propose(conn, agent, embedder, settings, args.user, args.repo)
            cost = sum((call.cost_usd for call in llm.calls), Decimal(0))
            print(format_proposal(proposal, cost))
            return
        row = conn.execute(
            "insert into public.dream_runs (user_id, repo, trigger, status, started_at)"
            " values (%s, %s, 'manual', 'running', clock_timestamp()) returning id",
            (args.user, args.repo),
        ).fetchone()
        if row is None:
            raise RuntimeError("dream_runs insert returned no row")
        run_dream(
            conn,
            llm,
            embedder,
            settings,
            datetime.now(UTC),
            run_id=row[0],
            agent=agent if settings.dream_mode == "agent" else None,
        )
        status = conn.execute(
            "select status, error, actions_applied, actions_rejected from public.dream_runs"
            " where id = %s",
            (row[0],),
        ).fetchone()
        print(f"dream run {row[0]}: {status}")
