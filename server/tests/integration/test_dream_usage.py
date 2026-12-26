"""Usage of a dream whose model call fails is charged to that dream's user, not left
for whichever user is flushed next."""

from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from somnia.config import DreamPolicy, ProviderSettings
from somnia.database import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.dreaming import run_dream
from somnia.memories.inference import SymphonyLlm
from tests.conftest import FIXED_NOW
from tests.fixtures.dream_fixture import load_fixture, seed
from tests.fixtures.providers import FakeEmbedder
from tests.fixtures.scripted_model import handle

pytestmark = pytest.mark.db
PARAMS = [("agent", 2)] + [("pipeline", n) for n in range(2, 9)]
SETTINGS = ProviderSettings(
    llm_base_url="https://scripted.invalid/v1",
    llm_api_key=SecretStr("scripted"),
    chat_model="scripted",
)


def _failing_on(request_number: int) -> Callable[[httpx.Request], httpx.Response]:
    seen = [0]

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            seen[0] += 1
            if seen[0] == request_number:
                return httpx.Response(400, json={"error": {"message": "scripted failure"}})
        return handle(request)

    return respond


@pytest.mark.parametrize(("mode", "failing"), PARAMS)
def test_a_failed_dream_charges_its_own_user(service_conn: Conn, mode: str, failing: int) -> None:
    seeded = seed(service_conn, load_fixture(), FIXED_NOW)
    user = seeded.users["main"]
    service_conn.execute("delete from auth.users where id = %s", (seeded.users["other"],))
    policy = DreamPolicy(dream_mode="agent" if mode == "agent" else "pipeline")
    with SymphonyLlm(SETTINGS, transport=httpx.MockTransport(_failing_on(failing))) as llm:
        agent = DreamAgent(llm, policy) if mode == "agent" else None
        with pytest.raises(Exception):  # noqa: B017, PT011 - whatever the provider raises
            run_dream(service_conn, llm, FakeEmbedder(), policy, FIXED_NOW, agent=agent)
        leftover = len(llm.calls)
    row = service_conn.execute(
        "select coalesce(sum(requests), 0)::int from public.model_usage where user_id = %s",
        (user,),
    ).fetchone()
    print(
        f"FAILED_DREAM mode={mode} fails on request {failing}: charged to the user"
        f" {row[0] if row else None}, left unflushed {leftover}"
    )
    assert (row, leftover) == ((failing - 1,), 0)
