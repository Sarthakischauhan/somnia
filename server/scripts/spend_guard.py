"""A hard spend cap for real-model evals, enforced on every HTTP request to the model.

Before a request is sent, its worst case is priced (every input token uncached, plus the
output cap this transport writes into the request) at the model's catalog price, and the
request is refused when the ledger total plus that worst case would reach the cap. The
ledger (JSON lines) persists across invocations: each request appends a reservation, and a
run that finishes settles its reservations to the measured cost. Reservations of a run that
failed or was aborted are never settled, so they keep counting at their worst case.

Only numbers are written; request headers (the API key) are never read or logged.
"""

import json
from decimal import Decimal
from pathlib import Path
from time import time

import httpx
import tiktoken
from core_ai.models.pricing import MILLION, model_price

_ENCODING = tiktoken.get_encoding("o200k_base")


class SpendCapReachedError(RuntimeError):
    """A reservation was refused: the ledger plus the run's worst case would reach the cap."""


class SpendLedger:
    """An append-only JSONL ledger of real-model runs: each run reserves its worst-case
    cost before calling the model and settles at its measured cost afterwards."""

    def __init__(self, path: Path, cap_usd: Decimal) -> None:
        self.path = path
        self.cap_usd = cap_usd
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    def entries(self) -> list[dict[str, str]]:
        return [json.loads(line) for line in self.path.read_text().splitlines() if line]

    def total(self) -> Decimal:
        """Settled runs at their measured cost, every other run at its reservations."""
        settled: dict[str, Decimal] = {}
        reserved: dict[str, Decimal] = {}
        for entry in self.entries():
            amount = Decimal(entry["usd"])
            if entry["kind"] == "settle":
                settled[entry["run"]] = amount
            else:
                reserved[entry["run"]] = reserved.get(entry["run"], Decimal(0)) + amount
        unsettled = sum((v for k, v in reserved.items() if k not in settled), Decimal(0))
        return sum(settled.values(), Decimal(0)) + unsettled

    def append(self, entry: dict[str, str]) -> None:
        with self.path.open("a") as ledger:
            ledger.write(json.dumps({**entry, "ts": f"{time():.0f}"}) + "\n")

    def reserve(self, run: str, worst: Decimal) -> None:
        total = self.total()
        if total + worst >= self.cap_usd:
            raise SpendCapReachedError(
                f"refused: ledger ${total:.4f} + worst case ${worst:.4f} would reach"
                f" the ${self.cap_usd} cap"
            )
        self.append({"run": run, "kind": "reserve", "usd": str(worst)})

    def settle(self, run: str, usd: Decimal, detail: dict[str, str]) -> None:
        self.append({"run": run, "kind": "settle", "usd": str(usd), **detail})


class GuardedTransport(httpx.AsyncBaseTransport):
    """Caps each request's output tokens and reserves its worst case before sending it."""

    def __init__(self, ledger: SpendLedger, model_id: str, max_output_tokens: int) -> None:
        price = model_price(model_id)
        if price is None:
            raise ValueError(f"no catalog price for {model_id}; refusing to run unpriced")
        self.input_rate = Decimal(str(price.input))
        self.output_rate = Decimal(str(price.output))
        self.ledger = ledger
        self.max_output_tokens = max_output_tokens
        self.run = "unset"
        self.inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        responses = request.url.path.endswith("/responses")
        field = "max_output_tokens" if responses else "max_completion_tokens"
        body[field] = self.max_output_tokens
        content = json.dumps(body).encode()
        # JSON tokens over-count the prompt the model sees; +10% for message framing.
        input_tokens = int(len(_ENCODING.encode(content.decode())) * 1.1) + 64
        worst = (
            Decimal(input_tokens) * self.input_rate
            + Decimal(self.max_output_tokens) * self.output_rate
        ) / MILLION
        self.ledger.reserve(self.run, worst)
        headers = [(k, v) for k, v in request.headers.raw if k.lower() != b"content-length"]
        guarded = httpx.Request(request.method, request.url, headers=headers, content=content)
        return await self.inner.handle_async_request(guarded)

    async def aclose(self) -> None:
        await self.inner.aclose()
