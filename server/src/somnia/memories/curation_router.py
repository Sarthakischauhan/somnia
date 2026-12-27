"""Dashboard curation endpoints: edit, archive and merge memories; curate project learnings.
Every route runs in the caller's RLS scope; edited wording is re-embedded here."""

from collections.abc import Callable, Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status

from somnia.database import Conn
from somnia.ingestion.redaction import redact_secrets
from somnia.memories.create import (
    EmptyContentError,
    InvalidCreateValidityError,
    MemoryCreate,
    SupersedeError,
    create_memory,
)
from somnia.memories.cues import embedding_text, normalize_phrases
from somnia.memories.curation import (
    InvalidMergeError,
    MemoryMerge,
    SimilarMemory,
    StaleMergeError,
    merge_memories,
    similar_memories,
)
from somnia.memories.forget import ForgetRequest, forget_memory
from somnia.memories.learnings import (
    LearningFilter,
    LearningMerge,
    LearningPage,
    LearningPatch,
    LearningRecord,
    LearningSort,
    list_learnings,
    merge_learnings,
    patch_learning,
)
from somnia.memories.manage import (
    InvalidValidityError,
    MemoryPatch,
    MemoryRecord,
    SortOrder,
    get_memory,
    patch_memory,
)
from somnia.memories.models import Embedder, ProfileSection
from somnia.pagination import Offset
from somnia.vectors import to_vector_literal


def build_curation_router(scoped: Callable[..., Iterator[Conn]], embedder: Embedder) -> APIRouter:
    """Routes for memory and learning curation; `scoped` yields an RLS-scoped connection that
    rolls back when a route raises, and `embedder` re-embeds edited memory wording."""
    router = APIRouter(tags=["management"])
    Db = Annotated[Conn, Depends(scoped, scope="function")]  # noqa: N806 - type alias

    def embedded(content: str | None) -> str | None:
        return to_vector_literal(embedder.embed([content])[0]) if content is not None else None

    def found[T](value: T | None, what: str) -> T:
        if value is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
        return value

    @router.post("/memories", status_code=status.HTTP_201_CREATED)
    def post_memory(body: MemoryCreate, db: Db, response: Response) -> MemoryRecord:
        """Write a memory directly: 201 when inserted, 200 when an exact normalized match
        in the same scope and type was refreshed instead."""
        try:
            result = create_memory(db, body, embedder)
        except (EmptyContentError, SupersedeError, InvalidCreateValidityError) as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        if result.outcome == "deduplicated":
            response.status_code = status.HTTP_200_OK
        return result.memory

    @router.patch("/memories/{memory_id}")
    def patch_memory_route(memory_id: UUID, body: MemoryPatch, db: Db) -> MemoryRecord:
        vector: str | None = None
        if body.content is not None or body.cues is not None:
            existing = get_memory(db, memory_id)
            if existing is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "memory not found")
            if body.content is not None:
                new_content = redact_secrets(body.content).text.strip()
                if not new_content:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "content is empty after secret redaction",
                    )
                body = body.model_copy(update={"content": new_content})
            else:
                new_content = existing.content
            source_cues = body.cues if body.cues is not None else existing.cues
            new_cues = normalize_phrases([redact_secrets(p).text for p in source_cues])
            vector = embedded(embedding_text(new_content, new_cues))
        try:
            patched = patch_memory(db, memory_id, body, vector)
        except InvalidValidityError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        return found(patched, "memory")

    @router.post("/memories/{memory_id}/forget")
    def post_forget_memory(
        memory_id: UUID,
        db: Db,
        body: Annotated[ForgetRequest | None, Body()] = None,
    ) -> MemoryRecord:
        """Archive the memory and retire the profile entries it backs. Never deletes.
        Forgetting an archived memory again returns it unchanged."""
        return found(forget_memory(db, memory_id), "memory")

    @router.delete("/memories/{memory_id}")
    def delete_memory(memory_id: UUID, db: Db) -> MemoryRecord:
        """Soft delete: memories are archived (archived_at), never removed, and the profile
        entries they back are retired, as with POST /memories/{id}/forget."""
        return found(forget_memory(db, memory_id), "memory")

    @router.post("/memories/merge")
    def post_merge_memories(body: MemoryMerge, db: Db) -> MemoryRecord:
        try:
            merged = merge_memories(db, body, embedded(body.content))
        except InvalidMergeError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        return found(merged, "active memory")

    @router.get("/memories/{memory_id}/similar")
    def get_similar_memories(
        memory_id: UUID, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 5
    ) -> list[SimilarMemory]:
        return found(similar_memories(db, memory_id, limit), "memory")

    @router.get("/project-learnings")
    def get_project_learnings(
        db: Db,
        repo: str | None = None,
        section: ProfileSection | None = None,
        q: str | None = None,
        include_retired: bool = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Offset = 0,
        sort: LearningSort = "updated_at",
        order: SortOrder = "desc",
    ) -> LearningPage:
        return list_learnings(
            db,
            LearningFilter(
                repo=repo,
                section=section,
                q=q,
                include_retired=include_retired,
                limit=limit,
                offset=offset,
                sort=sort,
                order=order,
            ),
        )

    @router.patch("/project-learnings/{entry_id}")
    def patch_project_learning(entry_id: UUID, body: LearningPatch, db: Db) -> LearningRecord:
        return found(patch_learning(db, entry_id, body, embedded(body.content)), "learning")

    @router.delete("/project-learnings/{entry_id}")
    def delete_project_learning(entry_id: UUID, db: Db) -> LearningRecord:
        """Retires the entry; a memory-backed entry's memory stays active."""
        retire = LearningPatch(retired=True)
        return found(patch_learning(db, entry_id, retire, None), "learning")

    @router.post("/project-learnings/merge")
    def post_merge_learnings(body: LearningMerge, db: Db) -> LearningRecord:
        try:
            merged = merge_learnings(db, body)
        except InvalidMergeError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        except StaleMergeError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        return found(merged, "active learning")

    return router
