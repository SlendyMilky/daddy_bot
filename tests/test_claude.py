from types import SimpleNamespace as NS

import pytest

from daddy_bot.services import claude


def _fake_client(response, calls):
    async def create(**kwargs):
        calls.append(kwargs)
        return response

    return NS(messages=NS(create=create))


def _response(blocks, stop_reason="end_turn"):
    return NS(
        content=blocks,
        stop_reason=stop_reason,
        model=claude.FAST,
        usage=NS(input_tokens=1000, output_tokens=500),
    )


async def test_complete_keeps_text_blocks_only_and_computes_cost(monkeypatch):
    calls: list[dict] = []
    blocks = [NS(type="thinking", thinking=""), NS(type="text", text="  Bonjour  ")]
    monkeypatch.setattr(claude, "_client", lambda: _fake_client(_response(blocks), calls))

    reply = await claude.complete(claude.FAST, "salut", system="sois bref")

    assert reply.text == "Bonjour"
    assert reply.tokens == 1500
    assert reply.cost == pytest.approx((1000 * 0.10 + 500 * 0.50) / 1_000_000)
    assert calls[0]["system"] == "sois bref"
    assert calls[0]["output_config"] == {"effort": "low"}


async def test_complete_schema_sets_json_output_format(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(
        claude, "_client", lambda: _fake_client(_response([NS(type="text", text="{}")]), calls)
    )

    await claude.complete(claude.SMART, "x", schema={"type": "object"})

    assert calls[0]["output_config"]["format"] == {"type": "json_schema", "schema": {"type": "object"}}


@pytest.mark.parametrize(
    ("blocks", "stop_reason"),
    [([], "refusal"), ([NS(type="thinking", thinking="")], "max_tokens")],
)
async def test_complete_raises_on_refusal_or_empty_answer(monkeypatch, blocks, stop_reason):
    monkeypatch.setattr(claude, "_client", lambda: _fake_client(_response(blocks, stop_reason), []))

    with pytest.raises(claude.ClaudeError):
        await claude.complete(claude.FAST, "x")
