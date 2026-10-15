"""Anthropic client shared by every module that talks to an LLM."""

from __future__ import annotations

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any, NamedTuple

from anthropic import AsyncAnthropic
from anthropic.types import MessageParam, OutputConfigParam

from daddy_bot.core.config import get_settings

FAST = "claude-haiku-5-5"  # short generations: /start, translations
SMART = "claude-sonnet-5-5"  # vision and summaries
_PRICE_PER_MTOK = {FAST: (0.10, 0.50), SMART: (2.00, 10.00)}  # (input, output) USD, cost footer only


class ClaudeError(RuntimeError):
    """The API call failed in a way worth showing the user (refusal, empty answer)."""


class Reply(NamedTuple):
    text: str
    model: str
    tokens: int
    cost: float


@lru_cache(maxsize=1)
def _client() -> AsyncAnthropic:
    key = get_settings().anthropic_api_key
    if not key:
        raise ClaudeError("ANTHROPIC_API_KEY non configurée.")
    return AsyncAnthropic(api_key=key)


async def complete(
    model: str,
    content: str | list[dict[str, Any]],
    *,
    system: str | None = None,
    max_tokens: int = 2048,
    schema: dict[str, Any] | None = None,
) -> Reply:
    """One user turn in, one text answer out. `schema` forces a JSON answer matching it."""
    output_config: OutputConfigParam = {"effort": "low"}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    kwargs: dict[str, Any] = {"system": system} if system else {}
    messages: list[MessageParam] = [{"role": "user", "content": content}]  # type: ignore[typeddict-item]
    response = await _client().messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=messages,
        output_config=output_config,
        **kwargs,
    )
    if response.stop_reason == "refusal":
        raise ClaudeError("Claude a refusé de répondre.")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise ClaudeError(f"Réponse vide (stop_reason={response.stop_reason}).")
    price_in, price_out = _PRICE_PER_MTOK[model]
    usage = response.usage
    cost = (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000
    return Reply(text, response.model, usage.input_tokens + usage.output_tokens, cost)


async def stream_text(model: str, prompt: str, *, max_tokens: int = 512) -> AsyncIterator[str]:
    async with _client().messages.stream(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "low"},
    ) as stream:
        async for delta in stream.text_stream:
            yield delta
