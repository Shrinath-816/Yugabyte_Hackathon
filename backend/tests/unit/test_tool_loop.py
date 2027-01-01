"""Unit tests for the deterministic LLMProvider.tool_loop state machine (P2.4)."""

from __future__ import annotations

from dataclasses import dataclass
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
class _Usage:
    input_tokens: int = 10
    output_tokens: int = 5
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class _ToolUseBlock:
    id: str
    name: str
    input: dict[str, Any]
    type: str = "tool_use"


@dataclass
class _TextBlock:
    text: str
    type: str = "text"


@dataclass
class _Resp:
    stop_reason: str
    content: list[Any]
    parsed_output: Any = None
    usage: _Usage | None = None

    def __post_init__(self) -> None:
        if self.usage is None:
            self.usage = _Usage()


class _FakeMessages:
    def __init__(self, create_script: list[_Resp], parse_script: list[_Resp]) -> None:
        self.create_script = list(create_script)
        self.parse_script = list(parse_script)
        self.requests: list[tuple[str, list[dict[str, Any]]]] = []

    async def create(self, **kwargs: Any) -> _Resp:
        # Snapshot messages before caller mutates list later
        self.requests.append(("create", [dict(m) for m in kwargs["messages"]]))
        return self.create_script.pop(0)

    async def parse(self, **kwargs: Any) -> _Resp:
        self.requests.append(("parse", [dict(m) for m in kwargs["messages"]]))
        return self.parse_script.pop(0)


class _FakeClient:
    def __init__(self, create_script: list[_Resp], parse_script: list[_Resp]) -> None:
        self.messages = _FakeMessages(create_script, parse_script)


def _make_provider(create_script: list[_Resp], parse_script: list[_Resp]) -> tuple[LLMProvider, _FakeClient, list[LLMCall]]:
    usage_calls: list[LLMCall] = []

    async def on_usage(call: LLMCall) -> None:
        usage_calls.append(call)

    client = _FakeClient(create_script, parse_script)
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


async def test_1_two_tool_uses_budget_one() -> None:
    provider, client, _ = _make_provider(
        create_script=[
            _Resp(
                stop_reason="tool_use",
                content=[
                    _ToolUseBlock(id="tu1", name="echo", input={"text": "first"}),
                    _ToolUseBlock(id="tu2", name="echo", input={"text": "second"}),
                ],
            )
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="ok"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    assert len(client.messages.requests) == 2  # 1 create + 1 parse


async def test_2_tool_raises_counts_toward_budget() -> None:
    async def boom(_args: _EchoArgs) -> dict[str, Any]:
        raise RuntimeError("kaboom")

    provider, client, _ = _make_provider(
        create_script=[
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="tu1", name="echo", input={"text": "x"})]),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="done"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    # Budget exhausted -> went straight to FINAL parse
    assert [kind for kind, _ in client.messages.requests] == ["create", "parse"]


async def test_3_invalid_args() -> None:
    provider, _, _ = _make_provider(
        create_script=[
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="tu1", name="echo", input={"wrong": 123})]),
            _Resp(stop_reason="end_turn", content=[_TextBlock(text="stopping")]),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="recovered"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
        create_script=[
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="tu1", name="mystery", input={})]),
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="tu2", name="echo", input={"text": "hi"})]),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="ok"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    assert [kind for kind, _ in client.messages.requests] == ["create", "create", "parse"]


async def test_5_max_tokens_with_tool_use_truncates_and_goes_final() -> None:
    provider, client, _ = _make_provider(
        create_script=[
            _Resp(stop_reason="max_tokens", content=[_ToolUseBlock(id="tu1", name="echo", input={"text": "cut"})]),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="final"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    assert [kind for kind, _ in client.messages.requests] == ["create", "parse"]


async def test_6_refusal_mid_loop() -> None:
    provider, _, _ = _make_provider(
        create_script=[_Resp(stop_reason="refusal", content=[])],
        parse_script=[],
    )
    with pytest.raises(LLMRefusal):
        await provider.tool_loop(
            agent="investigator",
            model="claude-sonnet-5-6",
            effort="medium",
            system="sys",
            user="go",
            tools=[_echo_tool()],
            output_model=_Answer,
            max_tool_calls=2,
            final_instruction="finish",
        )


async def test_7_final_schema_retry_and_failure() -> None:
    # Fail twice -> LLMSchemaError
    provider1, _, _ = _make_provider(
        create_script=[_Resp(stop_reason="end_turn", content=[_TextBlock(text="done")])],
        parse_script=[
            _Resp(stop_reason="schema_enforcement_failed", content=[], parsed_output=None),
            _Resp(stop_reason="schema_enforcement_failed", content=[], parsed_output=None),
        ],
    )
    with pytest.raises(LLMSchemaError):
        await provider1.tool_loop(
            agent="investigator",
            model="claude-sonnet-5-6",
            effort="medium",
            system="sys",
            user="go",
            tools=[_echo_tool()],
            output_model=_Answer,
            max_tool_calls=2,
            final_instruction="finish",
        )

    # Fail once then succeed -> returns parsed answer
    provider2, _, _ = _make_provider(
        create_script=[_Resp(stop_reason="end_turn", content=[_TextBlock(text="done")])],
        parse_script=[
            _Resp(stop_reason="schema_enforcement_failed", content=[], parsed_output=None),
            _Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="retry-ok")),
        ],
    )
    ans, _ = await provider2.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    # max_tool_calls=1 -> MAX_TURNS=3. Unknown tool doesn't consume call budget, so loop hits MAX_TURNS.
    provider, client, _ = _make_provider(
        create_script=[
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="u1", name="unknown", input={})]),
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="u2", name="unknown", input={})]),
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="u3", name="unknown", input={})]),
            _Resp(stop_reason="tool_use", content=[_ToolUseBlock(id="u4", name="unknown", input={})]),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="capped"))],
    )
    ans, recs = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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
    assert [kind for kind, _ in client.messages.requests] == ["create", "create", "create", "parse"]


async def test_9_messages_invariant_every_request() -> None:
    provider, client, usage_calls = _make_provider(
        create_script=[
            _Resp(
                stop_reason="tool_use",
                content=[
                    _ToolUseBlock(id="a1", name="echo", input={"text": "one"}),
                    _ToolUseBlock(id="a2", name="echo", input={"text": "two"}),
                ],
            ),
            _Resp(
                stop_reason="tool_use",
                content=[_ToolUseBlock(id="b1", name="echo", input={"text": "three"})],
            ),
        ],
        parse_script=[_Resp(stop_reason="end_turn", content=[], parsed_output=_Answer(value="invariant-ok"))],
    )
    ans, _ = await provider.tool_loop(
        agent="investigator",
        model="claude-sonnet-5-6",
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

    for _kind, msgs in client.messages.requests:
        assert msgs[-1]["role"] == "user"
        pending_tool_ids: set[str] = set()
        for msg in msgs:
            content = msg["content"]
            if msg["role"] == "assistant" and isinstance(content, list):
                pending_tool_ids = {b.id for b in content if getattr(b, "type", None) == "tool_use"}
            elif msg["role"] == "user" and isinstance(content, list):
                got_ids = {b["tool_use_id"] for b in content if isinstance(b, dict) and b.get("type") == "tool_result"}
                assert pending_tool_ids == got_ids
                pending_tool_ids = set()
        assert not pending_tool_ids
