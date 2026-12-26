"""Dashboard endpoints scoped to the verified browser user or device owner by RLS."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from somnia.auth.service import (
    CreatedDevice,
    DeviceName,
    DevicePage,
    DeviceRecord,
    create_device,
    list_devices,
    revoke_device,
)
from somnia.config import ApiSettings
from somnia.database import Conn
from somnia.dream.runs import (
    DreamRequest,
    DreamRunPage,
    DreamRunRecord,
    DreamSchedule,
    dream_schedule,
    list_dream_runs,
    request_dream,
)
from somnia.memories.conflicts import (
    ConflictAlreadyResolvedError,
    ConflictOutcome,
    ConflictPage,
    ConflictResolution,
    ConflictStatus,
    ConflictView,
    list_conflicts,
    resolve_conflict,
)
from somnia.memories.manage import (
    MemoryDetail,
    MemoryFilter,
    MemoryOverview,
    MemoryPage,
    MemorySort,
    RepoBranch,
    SortOrder,
    get_memory,
    list_memories,
    list_repo_branches,
    memory_detail,
    memory_overview,
)
from somnia.memories.models import MemoryScope, MemoryType
from somnia.memories.profile_context import ProjectProfileOut, load_profile
from somnia.memories.staleness import (
    AnchoredMemory,
    StalenessReport,
    StalenessResult,
    anchored_memories,
    apply_staleness,
)
from somnia.memories.usage import UsageSummary, usage_summary
from somnia.pagination import Offset
from somnia.sessions.overview import (
    CheckpointPage,
    TaskQueue,
    latest_checkpoints,
    task_queue,
)

TaskStatusName = Literal["queued", "running", "done", "failed"]


def build_management_router(
    scoped: Callable[..., Iterator[Conn]],
    dashboard: Callable[..., Iterator[Conn]],
    settings: ApiSettings,
) -> APIRouter:
    router = APIRouter(tags=["management"])
    Db = Annotated[Conn, Depends(scoped, scope="function")]  # noqa: N806 - type alias
    # Device tokens are minted and revoked only from a dashboard session.
    DashboardDb = Annotated[Conn, Depends(dashboard, scope="function")]  # noqa: N806

    @router.get("/memories")
    def get_memories(
        db: Db,
        repo: str | None = None,
        branch: str | None = None,
        type: MemoryType | None = None,
        scope: MemoryScope | None = None,
        q: str | None = None,
        include_superseded: bool = False,
        include_archived: bool = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
        sort: MemorySort = "updated_at",
        order: SortOrder = "desc",
    ) -> MemoryPage:
        return list_memories(
            db,
            MemoryFilter(
                repo=repo,
                branch=branch,
                type=type,
                scope=scope,
                q=q,
                include_superseded=include_superseded,
                include_archived=include_archived,
                limit=limit,
                offset=offset,
                sort=sort,
                order=order,
            ),
        )

    @router.get("/memories/overview")
    def get_memory_overview(
        db: Db,
        repo: str | None = None,
        branch: str | None = None,
        type: MemoryType | None = None,
        scope: MemoryScope | None = None,
        q: str | None = None,
        include_superseded: bool = False,
        include_archived: bool = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
        sort: MemorySort = "updated_at",
        order: SortOrder = "desc",
    ) -> MemoryOverview:
        return memory_overview(
            db,
            MemoryFilter(
                repo=repo,
                branch=branch,
                type=type,
                scope=scope,
                q=q,
                include_superseded=include_superseded,
                include_archived=include_archived,
                limit=limit,
                offset=offset,
                sort=sort,
                order=order,
            ),
        )

    @router.get("/memories/anchored")
    def get_anchored_memories(
        db: Db,
        repo: Annotated[str, Query(min_length=1)],
        branch: Annotated[str, Query(min_length=1)],
    ) -> list[AnchoredMemory]:
        """Active, unexpired memories anchored to files, for the client's git staleness check."""
        return anchored_memories(db, repo, branch, datetime.now(UTC))

    @router.post("/memories/staleness")
    def post_staleness(body: StalenessReport, db: Db) -> StalenessResult:
        """Record the client's verdicts: verified clears a stale mark, stale sets it."""
        return apply_staleness(db, body, datetime.now(UTC))

    @router.get("/memories/{memory_id}")
    def get_memory_detail(memory_id: UUID, db: Db) -> MemoryDetail:
        memory = get_memory(db, memory_id)
        if memory is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "memory not found")
        return memory_detail(db, memory)

    @router.get("/repos")
    def get_repos(db: Db) -> list[RepoBranch]:
        return list_repo_branches(db)

    @router.get("/dream-runs")
    def get_dream_runs(
        db: Db,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
    ) -> DreamRunPage:
        return list_dream_runs(db, limit, offset)

    @router.post("/dream-runs", status_code=status.HTTP_202_ACCEPTED)
    def post_dream_run(
        db: Db, body: Annotated[DreamRequest | None, Body()] = None
    ) -> DreamRunRecord:
        """Queue a manual dream; with {"repo": ...} only that repo is dreamt."""
        return request_dream(db, body.repo if body is not None else None)

    @router.get("/dream-schedule")
    def get_dream_schedule(db: Db) -> DreamSchedule:
        return dream_schedule(db, settings.dream_interval_s)

    @router.get("/usage")
    def get_usage(db: Db, days: Annotated[int, Query(ge=1, le=365)] = 30) -> UsageSummary:
        return usage_summary(db, datetime.now(UTC), days)

    @router.get("/checkpoints/latest")
    def get_latest_checkpoints(
        db: Db,
        limit: Annotated[int | None, Query(ge=1, le=200)] = None,
        offset: Offset = 0,
    ) -> CheckpointPage:
        """Without limit, every repo and branch (the response is still a page)."""
        return latest_checkpoints(db, limit, offset)

    @router.get("/tasks")
    def get_tasks(
        db: Db,
        status_in: Annotated[list[TaskStatusName] | None, Query(alias="status")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
    ) -> TaskQueue:
        statuses = status_in or ["queued", "running", "done", "failed"]
        return task_queue(db, statuses, limit, offset)

    @router.get("/project-profile")
    def get_project_profile(db: Db, repo: Annotated[str, Query(min_length=1)]) -> ProjectProfileOut:
        profile = load_profile(db, repo)
        if profile is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no profile for this repo yet")
        return profile

    @router.get("/conflicts")
    def get_conflicts(
        db: Db,
        status_in: Annotated[list[ConflictStatus] | None, Query(alias="status")] = None,
        outcome: Annotated[list[ConflictOutcome] | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
    ) -> ConflictPage:
        return list_conflicts(
            db,
            status_in or ["open"],
            outcome or ["superseded", "coexist", "flagged"],
            limit,
            offset,
        )

    @router.get("/devices")
    def get_devices(
        db: Db,
        limit: Annotated[int | None, Query(ge=1, le=200)] = None,
        offset: Offset = 0,
    ) -> DevicePage:
        """Without limit, every device (the response is still a page)."""
        return list_devices(db, limit, offset)

    @router.post("/devices", status_code=status.HTTP_201_CREATED)
    def post_device(body: DeviceName, db: DashboardDb) -> CreatedDevice:
        try:
            return create_device(db, body.name)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid device") from exc

    @router.post("/devices/{device_id}/revoke")
    def post_revoke_device(device_id: UUID, db: DashboardDb) -> DeviceRecord:
        """Also revokes every device this one minted, transitively (see the
        device_provenance migration)."""
        device = revoke_device(db, device_id)
        if device is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "device not found")
        return device

    @router.post("/conflicts/{conflict_id}/resolve")
    def post_resolve_conflict(conflict_id: UUID, body: ConflictResolution, db: Db) -> ConflictView:
        try:
            resolved = resolve_conflict(db, conflict_id, body.resolution)
        except ConflictAlreadyResolvedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "conflict already resolved") from exc
        if resolved is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "conflict not found")
        return resolved

    return router
