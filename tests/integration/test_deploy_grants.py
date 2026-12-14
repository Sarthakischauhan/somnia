"""The post-deploy grant check passes on a migrated database and fails loudly on a regrant."""

import os
import subprocess
import sys

import psycopg
import pytest

from scripts.check_deploy_grants import find_violations
from tests.conftest import TestDatabase

pytestmark = pytest.mark.db


def test_migrated_database_passes(database: TestDatabase) -> None:
    with psycopg.connect(database.service_url, autocommit=True) as conn:
        assert find_violations(conn) == []


def test_regranted_column_is_reported(database: TestDatabase) -> None:
    with psycopg.connect(database.service_url) as conn:
        conn.execute("grant update (confidence) on public.project_profile_entries to authenticated")
        assert find_violations(conn) == [
            "authenticated can still UPDATE project_profile_entries.confidence"
        ]
        conn.rollback()


def test_script_exits_nonzero_without_a_database_url() -> None:
    env = {k: v for k, v in os.environ.items() if k != "SOMNIA_SERVICE_DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-m", "scripts.check_deploy_grants"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "DEPLOY CHECK FAILED" in result.stderr
