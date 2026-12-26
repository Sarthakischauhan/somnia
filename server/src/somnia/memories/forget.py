"""Forgetting a memory: archive it and retire the profile entries it backs.

Nothing is deleted. An archived memory drops out of retrieval, and its profile entries are
retired now rather than at the next profile rebuild. Forgetting an already archived memory
returns it unchanged.
"""

from uuid import UUID

from pydantic import BaseModel, Field

from somnia.database import Conn
from somnia.memories.manage import MemoryRecord, get_memory


class ForgetRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def forget_memory(conn: Conn, memory_id: UUID) -> MemoryRecord | None:
    """None when the memory is not visible to the caller (RLS) or does not exist."""
    memory = get_memory(conn, memory_id)
    if memory is None:
        return None
    if memory.archived_at is None:
        conn.execute(
            "update public.memories set archived_at = now(), updated_at = now()"
            " where id = %s and archived_at is null",
            (memory_id,),
        )
    conn.execute(
        "update public.project_profile_entries set retired_at = now(), updated_at = now()"
        " where source_memory_id = %s and retired_at is null",
        (memory_id,),
    )
    return get_memory(conn, memory_id)
