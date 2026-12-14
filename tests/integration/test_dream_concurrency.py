"""Two dreams of one user at once (a CLI run beside the worker, or two workers) must not
apply the same sessions twice. Scripted model: this tests locking, not quality."""

import threading
from uuid import UUID

import psycopg
import pytest
from pydantic import SecretStr

from somnia.config import DreamPolicy, ProviderSettings
from somnia.db.client import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.run import dream_user_with_agent
from somnia.memory.inference import SymphonyLlm
from tests.conftest import FIXED_NOW, TestDatabase
from tests.fixtures.dream_fixture import load_fixture, seed
from tests.fixtures.providers import FakeEmbedder
from tests.fixtures.scripted_model import TRANSPORT

pytestmark = pytest.mark.db

POLICY = DreamPolicy(dream_mode="agent")
SETTINGS = ProviderSettings(
    llm_base_url="https://scripted.invalid/v1",
    llm_api_key=SecretStr("scripted"),
    chat_model="scripted",
)


def _dream_concurrently(url: str, user: UUID, runs: int) -> list[str]:
    barrier = threading.Barrier(runs)
    errors: list[str] = []

    def run() -> None:
        try:
            with (
                psycopg.connect(url, autocommit=True) as conn,
                SymphonyLlm(SETTINGS, transport=TRANSPORT) as llm,
            ):
                barrier.wait()
                dream_user_with_agent(
                    conn, DreamAgent(llm, POLICY), FakeEmbedder(), POLICY, FIXED_NOW, user, None
                )
        except Exception as exc:  # surfaced through the assertion below
            errors.append(repr(exc))

    threads = [threading.Thread(target=run) for _ in range(runs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    return errors


def test_concurrent_dreams_of_one_user_apply_each_session_once(
    database: TestDatabase, service_conn: Conn
) -> None:
    seeded = seed(service_conn, load_fixture(), FIXED_NOW)
    user = seeded.users["main"]
    pending = service_conn.execute(
        "select count(distinct session_id) from public.events where user_id = %s and not dreamed",
        (user,),
    ).fetchone()
    assert pending is not None and pending[0] > 0

    assert _dream_concurrently(database.service_url, user, 2) == []

    checkpoints = service_conn.execute(
        "select session_id, count(*) from public.checkpoints where user_id = %s"
        " and source = 'dream' group by 1 order by 1",
        (user,),
    ).fetchall()
    duplicate_memories = service_conn.execute(
        "select content, count(*) from public.memories where user_id = %s"
        " and superseded_by is null and archived_at is null group by 1 having count(*) > 1",
        (user,),
    ).fetchall()
    print(
        "CONCURRENT_DREAMS checkpoints per session:",
        [n for _, n in checkpoints],
        "duplicate active memories:",
        len(duplicate_memories),
    )
    assert len(checkpoints) == pending[0]
    assert all(n == 1 for _, n in checkpoints), checkpoints
    assert duplicate_memories == []
