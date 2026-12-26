"""Typed client calls for direct memory writes, edits, forgetting and staleness verdicts.

Split from api.py so each module stays small. Responses keep only the fields the agent uses.
"""

from collections.abc import Sequence

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")


class MemoryRecordOut(_Response):
    id: str
    type: str
    scope: str
    content: str
    pinned: bool = False
    archived_at: str | None = None
    valid_until: str | None = None
    file_paths: list[str] = Field(default_factory=list)
    git_commit: str | None = None
    branch: str | None = None
    stale_at: str | None = None
    stale_reason: str | None = None
    cues: list[str] = Field(default_factory=list)
    avoid_when: list[str] = Field(default_factory=list)
    on_failure_only: bool = False


class AnchoredMemoryOut(_Response):
    id: str
    file_paths: list[str]
    git_commit: str | None = None
    verified_at: str | None = None
    stale_at: str | None = None
    stale_reason: str | None = None


class StalenessCheckIn(BaseModel):
    memory_id: str
    status: str
    reason: str | None = None


class StalenessResultOut(_Response):
    updated: list[AnchoredMemoryOut] = Field(default_factory=list)
    not_found: list[str] = Field(default_factory=list)


class MemoryApi:
    """Memory CRUD over an authenticated httpx client."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def create_memory(self, body: dict[str, JsonValue]) -> MemoryRecordOut:
        response = self._http.post("/v1/memories", json=body)
        response.raise_for_status()
        return MemoryRecordOut.model_validate(response.json())

    def forget_memory(self, memory_id: str, reason: str | None = None) -> MemoryRecordOut:
        body: dict[str, JsonValue] = {"reason": reason} if reason else {}
        response = self._http.post(f"/v1/memories/{memory_id}/forget", json=body)
        response.raise_for_status()
        return MemoryRecordOut.model_validate(response.json())

    def patch_memory(self, memory_id: str, body: dict[str, JsonValue]) -> MemoryRecordOut:
        response = self._http.patch(f"/v1/memories/{memory_id}", json=body)
        response.raise_for_status()
        return MemoryRecordOut.model_validate(response.json())

    def anchored_memories(self, repo: str, branch: str) -> list[AnchoredMemoryOut]:
        response = self._http.get("/v1/memories/anchored", params={"repo": repo, "branch": branch})
        response.raise_for_status()
        rows = response.json()
        assert isinstance(rows, list)
        return [AnchoredMemoryOut.model_validate(row) for row in rows]

    def report_staleness(self, repo: str, checks: Sequence[StalenessCheckIn]) -> StalenessResultOut:
        body: dict[str, JsonValue] = {
            "repo": repo,
            "checks": [c.model_dump(mode="json", exclude_none=True) for c in checks],
        }
        response = self._http.post("/v1/memories/staleness", json=body)
        response.raise_for_status()
        return StalenessResultOut.model_validate(response.json())
