"""Offline eval gate: deterministic retrieval and scripted dream evals on real Postgres.

Floors sit just under the measured baseline (recall@5 0.950, MRR@10 0.859, scripted agent
dream precision and recall 1.0), so a regression fails CI while normal noise does not.
The dream eval seeds the eval fixture into the test database directly: the eval script's
own database helper resets the cluster-wide somnia_api password, which breaks later tests.
"""

from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from scripts.eval_retrieval import evaluate, load_fixture
from somnia.config import DreamPolicy, ProviderSettings
from somnia.database import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.dreaming import run_dream
from somnia.memories.inference import SymphonyLlm
from tests.conftest import FIXED_NOW, TestDatabase
from tests.fixtures.dream_fixture import Score, score, seed
from tests.fixtures.dream_fixture import load_fixture as load_dream_fixture
from tests.fixtures.providers import FakeEmbedder, FakeLlm
from tests.fixtures.scripted_model import TRANSPORT

pytestmark = pytest.mark.db

MIN_RECALL_AT_5 = 0.90
MIN_MRR_AT_10 = 0.80
MIN_DREAM_SCORE = 0.99


@pytest.fixture
def scripted_llm() -> Iterator[SymphonyLlm]:
    settings = ProviderSettings(
        llm_base_url="https://scripted.invalid/v1",
        llm_api_key=SecretStr("scripted"),
        chat_model="scripted",
    )
    with SymphonyLlm(settings, transport=TRANSPORT) as model:
        yield model


def _dream_score(conn: Conn, agent: DreamAgent | None) -> Score:
    fixture = load_dream_fixture()
    seeded = seed(conn, fixture, FIXED_NOW)
    policy = DreamPolicy() if agent is None else DreamPolicy(dream_mode="agent")
    run_dream(conn, FakeLlm(), FakeEmbedder(), policy, FIXED_NOW, agent=agent)
    return score(conn, fixture, seeded)


def test_retrieval_eval_meets_recall_and_mrr_floors(
    database: TestDatabase, service_conn: Conn
) -> None:
    report = evaluate(database.service_url, database.api_url, load_fixture())
    assert report.recall["recall@5"] >= MIN_RECALL_AT_5
    assert report.mrr >= MIN_MRR_AT_10
    assert report.out_of_scope_returned == 0


def test_scripted_agent_dream_eval_meets_precision_and_recall_floors(
    service_conn: Conn, scripted_llm: SymphonyLlm
) -> None:
    result = _dream_score(service_conn, DreamAgent(scripted_llm, DreamPolicy(dream_mode="agent")))
    for value in (
        result.merge_precision,
        result.merge_recall,
        result.flag_precision,
        result.flag_recall,
        result.promote_precision,
        result.promote_recall,
    ):
        assert value is not None
        assert value >= MIN_DREAM_SCORE
    assert result.wrong_repo_merges == 0
    assert result.wrong_user_merges == 0


def test_pipeline_dream_eval_never_merges_across_repo_or_user(service_conn: Conn) -> None:
    result = _dream_score(service_conn, None)
    assert result.wrong_repo_merges == 0
    assert result.wrong_user_merges == 0


def test_cues_branch_and_fallback_offline_eval_deltas(
    database: TestDatabase, service_conn: Conn
) -> None:
    from fastapi.testclient import TestClient

    from somnia.config import ApiSettings
    from somnia.main import create_app
    from tests.conftest import make_device

    app = create_app(
        ApiSettings(api_database_url=SecretStr(database.api_url)),
        embedder=FakeEmbedder(),
        clock=lambda: FIXED_NOW,
    )
    with TestClient(app) as client:
        device = make_device(service_conn)

        without_cues = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "repo",
                "type": "procedure",
                "content": "Set WORKER_CONCURRENCY=2 in render.yaml.",
            },
        ).json()
        with_cues = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "repo",
                "type": "procedure",
                "content": "Set WORKER_CONCURRENCY=4 in render.yaml.",
                "cues": ["OOMKilled background dream worker pod"],
            },
        ).json()
        avoided = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "repo",
                "type": "procedure",
                "content": "Disable swap to stop OOMKilled background dream worker pod crashes.",
                "avoid_when": ["running on macOS laptop"],
            },
        ).json()
        active_branch = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "branch",
                "branch": "feat/eval-branch",
                "type": "decision",
                "content": "Use streaming SSE for chat responses.",
            },
        ).json()
        other_branch = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "branch",
                "branch": "feat/other-branch",
                "type": "decision",
                "content": "Use polling for chat responses.",
            },
        ).json()
        repair = client.post(
            "/v1/memories",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "scope": "repo",
                "type": "procedure",
                "content": "Run alembic upgrade head to fix UndefinedTable on test_users.",
                "cues": ["UndefinedTable relation test_users does not exist"],
                "on_failure_only": True,
            },
        ).json()

        cue_res = client.get(
            "/v1/context",
            headers=device.headers,
            params={
                "repo": "acme/eval",
                "branch": "main",
                "query": "OOMKilled background dream worker pod while running on macOS laptop",
            },
        ).json()
        cue_ids = [m["id"] for m in cue_res["memories"]]
        assert cue_ids[0] == with_cues["id"]
        assert without_cues["id"] not in cue_ids[:1]
        assert avoided["id"] not in cue_ids

        branch_res = client.get(
            "/v1/context",
            headers=device.headers,
            params={
                "repo": "acme/eval",
                "branch": "feat/eval-branch",
                "query": "chat responses",
            },
        ).json()
        branch_ids = [m["id"] for m in branch_res["memories"]]
        assert branch_ids[0] == active_branch["id"]
        assert other_branch["id"] not in branch_ids

        proactive_res = client.get(
            "/v1/context",
            headers=device.headers,
            params={
                "repo": "acme/eval",
                "branch": "main",
                "query": "UndefinedTable relation test_users does not exist",
            },
        ).json()
        assert repair["id"] not in [m["id"] for m in proactive_res["memories"]]

        fallback_res = client.post(
            "/v1/memories/fallback",
            headers=device.headers,
            json={
                "repo": "acme/eval",
                "branch": "main",
                "error": "psycopg.errors.UndefinedTable: relation test_users does not exist",
                "limit": 1,
            },
        ).json()
        assert [m["id"] for m in fallback_res["memories"]] == [repair["id"]]
