"""Connection type alias and the per-request RLS scope."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from psycopg import Connection
from psycopg.rows import TupleRow

Conn = Connection[TupleRow]

# The largest paging offset accepted (int4). Larger ones are refused as invalid input (422)
# instead of reaching Postgres, which fails on offsets past bigint with a 500.
MAX_OFFSET = 2**31 - 1


@contextmanager
def user_transaction(conn: Conn, user_id: UUID, device_id: UUID | None = None) -> Iterator[Conn]:
    """Run a transaction as the `authenticated` role with auth.uid() = user_id,
    so every statement inside is filtered by RLS. A device-token request also carries
    its device id as the `device_id` claim (device provenance)."""
    with conn.transaction():
        conn.execute("set local role authenticated")
        claim: dict[str, str] = {"sub": str(user_id), "role": "authenticated"}
        if device_id is not None:
            claim["device_id"] = str(device_id)
        claims = json.dumps(claim)
        conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
        yield conn
