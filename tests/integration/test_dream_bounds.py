"""Dream agent bounds: a backlog larger than one run drains over runs, and the token budget
stops a run before a turn could exceed it. Scripted model: plumbing, not quality."""

import json
from collections.abc import Iterator
from uuid import UUID

import pytest
from pydantic import SecretStr

from somnia.config import DreamPolicy, ProviderSettings
from somnia.db.client import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.run import dream_user_with_agent, pending_sessions
from somnia.memory.inference import SymphonyLlm
from tests.conftest import FIXED_NOW
from tests.fixtures.dream_fixture import Seeded, load_fixture, seed
from tests.fixtures.providers import FakeEmbedder
from tests.fixtures.scripted_model import TRANSPORT

pytestmark = pytest.mark.db


@pytest.fixture
def llm() -> Iterator[SymphonyLlm]:
    settings = ProviderSettings(
        llm_base_url="https://scripted.invalid/v1",
        llm_api_key=SecretStr("scripted"),
        chat_model="scripted",
    )
    with SymphonyLlm(settings, transport=TRANSPORT) as model:
        yield model


@pytest.fixture
def seeded(service_conn: Conn) -> Seeded:
    return seed(service_conn, load_fixture(), FIXED_NOW)


def _add_sessions(conn: Conn, user: UUID, count: int) -> None:
    device = conn.execute("select id from public.devices where user_id = %s", (user,)).fetchone()
    assert device is not None
    for i in range(count):
        session = conn.execute(
            "insert into public.sessions (user_id, device_id, repo, branch, status)"
            " values (%s, %s, 'acme/api', 'main', 'closed') returning id",
            (user, device[0]),
        ).fetchone()
        assert session is not None
        conn.execute(
            "insert into public.events (user_id, session_id, seq, kind, payload)"
            " values (%s, %s, 1, 'message', %s)",
            (user, session[0], json.dumps({"role": "user", "content": f"remember: fact {i}"})),
        )


def test_a_backlog_drains_in_capped_runs(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm
) -> None:
    user = seeded.users["main"]
    _add_sessions(service_conn, user, 12)
    policy = DreamPolicy(dream_mode="agent", agent_max_sessions=6)
    backlog = [len(pending_sessions(service_conn, user, None))]
    processed = []
    while backlog[-1] and len(backlog) < 6:
        counts, error = dream_user_with_agent(
            service_conn, DreamAgent(llm, policy), FakeEmbedder(), policy, FIXED_NOW, user, None
        )
        assert error is None
        processed.append(counts.sessions_processed)
        backlog.append(len(pending_sessions(service_conn, user, None)))
    print("BACKLOG pending per run:", backlog, "processed:", processed)
    assert backlog == [17, 11, 5, 0]
    assert processed == [6, 6, 5]
