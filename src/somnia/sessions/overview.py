"""Latest checkpoint per repo/branch and task queue status for the admin UI."""

from collections.abc import Sequence

from psycopg.rows import class_row
from pydantic import BaseModel

from somnia.db.client import Conn
from somnia.sessions.continuity import CHECKPOINT_COLUMNS
from somnia.sessions.models import CheckpointRecord, TaskRecord
from somnia.sessions.tasks import TASK_COLUMNS


class TaskCounts(BaseModel):
    queued: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0


class TaskQueue(BaseModel):
    """Task counts by status (all tasks) and one page of the tasks in the requested statuses."""

    counts: TaskCounts
    items: list[TaskRecord]
    total: int


class CheckpointPage(BaseModel):
    """One page of the latest checkpoint per repo and branch, and how many there are."""

    items: list[CheckpointRecord]
    total: int


def latest_checkpoints(conn: Conn, limit: int | None = None, offset: int = 0) -> CheckpointPage:
    """The latest checkpoint of each repo and branch, by repo then branch.
    Without LIMIT all of them."""
    with conn.cursor(row_factory=class_row(CheckpointRecord)) as cur:
        cur.execute(
            "select distinct on (repo, branch) "
            + CHECKPOINT_COLUMNS
            + " from public.checkpoints order by repo, branch, created_at desc, id"
            + (" limit %s offset %s" if limit is not None else ""),
            ((limit, offset) if limit is not None else None),
        )
        items = cur.fetchall()
    row = conn.execute(
        "select count(*) from (select distinct repo, branch from public.checkpoints) r"
    ).fetchone()
    return CheckpointPage(items=items, total=int(row[0]) if row else 0)


def task_queue(conn: Conn, statuses: Sequence[str], limit: int, offset: int = 0) -> TaskQueue:
    rows = conn.execute("select status, count(*) from public.tasks group by status").fetchall()
    by_status = {str(r[0]): int(r[1]) for r in rows}
    counts = TaskCounts(
        queued=by_status.get("queued", 0),
        running=by_status.get("running", 0),
        done=by_status.get("done", 0),
        failed=by_status.get("failed", 0),
    )
    with conn.cursor(row_factory=class_row(TaskRecord)) as cur:
        cur.execute(
            "select " + TASK_COLUMNS + " from public.tasks where status = any(%s)"
            " order by updated_at desc, id limit %s offset %s",
            (list(statuses), limit, offset),
        )
        items = cur.fetchall()
    row = conn.execute(
        "select count(*) from public.tasks where status = any(%s)", (list(statuses),)
    ).fetchone()
    return TaskQueue(counts=counts, items=items, total=int(row[0]) if row else 0)
