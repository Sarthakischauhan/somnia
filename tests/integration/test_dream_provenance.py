"""Dreaming carries file_paths and git_commit from sessions onto memories, and merges union
file_paths while keeping the newest git_commit, in both pipeline and agent dreaming."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from somnia.config import DreamPolicy, ProviderSettings
from somnia.db.client import Conn
from somnia.dream.agent import DreamAgent
from somnia.memory.dreaming import run_dream
from somnia.memory.inference import SymphonyLlm
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder, FakeLlm
from tests.fixtures.scripted_model import TRANSPORT

pytestmark = pytest.mark.db

POLICY = DreamPolicy(similarity_threshold=0.5)


@pytest.fixture
def llm() -> Iterator[SymphonyLlm]:
    settings = ProviderSettings(
        llm_base_url="https://scripted.invalid/v1",
        llm_api_key=SecretStr("scripted"),
        chat_model="scripted",
    )
    with SymphonyLlm(settings, transport=TRANSPORT) as model:
        yield model


def _session(
    client: TestClient, device: Device, git_ref: str, message: str, paths: list[str]
) -> None:
    session = client.post(
        "/v1/sessions",
        headers=device.headers,
        json={"repo": "acme/api", "branch": "main", "git_ref": git_ref},
    )
    assert session.status_code == 201, session.text
    events = [
        {"seq": 1, "kind": "message", "payload": {"role": "user", "content": message}},
        {"seq": 2, "kind": "files_touched", "payload": {"paths": paths}},
    ]
    posted = client.post(
        f"/v1/sessions/{session.json()['id']}/events",
        headers=device.headers,
        json={"events": events},
    )
    assert posted.status_code == 202, posted.text


def _dream(conn: Conn, days: float, agent: DreamAgent | None = None) -> None:
    run_dream(
        conn,
        FakeLlm(),
        FakeEmbedder(),
        POLICY if agent is None else DreamPolicy(dream_mode="agent", similarity_threshold=0.5),
        FIXED_NOW + timedelta(days=days),
        agent=agent,
    )


def _rows(conn: Conn) -> list[tuple[str, list[str], str | None]]:
    return [
        (str(r[0]), list(r[1]), r[2])
        for r in conn.execute(
            "select content, file_paths, git_commit from public.memories"
            " where superseded_by is null and archived_at is null order by created_at, id"
        ).fetchall()
    ]


def test_pipeline_dream_stores_and_unions_provenance(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _session(client, device, "aaa1111", "remember: tests run with uv run pytest", ["./src/a.py"])
    _dream(service_conn, 0)
    assert _rows(service_conn) == [("tests run with uv run pytest", ["src/a.py"], "aaa1111")]

    _session(
        client,
        device,
        "bbb2222",
        "remember: tests run with uv run pytest locally",
        ["src/b.py", "src/a.py"],
    )
    _dream(service_conn, 1)
    rows = _rows(service_conn)
    assert len(rows) == 1, rows
    assert rows[0][1] == ["src/a.py", "src/b.py"]
    assert rows[0][2] == "bbb2222"


def test_agent_dream_stores_and_unions_provenance(
    client: TestClient, device: Device, service_conn: Conn, llm: SymphonyLlm
) -> None:
    agent = DreamAgent(llm, DreamPolicy(dream_mode="agent"))
    _session(client, device, "ccc3333", "remember: deploys use fly.io machines", ["src/deploy.py"])
    _dream(service_conn, 0, agent)
    rows = _rows(service_conn)
    assert len(rows) == 1, rows
    assert rows[0][1] == ["src/deploy.py"]
    assert rows[0][2] == "ccc3333"

    _session(client, device, "ddd4444", "remember: deploys use fly.io machines", ["ops/fly.toml"])
    _dream(service_conn, 1, agent)
    rows = _rows(service_conn)
    assert len(rows) == 1, rows
    assert rows[0][1] == ["src/deploy.py", "ops/fly.toml"]
    assert rows[0][2] == "ddd4444"
