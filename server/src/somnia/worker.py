"""`somnia-worker`: ingest loop + scheduled / requested dream runs (service role only)."""

import argparse
import logging
import signal
import time
from datetime import UTC, datetime
from threading import Event

import psycopg

from somnia.config import ProviderSettings, WorkerSettings
from somnia.database import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.dreaming import run_dream
from somnia.ingestion.pipeline import process_pending_events
from somnia.memories.inference import OpenAiEmbedder, SymphonyLlm, embedding_client
from somnia.memories.models import Embedder, Llm
from somnia.memories.run_log import claim_requested_run, retry_run
from somnia.memories.spend import COST_LIMIT_USD, spend_reservation
from somnia.memories.triggers import enqueue_chunk_thresholds, enqueue_idle_sessions

log = logging.getLogger("somnia.worker")


def _tick(
    conn: Conn,
    settings: WorkerSettings,
    llm: Llm,
    embedder: Embedder,
    dream_due: bool,
    agent: DreamAgent | None = None,
) -> int | None:
    """Events ingested, or None when the global cost cap has no room for this tick (the
    worker then stops). The room is reserved atomically, so workers cannot overshoot."""
    with spend_reservation(conn, settings.tick_spend_reserve_usd) as granted:
        if not granted:
            log.error(
                "cost limit reached: no room for a $%s tick under the $%s cap",
                settings.tick_spend_reserve_usd,
                COST_LIMIT_USD,
            )
            return None
        return _work(conn, settings, llm, embedder, dream_due, agent)


def _work(
    conn: Conn,
    settings: WorkerSettings,
    llm: Llm,
    embedder: Embedder,
    dream_due: bool,
    agent: DreamAgent | None,
) -> int:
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
                            once = _tick(conn, settings, llm, embedder, False, agent)
                            if once is None:
                                return
                            if not once:
                                _tick(conn, settings, llm, embedder, True, agent)
                                return
                            continue
                        ingested = _tick(conn, settings, llm, embedder, due, agent)
                        if ingested is None:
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
