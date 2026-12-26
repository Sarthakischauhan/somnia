"""Dream eval: agent vs pipeline on the seeded dream fixture (benchmarks/dream/fixture.json).

Each run gets a fresh migrated database, seeds the fixture, dreams the main user once and
scores merges, flags and promotions against the expected answers (tests/fixtures/
dream_fixture.py), plus wrong-repo and wrong-user merges, model requests, tokens, cost and
wall-clock latency.

--provider scripted (default) uses the scripted model: plumbing numbers, not quality.
--provider real calls the OpenAI API with OPENAI_API_KEY (read from the environment, never
printed) through a spend guard (scripts/spend_guard.py) with a hard cap and a ledger. Real
runs use the offline FakeEmbedder, so no embedding calls are billed.

    SOMNIA_TEST_DATABASE_URL=... uv run python -m scripts.eval_dream --provider real \
        --model gpt-6-luna --runs 1 --modes agent
"""

import argparse
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
import psycopg
from pydantic import SecretStr

from scripts.benchmark_memory import database
from scripts.spend_guard import GuardedTransport, SpendLedger
from somnia.cli import format_proposal
from somnia.config import DreamPolicy, ProviderSettings
from somnia.dream.agent import DreamAgent
from somnia.dream.dreaming import run_dream
from somnia.dream.run import propose
from somnia.memories.inference import SymphonyLlm
from tests.fixtures.dream_fixture import load_fixture, score, seed
from tests.fixtures.providers import FakeEmbedder
from tests.fixtures.scripted_model import TRANSPORT

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _llm(args: argparse.Namespace, transport: httpx.AsyncBaseTransport) -> SymphonyLlm:
    if args.provider == "scripted":
        settings = ProviderSettings(
            llm_base_url="https://scripted.invalid/v1",
            llm_api_key=SecretStr("scripted"),
            chat_model="scripted",
        )
    else:
        settings = ProviderSettings(
            llm_base_url="https://api.openai.com/v1",
            llm_api_key=SecretStr(os.environ["OPENAI_API_KEY"]),
            chat_model=args.model,
        )
    return SymphonyLlm(settings, transport=transport)


def _transport(args: argparse.Namespace, ledger: SpendLedger | None) -> httpx.AsyncBaseTransport:
    if ledger is None:
        return TRANSPORT
    return GuardedTransport(ledger, f"openai:{args.model}", args.max_output_tokens)


def run_once(
    args: argparse.Namespace, mode: str, admin_url: str, ledger: SpendLedger | None
) -> dict[str, object]:
    """One fresh database, one dream of the main user, scored."""
    policy = DreamPolicy(dream_mode="agent" if mode == "agent" else "pipeline")
    fixture = load_fixture()
    transport = _transport(args, ledger)
    run_key = f"{mode}-{uuid4().hex[:8]}"
    if isinstance(transport, GuardedTransport):
        transport.run = run_key
    with (
        database(admin_url) as (service_url, _),
        psycopg.connect(service_url, autocommit=True) as conn,
        _llm(args, transport) as llm,
    ):
        seeded = seed(conn, fixture, NOW)
        user = seeded.users["main"]
        row = conn.execute(
            "insert into public.dream_runs (user_id, trigger, status, started_at)"
            " values (%s, 'manual', 'running', clock_timestamp()) returning id",
            (user,),
        ).fetchone()
        assert row is not None
        agent = DreamAgent(llm, policy) if mode == "agent" else None
        started = perf_counter()
        run_dream(conn, llm, FakeEmbedder(), policy, NOW, run_id=row[0], agent=agent)
        seconds = perf_counter() - started
        monitor = conn.execute(
            "select status, error, agent_turns, agent_tool_calls, agent_tokens, actions_applied,"
            " actions_rejected from public.dream_runs where id = %s",
            (row[0],),
        ).fetchone()
        usage = conn.execute(
            "select coalesce(sum(requests), 0), coalesce(sum(input_tokens), 0),"
            " coalesce(sum(cache_read_tokens), 0), coalesce(sum(output_tokens), 0),"
            " coalesce(sum(reasoning_tokens), 0), coalesce(sum(cost_usd), 0)"
            " from public.model_usage where user_id = %s and operation = 'chat'",
            (user,),
        ).fetchone()
        assert monitor is not None
        assert usage is not None
        result = score(conn, fixture, seeded)
    cost = Decimal(usage[5])
    detail = {
        "requests": str(usage[0]),
        "input_tokens": str(usage[1]),
        "cached_tokens": str(usage[2]),
        "output_tokens": str(usage[3]),
        "reasoning_tokens": str(usage[4]),
    }
    if ledger is not None:
        ledger.settle(run_key, cost, {"mode": mode, **detail})
    return {
        "mode": mode,
        "run": run_key,
        "status": monitor[0],
        "error": monitor[1],
        "agent_turns": monitor[2],
        "agent_tool_calls": monitor[3],
        "agent_tokens": monitor[4],
        "actions_applied": monitor[5],
        "actions_rejected": monitor[6],
        "seconds": round(seconds, 3),
        "cost_usd": str(cost),
        **{k: int(v) for k, v in detail.items()},
        **result.model_dump(),
    }


def dry_run_sample(args: argparse.Namespace, admin_url: str, ledger: SpendLedger | None) -> str:
    """What `somnia dream --dry-run` prints, on the seeded fixture."""
    policy = DreamPolicy(dream_mode="agent")
    transport = _transport(args, ledger)
    run_key = f"dry-run-{uuid4().hex[:8]}"
    if isinstance(transport, GuardedTransport):
        transport.run = run_key
    with (
        database(admin_url) as (service_url, _),
        psycopg.connect(service_url, autocommit=True) as conn,
        _llm(args, transport) as llm,
    ):
        seeded = seed(conn, load_fixture(), NOW)
        proposal = propose(
            conn, DreamAgent(llm, policy), FakeEmbedder(), policy, seeded.users["main"], None
        )
        cost = sum((call.cost_usd for call in llm.calls), Decimal(0))
        if ledger is not None:
            ledger.settle(run_key, cost, {"mode": "dry-run"})
        return format_proposal(proposal, cost)


def main() -> None:
    """Seed the fixture into a throwaway database, dream it with the scripted or real
    model, and print the scores (real runs go through the spend guard)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["scripted", "real"], default="scripted")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--modes", default="agent,pipeline")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--cap-usd", type=Decimal, default=Decimal(5))
    parser.add_argument("--max-output-tokens", type=int, default=6000)
    parser.add_argument("--ledger", type=Path, default=ROOT / "out/real-spend-ledger.jsonl")
    parser.add_argument("--dry-run-sample", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.cap_usd > 5:
        parser.error("the approved cap is $5")
    admin_url = os.environ["SOMNIA_TEST_DATABASE_URL"]
    ledger = SpendLedger(args.ledger, args.cap_usd) if args.provider == "real" else None
    if args.dry_run_sample:
        print(dry_run_sample(args, admin_url, ledger))
        return
    results = [
        run_once(args, mode, admin_url, ledger)
        for _ in range(args.runs)
        for mode in args.modes.split(",")
    ]
    report = {"provider": args.provider, "model": args.model, "runs": results}
    if ledger is not None:
        report["ledger_total_usd"] = str(ledger.total())
    text = json.dumps(report, indent=1)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
