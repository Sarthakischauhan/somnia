"""A hard token budget for one agent run, enforced per model request.

CoreHarness checks max_tokens only between turns, so one long turn could overshoot it.
Before each request the budget estimates the prompt, caps the request's output tokens at
what is left, and stops the run (HarnessLimitExceeded "max_tokens") when too little is
left for a useful turn. Provider-reported usage is charged after each request."""

import json
from collections.abc import Sequence
from typing import Any

import tiktoken
from core_ai.types import Message
from core_harness import HarnessLimitExceeded

_ENCODING = tiktoken.get_encoding("o200k_base")
# Room for the provider's per-message framing and tokenizer differences.
PROMPT_MARGIN = 1.1
MIN_OUTPUT_TOKENS = 256  # a turn with less room than this would only be cut off


def estimate_prompt_tokens(messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> int:
    """A deliberately high estimate of the request's prompt tokens."""
    text = json.dumps([[m.model_dump(mode="json") for m in messages], list(tools)])
    return int(len(_ENCODING.encode(text)) * PROMPT_MARGIN) + 16 * len(messages)


class TokenBudget:
    """Total tokens (prompt + output, every request) one run may use."""

    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.spent = 0

    def output_cap(self, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> int:
        """Max output tokens for the next request, or stop the run before it starts."""
        prompt = estimate_prompt_tokens(messages, tools)
        cap = self.maximum - self.spent - prompt
        if cap < MIN_OUTPUT_TOKENS:
            raise HarnessLimitExceeded(
                "max_tokens",
                self.spent + prompt + MIN_OUTPUT_TOKENS,
                self.maximum,
                f"Stopped before a turn that could exceed max_tokens={self.maximum}"
                f" ({self.spent} spent, about {prompt} prompt tokens next)",
            )
        return cap

    def charge(self, total_tokens: int) -> None:
        self.spent += total_tokens
