"""Symphony addon tools somnia_remember and somnia_search, beside somnia_resume."""

import asyncio
import sys
from pathlib import Path

import pytest
from core_harness.extensions import dispose_addons, load_addons

from tests.fake_api import FakeApi

ADDONS = Path(__file__).resolve().parents[3] / "plugins" / "symphony" / "addons"


def test_symphony_addon_remember_and_search(
    fake_api: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = load_addons([ADDONS])
    assert not snapshot.failed
    tools = {tool.name: tool for tool in snapshot.tools}
    assert set(tools) == {
        "somnia_resume",
        "somnia_remember",
        "somnia_search",
        "somnia_recall_failure",
    }
    (addon,) = snapshot.loaded
    assert addon.dispose is not None
    module = sys.modules[addon.dispose.__module__]
    calls: list[list[str]] = []

    def fake_cli(args: list[str], cwd: Path) -> str:
        calls.append(args)
        return "remembered 1"

    monkeypatch.setattr(module, "_cli", fake_cli)
    try:
        remembered = asyncio.run(
            tools["somnia_remember"].execute(
                sink=None,
                args={
                    "content": "deploys use fly",
                    "type": "decision",
                    "pinned": True,
                    "file_paths": ["src/deploy.py"],
                },
            )
        )
        searched = asyncio.run(
            tools["somnia_search"].execute(
                sink=None, args={"query": "deploys", "files": ["src/deploy.py"]}
            )
        )
    finally:
        assert not dispose_addons(snapshot.loaded)
    assert remembered == "remembered 1"
    assert calls == [
        [
            "remember",
            "deploys use fly",
            "--type",
            "decision",
            "--pin",
            "--file",
            "src/deploy.py",
        ]
    ]
    assert isinstance(searched, str)
    assert "Tests need SOMNIA_TEST_DATABASE_URL." in searched
    assert fake_api.state.context_queries[-1]["files"] == ["src/deploy.py"]
    assert fake_api.state.context_queries[-1]["query"] == ["deploys"]
