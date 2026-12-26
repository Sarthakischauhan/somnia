"""Device tokens cannot mint or revoke devices, and revoking a device revokes the
devices it minted (provenance recorded in the database)."""

from collections.abc import Iterator
from uuid import UUID

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from somnia.auth.dependencies import resolve_principal
from somnia.auth.service import create_device
from somnia.config import ApiSettings
from somnia.database import Conn, user_transaction
from somnia.main import create_app
from tests.conftest import Device, make_device
from tests.conftest import TestDatabase as Database
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


@pytest.fixture
def owner(service_conn: Conn) -> Device:
    return make_device(service_conn)


def _jwt(owner: Device) -> dict[str, str]:
    # Unique per test: the API caches a verified dashboard token for 30 seconds.
    return {"Authorization": f"Bearer {owner.user_id}.jwt"}


@pytest.fixture
def client(database: Database, owner: Device) -> Iterator[TestClient]:
    def auth_user(request: httpx.Request) -> httpx.Response:
        if request.headers["Authorization"] != _jwt(owner)["Authorization"]:
            return httpx.Response(401)
        return httpx.Response(200, json={"id": str(owner.user_id), "is_anonymous": False})

    settings = ApiSettings.model_validate(
        {
            "api_database_url": SecretStr(database.api_url),
            "supabase_url": "https://example.test",
            "supabase_publishable_key": SecretStr("test-key"),
        }
    )
    app = create_app(settings, FakeEmbedder(), auth_transport=httpx.MockTransport(auth_user))
    with TestClient(app) as test_client:
        yield test_client


def _active(conn: Conn, device_id: UUID) -> bool:
    row = conn.execute(
        "select revoked_at is null from public.devices where id = %s", (device_id,)
    ).fetchone()
    assert row is not None
    return bool(row[0])


def test_device_tokens_cannot_mint_or_revoke(
    service_conn: Conn, owner: Device, client: TestClient
) -> None:
    other = make_device(service_conn)  # a second user's device
    sibling = client.post("/v1/devices", headers=_jwt(owner), json={"name": "ci"})
    assert sibling.status_code == 201, sibling.text
    sibling_id = UUID(sibling.json()["device"]["id"])
    for prefix in ("/v1", "/v1/admin"):
        minted = client.post(f"{prefix}/devices", headers=owner.headers, json={"name": "x"})
        assert minted.status_code == 403
        assert "smn_" not in minted.text
        for target in (sibling_id, owner.device_id, other.device_id):
            revoked = client.post(f"{prefix}/devices/{target}/revoke", headers=owner.headers)
            assert revoked.status_code == 403
    assert _active(service_conn, sibling_id)
    assert _active(service_conn, owner.device_id)
    # Device tokens still read; the dashboard session still mints and revokes.
    assert client.get("/v1/devices", headers=owner.headers).status_code == 200
    revoked = client.post(f"/v1/devices/{sibling_id}/revoke", headers=_jwt(owner))
    assert revoked.status_code == 200
    assert not _active(service_conn, sibling_id)


def _mint_as_device(database: Database, device: Device, parent: UUID) -> Device:
    """What a device-token transaction minting a device would record."""
    with psycopg.connect(database.service_url, autocommit=True) as conn:
        with user_transaction(conn, device.user_id, parent):
            created = create_device(conn, "minted")
        return Device(user_id=device.user_id, device_id=created.device.id, token=created.token)


def test_revoking_a_device_revokes_what_it_minted(
    database: Database, service_conn: Conn, owner: Device, client: TestClient
) -> None:
    child = _mint_as_device(database, owner, owner.device_id)
    grandchild = _mint_as_device(database, owner, child.device_id)
    unrelated = client.post("/v1/devices", headers=_jwt(owner), json={"name": "desk"}).json()
    stranger = make_device(service_conn)
    # A device id claim naming another user's device records nothing.
    forged = _mint_as_device(database, owner, stranger.device_id)
    provenance: dict[UUID, UUID | None] = dict(
        service_conn.execute(
            "select id, created_by_device from public.devices where user_id = %s",
            (owner.user_id,),
        ).fetchall()
    )
    assert provenance[child.device_id] == owner.device_id
    assert provenance[grandchild.device_id] == child.device_id
    assert provenance[forged.device_id] is None
    assert provenance[UUID(unrelated["device"]["id"])] is None

    revoked = client.post(f"/v1/devices/{owner.device_id}/revoke", headers=_jwt(owner))
    assert revoked.status_code == 200
    for device in (owner, child, grandchild):
        assert not _active(service_conn, device.device_id)
        assert resolve_principal(service_conn, device.token) is None
        assert client.get("/v1/memories", headers=device.headers).status_code == 401
    assert _active(service_conn, UUID(unrelated["device"]["id"]))
    assert _active(service_conn, forged.device_id)
    assert _active(service_conn, stranger.device_id)
