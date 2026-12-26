"""The retrieval eval (scripts/eval_retrieval.py) runs hermetically against the test database."""

import pytest

from scripts.eval_retrieval import K_VALUES, evaluate, load_fixture
from somnia.db.client import Conn
from tests.conftest import TestDatabase

pytestmark = pytest.mark.db


def test_retrieval_eval_scores_the_fixture_without_leaking_scope(
    database: TestDatabase, service_conn: Conn
) -> None:
    fixture = load_fixture()
    report = evaluate(database.service_url, database.api_url, fixture)
    assert report.queries == len(fixture.queries)
    assert report.out_of_scope_returned == 0
    recalls = [report.recall[f"recall@{k}"] for k in K_VALUES]
    assert recalls == sorted(recalls)
    assert all(0.0 <= value <= 1.0 for value in [*recalls, report.mrr])
    for result in report.results:
        rank = result.first_relevant_rank
        assert rank is None or result.returned[rank - 1] in result.relevant
