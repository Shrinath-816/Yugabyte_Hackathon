"""Live end-to-end integration tests (@pytest.mark.live) (P2.4, P4.5, P7.1)."""

from __future__ import annotations

from pydantic import BaseModel
import pytest

from app.config import get_settings
from app.llm.provider import LLMCall, LLMProvider, ToolSpec


class Ping(BaseModel):
    ok: bool
    word: str


class EchoArgs(BaseModel):
    text: str


@pytest.mark.live
async def test_llm_smoke() -> None:
    settings = get_settings()
    calls: list[LLMCall] = []

    async def on_usage(call: LLMCall) -> None:
        calls.append(call)

    provider = LLMProvider(settings, on_usage)

    # (a) structured output with MODEL_FAST
    res1 = await provider.structured(
        agent="smoke_fast",
        model=settings.MODEL_FAST,
        effort=settings.EFFORT_FAST,
        system="Return structured output matching the schema.",
        user="Return ok=true and word='pong'.",
        output_model=Ping,
    )
    assert res1.ok is True
    assert res1.word.lower() == "pong"
    assert calls[0].input_tokens > 0

    # (b) tool_loop with MODEL_REASONING
    async def echo_fn(args: EchoArgs) -> dict[str, str]:
        return {"echo": args.text}

    echo_spec = ToolSpec(
        name="echo",
        description="Echo back the provided text.",
        args_model=EchoArgs,
        fn=echo_fn,
    )
    res2, records = await provider.tool_loop(
        agent="smoke_reasoning",
        model=settings.MODEL_REASONING,
        effort=settings.EFFORT_REASONING,
        system="Use the echo tool once and then answer.",
        user="Call echo with 'pong' once, then answer.",
        tools=[echo_spec],
        output_model=Ping,
        max_tool_calls=1,
        final_instruction="Return ok=true and word set to the echoed value.",
    )
    assert len(records) <= 1
    assert isinstance(res2, Ping)
