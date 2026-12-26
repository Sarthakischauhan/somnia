"""Session lifecycle and checkpoint endpoints."""

from collections.abc import Callable, Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from somnia.auth.dependencies import Scoped
from somnia.ingestion.events import count_unprocessed
from somnia.sessions.continuity import (
    CheckpointDraft,
    create_checkpoint,
    latest_checkpoint_for_session,
)
from somnia.sessions.models import CheckpointRecord, SessionRecord
from somnia.sessions.schemas import SessionCreate, SessionStatus
from somnia.sessions.sessions import close_session, create_session, get_session


def require_session(scoped: Scoped, session_id: UUID) -> SessionRecord:
    session = get_session(scoped.conn, session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    return session


def build_sessions_router(scoped: Callable[..., Iterator[Scoped]]) -> APIRouter:
    router = APIRouter(prefix="/v1/sessions", tags=["sessions"])
    Db = Annotated[Scoped, Depends(scoped, scope="function")]  # noqa: N806 - type alias

    @router.post("", status_code=status.HTTP_201_CREATED)
    def post_session(body: SessionCreate, db: Db) -> SessionRecord:
        return create_session(db.conn, db.principal, body.repo, body.branch, body.git_ref)

    @router.post("/{session_id}/checkpoints", status_code=status.HTTP_201_CREATED)
    def post_checkpoint(session_id: UUID, body: CheckpointDraft, db: Db) -> CheckpointRecord:
        session = require_session(db, session_id)
        return create_checkpoint(
            db.conn,
            user_id=db.principal.user_id,
            session_id=session.id,
            repo=session.repo,
            branch=session.branch,
            draft=body,
            source="agent",
        )

    @router.post("/{session_id}/close")
    def post_close(session_id: UUID, db: Db) -> SessionRecord:
        closed = close_session(db.conn, session_id)
        if closed is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
        return closed

    @router.get("/{session_id}/status")
    def get_status(session_id: UUID, db: Db) -> SessionStatus:
        session = require_session(db, session_id)
        return SessionStatus(
            session=session,
            latest_checkpoint=latest_checkpoint_for_session(db.conn, session_id),
            unprocessed_events=count_unprocessed(db.conn, session_id),
        )

    return router
