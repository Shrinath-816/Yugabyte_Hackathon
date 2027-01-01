"""Unit tests for the deterministic Gemini LLMProvider.tool_loop state machine (P2.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
import pytest

from app.config import get_settings
from app.llm.provider import LLMCall, LLMProvider, LLMRefusal, LLMSchemaError, ToolSpec


class _EchoArgs(BaseModel):
    text: str


class _Answer(BaseModel):
    value: str


@dataclass
class _UsageMetadata:
    prompt_token_count: int = 10
    cached_content_token_count: int = 0
    candidates_token_count: int = 5
    thoughts_token_count: int = 0


@dataclass
class _FakeFunctionCall:
    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass
class _FakePart:
    text: str | None = None
    function_call: _FakeFunctionCall | None = None


@dataclass
class _FakeContent:
    role: str
    parts: list[_FakePart] = field(default_factory=list)


@dataclass
class _FakeCandidate:
    finish_reason: str
    content: _FakeContent | None = None


@dataclass
class _FakeResp:
    candidates: list[_FakeCandidate]
    parsed: Any = None
    text: str | None = None
    usage_metadata: _UsageMetadata | None = None
    prompt_feedback: Any = None

    def __post_init__(self) -> None:
        if self.usage_metadata is None:
            self.usage_metadata = _UsageMetadata()


class _FakeAsyncModels:
    def __init__(self, script: list[_FakeResp]) -> None:
        self.script = list(script)
        self.requests: list[tuple[bool, list[Any]]] = []

    async def generate_content(self, *, model: str, contents: list[Any], config: Any) -> _FakeResp:
        is_parse = getattr(config, "response_schema", None) is not None
        self.requests.append((is_parse, list(contents)))
        return self.script.pop(0)


class _FakeAio:
    def __init__(self, script: list[_FakeResp]) -> None:
        self.models = _FakeAsyncModels(script)


class _FakeClient:
    def __init__(self, script: list[_FakeResp]) -> None:
        self.aio = _FakeAio(script)


def _make_provider(script: list[_FakeResp]) -> tuple[LLMProvider, _FakeClient, list[LLMCall]]:
    usage_calls: list[LLMCall] = []

    async def on_usage(call: LLMCall) -> None:
        usage_calls.append(call)

    client = _FakeClient(script)
    provider = LLMProvider(get_settings(), on_usage, client=client)
    return provider, client, usage_calls


def _echo_tool(fn=None) -> ToolSpec:
    async def default_fn(args: _EchoArgs) -> dict[str, Any]:
        return {"echo": args.text}

    return ToolSpec(
        name="echo",
        description="Echo text",
        args_model=_EchoArgs,
        fn=fn or default_fn,
    )


def _fc_resp(calls: list[tuple[str, str, dict[str, Any]]], finish_reason: str = "STOP") -> _FakeResp:
    parts = [_FakePart(function_call=_FakeFunctionCall(id=cid, name=name, args=args)) for cid, name, args in calls]
    return _FakeResp(candidates=[_FakeCandidate(finish_reason=finish_reason, content=_FakeContent(role="model", parts=parts))])


def _text_resp(text: str, finish_reason: str = "STOP") -> _FakeResp:
    return _FakeResp(candidates=[_FakeCandidate(finish_reason=finish_reason, content=_FakeContent(role="model", parts=[_FakePart(text=text)]))])


def _parse_resp(value: str | None, finish_reason: str = "STOP") -> _FakeResp:
    parsed = _Answer(value=value) if value is not None else None
    return _FakeResp(
        candidates=[_FakeCandidate(finish_reason=finish_reason, content=_FakeContent(role="model", parts=[]))],
        parsed=parsed,
    )


async def test_1_two_tool_uses_budget_one() -> None:
    provider, client, _ = _make_provider(
        [
            _fc_resp([("tu1", "echo", {"text": "first"}), ("tu2", "echo", {"text": "second"})]),
            _parse_resp("ok"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=1,
        final_instruction="finish",
    )
    assert ans.value == "ok"
    assert len(recs) == 2
    assert recs[0]["is_error"] is False
    assert recs[1]["is_error"] is True
    assert "budget" in recs[1]["output"].lower()
    assert [is_parse for is_parse, _ in client.aio.models.requests] == [False, True]


async def test_2_tool_raises_counts_toward_budget() -> None:
    async def boom(_args: _EchoArgs) -> dict[str, Any]:
        raise RuntimeError("kaboom")

    provider, client, _ = _make_provider(
        [
            _fc_resp([("tu1", "echo", {"text": "x"})]),
            _parse_resp("done"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool(boom)],
        output_model=_Answer,
        max_tool_calls=1,
        final_instruction="finish",
    )
    assert ans.value == "done"
    assert len(recs) == 1
    assert recs[0]["is_error"] is True
    assert "Tool error" in recs[0]["output"]
    assert [is_parse for is_parse, _ in client.aio.models.requests] == [False, True]


async def test_3_invalid_args() -> None:
    provider, _, _ = _make_provider(
        [
            _fc_resp([("tu1", "echo", {"wrong": 123})]),
            _text_resp("stopping"),
            _parse_resp("recovered"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=2,
        final_instruction="finish",
    )
    assert ans.value == "recovered"
    assert recs[0]["is_error"] is True
    assert "Invalid arguments" in recs[0]["output"]


async def test_4_unknown_tool_no_budget_used() -> None:
    provider, client, _ = _make_provider(
        [
            _fc_resp([("tu1", "mystery", {})]),
            _fc_resp([("tu2", "echo", {"text": "hi"})]),
            _parse_resp("ok"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=1,
        final_instruction="finish",
    )
    assert ans.value == "ok"
    assert recs[0]["is_error"] is True
    assert "Unknown tool" in recs[0]["output"]
    assert recs[1]["is_error"] is False
    assert [is_parse for is_parse, _ in client.aio.models.requests] == [False, False, True]


async def test_5_max_tokens_with_tool_use_truncates_and_goes_final() -> None:
    provider, client, _ = _make_provider(
        [
            _fc_resp([("tu1", "echo", {"text": "cut"})], finish_reason="MAX_TOKENS"),
            _parse_resp("final"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=3,
        final_instruction="finish",
    )
    assert ans.value == "final"
    assert recs[0]["is_error"] is True
    assert "Truncated" in recs[0]["output"]
    assert [is_parse for is_parse, _ in client.aio.models.requests] == [False, True]


async def test_6_refusal_mid_loop() -> None:
    provider, _, _ = _make_provider(
        [_FakeResp(candidates=[_FakeCandidate(finish_reason="SAFETY", content=_FakeContent(role="model"))])]
    )
    with pytest.raises(LLMRefusal):
        await provider.tool_loop(
            agent="investigator",
            model="gemini-3.8-flash",
            effort="medium",
            system="sys",
            user="go",
            tools=[_echo_tool()],
            output_model=_Answer,
            max_tool_calls=2,
            final_instruction="finish",
        )


async def test_7_final_schema_retry_and_failure() -> None:
    provider1, _, _ = _make_provider(
        [
            _text_resp("done"),
            _parse_resp(None, finish_reason="STOP"),
            _parse_resp(None, finish_reason="STOP"),
        ]
    )
    with pytest.raises(LLMSchemaError):
        await provider1.tool_loop(
            agent="investigator",
            model="gemini-3.8-flash",
            effort="medium",
            system="sys",
            user="go",
            tools=[_echo_tool()],
            output_model=_Answer,
            max_tool_calls=2,
            final_instruction="finish",
        )

    provider2, _, _ = _make_provider(
        [
            _text_resp("done"),
            _parse_resp(None, finish_reason="STOP"),
            _parse_resp("retry-ok", finish_reason="STOP"),
        ]
    )
    ans, _ = await provider2.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=2,
        final_instruction="finish",
    )
    assert ans.value == "retry-ok"


async def test_8_stops_at_max_turns() -> None:
    provider, client, _ = _make_provider(
        [
            _fc_resp([("u1", "unknown", {})]),
            _fc_resp([("u2", "unknown", {})]),
            _fc_resp([("u3", "unknown", {})]),
            _parse_resp("capped"),
        ]
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=1,
        final_instruction="finish",
    )
    assert ans.value == "capped"
    assert len(recs) == 3
    assert [is_parse for is_parse, _ in client.aio.models.requests] == [False, False, False, True]


async def test_9_messages_invariant_every_request() -> None:
    provider, client, usage_calls = _make_provider(
        [
            _fc_resp([("a1", "echo", {"text": "one"}), ("a2", "echo", {"text": "two"})]),
            _fc_resp([("b1", "echo", {"text": "three"})]),
            _parse_resp("invariant-ok"),
        ]
    )
    ans, _ = await provider.tool_loop(
        agent="investigator",
        model="gemini-3.8-flash",
        effort="medium",
        system="sys",
        user="go",
        tools=[_echo_tool()],
        output_model=_Answer,
        max_tool_calls=3,
        final_instruction="finish",
    )
    assert ans.value == "invariant-ok"
    assert len(usage_calls) == 3

    for _is_parse, contents in client.aio.models.requests:
        assert contents[-1].role == "user"
        pending_ids: list[str] = []
        for msg in contents:
            if msg.role == "model":
                pending_ids = [
                    p.function_call.id
                    for p in (msg.parts or [])
                    if getattr(p, "function_call", None) is not None
                ]
            elif msg.role == "user" and pending_ids:
                got_ids = [
                    p.function_response.id
                    for p in (msg.parts or [])
                    if getattr(p, "function_response", None) is not None
                ]
                assert pending_ids == got_ids
                pending_ids = []
        assert not pending_ids
