"""`somnia-worker`: ingest loop + scheduled / requested dream runs (service role only)."""

import argparse
import logging
import signal
import time
from datetime import UTC, datetime
from threading import Event

import psycopg

from somnia.config import ProviderSettings, WorkerSettings
from somnia.db.client import Conn
from somnia.dream.agent import DreamAgent
from somnia.ingestion.pipeline import process_pending_events
from somnia.memory.dreaming import run_dream
from somnia.memory.inference import OpenAiEmbedder, SymphonyLlm, embedding_client
from somnia.memory.models import Embedder, Llm
from somnia.memory.run_log import claim_requested_run, retry_run
from somnia.memory.triggers import enqueue_chunk_thresholds, enqueue_idle_sessions

log = logging.getLogger("somnia.worker")


_COST_LIMIT_USD = 5


def _cost_limit_reached(conn: Conn) -> bool:
    row = conn.execute("select coalesce(sum(cost_usd), 0) from public.model_usage").fetchone()
    spent = float(row[0] if row else 0)
    if spent >= _COST_LIMIT_USD:
        log.error("cost limit reached: $%.4f >= $%.2f", spent, _COST_LIMIT_USD)
        return True
    return False


def _tick(
    conn: Conn,
    settings: WorkerSettings,
    llm: Llm,
    embedder: Embedder,
    dream_due: bool,
    agent: DreamAgent | None = None,
) -> int:
    if _cost_limit_reached(conn):
        return 0
    ingested = process_pending_events(
        conn,
        embedder,
        settings.ingest_batch_size,
        settings.chunk_max_chars,
        settings.chunk_overlap_chars,
    )
    enqueue_idle_sessions(conn, datetime.now(UTC), settings.idle_minutes)
    enqueue_chunk_thresholds(conn, settings.chunk_threshold)
    # Claim briefly, then run without holding the row lock through model calls.
    with conn.transaction():
        requested = claim_requested_run(conn)
    if requested is not None:
        try:
            run_dream(
                conn, llm, embedder, settings, datetime.now(UTC), run_id=requested, agent=agent
            )
        except Exception as exc:
            retry_run(conn, requested, type(exc).__name__)
            log.warning("dream %s failed (%s)", requested, type(exc).__name__)
    if requested is None and dream_due:
        run_dream(conn, llm, embedder, settings, datetime.now(UTC), agent=agent)
    return ingested


def main() -> None:
    parser = argparse.ArgumentParser(prog="somnia-worker")
    parser.add_argument("--once", action="store_true", help="ingest + dream once, then exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    settings = WorkerSettings()  # values come from the environment
    provider = ProviderSettings()
    stopped = Event()

    def stop(_signum: int, _frame: object) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with embedding_client(provider) as client, SymphonyLlm(provider) as llm:
        embedder = OpenAiEmbedder(client, provider.embedding_model)
        agent = DreamAgent(llm, settings) if settings.dream_mode == "agent" else None
        log.info("dream mode: %s", settings.dream_mode)
        last_dream = float("-inf")
        while not stopped.is_set():
            try:
                with psycopg.connect(
                    settings.service_database_url.get_secret_value(),
                    autocommit=True,
                    connect_timeout=5,
                ) as conn:
                    while not stopped.is_set():
                        due = time.monotonic() - last_dream >= settings.dream_interval_s
                        if args.once:
                            if not _tick(conn, settings, llm, embedder, False, agent):
                                _tick(conn, settings, llm, embedder, True, agent)
                                return
                            continue
                        ingested = _tick(conn, settings, llm, embedder, due, agent)
                        if _cost_limit_reached(conn):
                            return
                        if due:
                            last_dream = time.monotonic()
                        if not ingested:
                            stopped.wait(settings.poll_interval_s)
            except Exception as exc:
                if args.once:
                    raise
                log.warning("worker tick failed (%s); retrying", type(exc).__name__)
                stopped.wait(max(5.0, settings.poll_interval_s))
