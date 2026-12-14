"""The worker's global cost cap, atomic across workers (see the spend_reservations
migration): reserve a worst case before model work, settle when it is done."""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from uuid import UUID

from somnia.db.client import Conn

COST_LIMIT_USD = Decimal(5)


def reserve_spend(conn: Conn, usd: Decimal, cap: Decimal = COST_LIMIT_USD) -> UUID | None:
    """A reservation id, or None when recorded spend plus live reservations plus usd would
    exceed the cap. Atomic: concurrent callers are serialized in the database."""
    with conn.transaction():
        row = conn.execute("select public.somnia_reserve_spend(%s, %s)", (usd, cap)).fetchone()
    return None if row is None or row[0] is None else UUID(str(row[0]))


def settle_spend(conn: Conn, reservation: UUID) -> None:
    """Release a reservation; the real cost is in model_usage by now."""
    conn.execute(
        "update public.spend_reservations set settled_at = now() where id = %s", (reservation,)
    )


@contextmanager
def spend_reservation(conn: Conn, usd: Decimal) -> Iterator[bool]:
    """True inside when the reservation was granted (and settled on exit), else False."""
    reservation = reserve_spend(conn, usd)
    try:
        yield reservation is not None
    finally:
        if reservation is not None:
            settle_spend(conn, reservation)
