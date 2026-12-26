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
