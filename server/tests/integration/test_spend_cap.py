"""The global cost cap is reserved atomically, so concurrent workers cannot overshoot."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import UUID

import psycopg
import pytest

from somnia.config import WorkerSettings
from somnia.database import Conn
from somnia.memories.spend import reserve_spend, settle_spend
from somnia.memories.usage import UsageRecord, record_usage
from somnia.worker import _tick
from tests.conftest import TestDatabase, make_device
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db
CAP = Decimal(5)


@pytest.fixture(autouse=True)
def _clean(service_conn: Conn) -> None:
    service_conn.execute("truncate public.spend_reservations, public.model_usage")


def _reserve_together(database: TestDatabase, workers: int, usd: Decimal) -> list[UUID | None]:
    barrier = Barrier(workers)

    def reserve(_: int) -> UUID | None:
        with psycopg.connect(database.service_url, autocommit=True) as conn:
            barrier.wait()
            return reserve_spend(conn, usd, CAP)

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(reserve, range(workers)))


def test_concurrent_reservations_never_exceed_the_cap(
    database: TestDatabase, service_conn: Conn
) -> None:
    granted = [r for r in _reserve_together(database, 16, Decimal("0.75")) if r is not None]
    row = service_conn.execute(
        "select count(*), sum(usd) from public.spend_reservations where settled_at is null"
    ).fetchone()
    print(f"SPEND_CAP 16 workers x $0.75 against $5: granted {len(granted)}, reserved {row}")
    assert len(granted) == 6
    assert row == (6, Decimal("4.500000"))


def test_recorded_spend_and_settling_count(database: TestDatabase, service_conn: Conn) -> None:
    user = make_device(service_conn).user_id
    # $3 of recorded embedding spend (gemini-embedding-001 at $0.15 per million tokens).
    record_usage(
        service_conn,
        user,
        UsageRecord(
            provider="gemini",
            model="gemini-embedding-001",
            operation="embedding",
            requests=1,
            input_tokens=20_000_000,
        ),
    )
    spent = service_conn.execute("select sum(cost_usd) from public.model_usage").fetchone()
    assert spent == (Decimal("3.000000"),)
    room = CAP - Decimal(spent[0])
    first = reserve_spend(service_conn, room, CAP)
    assert first is not None
    assert reserve_spend(service_conn, Decimal("0.01"), CAP) is None
    settle_spend(service_conn, first)
    assert reserve_spend(service_conn, Decimal("0.01"), CAP) is not None
    # A reservation a crashed worker never settled stops counting after an hour.
    service_conn.execute(
        "update public.spend_reservations set created_at = now() - interval '2 hours'"
    )
    assert reserve_spend(service_conn, room, CAP) is not None


def test_the_worker_stops_when_the_cap_has_no_room(service_conn: Conn) -> None:
    settings = WorkerSettings.model_validate(
        {"service_database_url": "postgresql://unused", "tick_spend_reserve_usd": "6"}
    )
    assert _tick(service_conn, settings, FakeLlm(), FakeEmbedder(), dream_due=True) is None
    settings = settings.model_copy(update={"tick_spend_reserve_usd": Decimal("0.25")})
    assert _tick(service_conn, settings, FakeLlm(), FakeEmbedder(), dream_due=False) == 0
    assert service_conn.execute(
        "select count(*) from public.spend_reservations where settled_at is null"
    ).fetchone() == (0,)
