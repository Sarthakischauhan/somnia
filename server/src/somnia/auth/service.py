"""Create and revoke the signed-in user's agent devices."""

from datetime import datetime
from uuid import UUID

from psycopg import errors
from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.auth.dependencies import generate_device_token, hash_device_token
from somnia.database import Conn


class DeviceRecord(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    revoked_at: datetime | None


class CreatedDevice(BaseModel):
    device: DeviceRecord
    token: str


class DeviceName(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class DevicePage(BaseModel):
    """One page of devices, newest first, and the total number of devices."""

    items: list[DeviceRecord]
    total: int


def list_devices(conn: Conn, limit: int | None = None, offset: int = 0) -> DevicePage:
    """The caller devices, newest first (id breaks ties). Without LIMIT all of them."""
    with conn.cursor(row_factory=class_row(DeviceRecord)) as cur:
        cur.execute(
            "select id, name, created_at, revoked_at from public.devices"
            " order by created_at desc, id" + (" limit %s offset %s" if limit is not None else ""),
            (limit, offset) if limit is not None else None,
        )
        items = cur.fetchall()
    row = conn.execute("select count(*) from public.devices").fetchone()
    return DevicePage(items=items, total=int(row[0]) if row else 0)


def create_device(conn: Conn, name: str) -> CreatedDevice:
    token = generate_device_token()
    try:
        row = conn.execute(
            "select public.somnia_create_device(%s, %s)", (name, hash_device_token(token))
        ).fetchone()
    except errors.InvalidParameterValue as exc:  # errcode 22023 from somnia_create_device
        raise ValueError("invalid device") from exc
    if row is None:
        raise RuntimeError("device creation returned no id")
    device = next(item for item in list_devices(conn).items if item.id == row[0])
    return CreatedDevice(device=device, token=token)


def revoke_device(conn: Conn, device_id: UUID) -> DeviceRecord | None:
    row = conn.execute(
        "update public.devices set revoked_at = now() where id = %s and revoked_at is null"
        " returning id",
        (device_id,),
    ).fetchone()
    if row is None:
        return next((item for item in list_devices(conn).items if item.id == device_id), None)
    return next(item for item in list_devices(conn).items if item.id == device_id)
