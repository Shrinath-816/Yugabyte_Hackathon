"""Direct Anthropic SDK provider with deterministic tool_loop state machine (P2.4)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import time
from typing import Any, Awaitable, Callable, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings

T = TypeVar("T", bound=BaseModel)

MAX_TOKENS = 16000


class LLMRefusal(Exception):
    """Raised when the model returns stop_reason='refusal'."""


class LLMSchemaError(Exception):
    """Raised when structured output parsing fails twice."""


class LLMApiError(Exception):
    """Wraps anthropic.APIError after SDK built-in retries are exhausted."""


@dataclass
class LLMCall:
    """Usage and timing record emitted for every Anthropic API request."""

    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: int
    stop_reason: str


UsageHook = Callable[[LLMCall], Awaitable[None]]


def _strictify_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Ensure every object node has additionalProperties=False and all properties required."""
    out = dict(schema)
    if out.get("type") == "object" or "properties" in out:
        props = out.get("properties")
        if isinstance(props, dict):
            out["properties"] = {k: _strictify_schema(v) for k, v in props.items()}
            out["required"] = list(props.keys())
        out["additionalProperties"] = False
    defs = out.get("$defs")
    if isinstance(defs, dict):
        out["$defs"] = {k: _strictify_schema(v) for k, v in defs.items()}
    items = out.get("items")
    if isinstance(items, dict):
        out["items"] = _strictify_schema(items)
    any_of = out.get("anyOf")
    if isinstance(any_of, list):
        out["anyOf"] = [_strictify_schema(v) if isinstance(v, dict) else v for v in any_of]
    return out


@dataclass
class ToolSpec:
    """Strict tool definition passed to Anthropic messages API."""

    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[Any], Awaitable[dict[str, Any]]]

    def to_anthropic_tool(self) -> dict[str, Any]:
        schema = _strictify_schema(self.args_model.model_json_schema())
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": schema,
            "strict": True,
        }


def _extract_usage(agent: str, model: str, resp: Any, latency_ms: int) -> LLMCall:
    usage = resp.usage
    return LLMCall(
        agent=agent,
        model=model,
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        cache_read_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        cache_write_tokens=int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
        latency_ms=latency_ms,
        stop_reason=str(getattr(resp, "stop_reason", "") or ""),
    )


class LLMProvider:
    """Wrapper around anthropic.AsyncAnthropic with no temperature or forced tool_choice."""

    def __init__(self, settings: Settings, on_usage: UsageHook, client: Any = None) -> None:
        self.settings = settings
        self.on_usage = on_usage
        if client is not None:
            self.client = client
        else:
            api_key = settings.ANTHROPIC_API_KEY or None
            self.client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=3)

    async def _final_parse(
        self,
        *,
        agent: str,
        model: str,
        effort: str,
        system: str,
        messages: list[dict[str, Any]],
        output_model: type[T],
        tool_defs: list[dict[str, Any]] | None = None,
    ) -> T:
        """Run messages.parse up to 2 identical attempts; raise LLMRefusal / LLMSchemaError / LLMApiError."""
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": messages,
            "output_format": output_model,
            "output_config": {"effort": effort},
        }
        if tool_defs is not None:
            kwargs["tools"] = tool_defs
            kwargs["tool_choice"] = {"type": "none"}

        for _try_no in (1, 2):
            t0 = time.perf_counter()
            try:
                resp = await self.client.messages.parse(**kwargs)
            except anthropic.APIError as exc:
                raise LLMApiError(f"Anthropic API error: {type(exc).__name__}: {exc}") from exc
            except ValidationError:
                continue

            latency_ms = int((time.perf_counter() - t0) * 1000)
            await self.on_usage(_extract_usage(agent, model, resp, latency_ms))

            if resp.stop_reason == "refusal":
                raise LLMRefusal(f"Model refused structured output for agent={agent}")
            if resp.stop_reason == "end_turn" and resp.parsed_output is not None:
                return resp.parsed_output

        raise LLMSchemaError(f"Structured output failed twice for agent={agent}")

    async def structured(
        self,
        *,
        agent: str,
        model: str,
        effort: str,
        system: str,
        user: str | list[Any],
        output_model: type[T],
    ) -> T:
        """Request a single structured output matching output_model."""
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        return await self._final_parse(
            agent=agent,
            model=model,
            effort=effort,
            system=system,
            messages=messages,
            output_model=output_model,
            tool_defs=None,
        )

    async def tool_loop(
        self,
        *,
        agent: str,
        model: str,
        effort: str,
        system: str,
        user: str | list[Any],
        tools: list[ToolSpec],
        output_model: type[T],
        max_tool_calls: int,
        final_instruction: str,
    ) -> tuple[T, list[dict[str, Any]]]:
        """Run the deterministic tool_loop state machine followed by a final parse call."""
        spec_map = {spec.name: spec for spec in tools}
        tool_defs = [spec.to_anthropic_tool() for spec in tools]
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        calls = 0
        turns = 0
        records: list[dict[str, Any]] = []
        final_appended = False
        max_turns = max_tool_calls + 2

        while turns < max_turns:
            t0 = time.perf_counter()
            try:
                resp = await self.client.messages.create(
                    model=model,
                    max_tokens=MAX_TOKENS,
                    system=system,
                    messages=messages,
                    tools=tool_defs,
                    output_config={"effort": effort},
                )
            except anthropic.APIError as exc:
                raise LLMApiError(f"Anthropic API error: {type(exc).__name__}: {exc}") from exc

            turns += 1
            latency_ms = int((time.perf_counter() - t0) * 1000)
            await self.on_usage(_extract_usage(agent, model, resp, latency_ms))

            messages.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason == "refusal":
                raise LLMRefusal(f"Model refused tool loop for agent={agent}")

            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                break

            results: list[dict[str, Any]] = []
            for b in tool_uses:
                t_tool = time.perf_counter()
                out: dict[str, Any] | None = None
                err: str | None = None
                if resp.stop_reason != "tool_use":
                    err = "Truncated tool call; not executed."
                elif calls >= max_tool_calls:
                    err = "Tool budget exhausted. Do not call more tools."
                elif b.name not in spec_map:
                    err = f"Unknown tool {b.name}."
                else:
                    calls += 1
                    spec = spec_map[b.name]
                    try:
                        args = spec.args_model.model_validate(b.input)
                        out = await spec.fn(args)
                    except ValidationError as exc:
                        err = f"Invalid arguments: {exc.errors()[:3]}"
                    except Exception as exc:
                        err = f"Tool error: {type(exc).__name__}: {str(exc)[:300]}"

                tool_ms = int((time.perf_counter() - t_tool) * 1000)
                content = err if err is not None else json.dumps(out, sort_keys=True, default=str)[:4000]
                result_block: dict[str, Any] = {
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": content,
                }
                if err is not None:
                    result_block["is_error"] = True
                results.append(result_block)
                records.append(
                    {
                        "name": b.name,
                        "input": b.input,
                        "output": content[:2000],
                        "is_error": err is not None,
                        "ms": tool_ms,
                    }
                )

            if calls >= max_tool_calls or resp.stop_reason != "tool_use" or turns == max_turns:
                results.append({"type": "text", "text": final_instruction})
                messages.append({"role": "user", "content": results})
                final_appended = True
                break

            messages.append({"role": "user", "content": results})

        if not final_appended:
            messages.append({"role": "user", "content": final_instruction})

        parsed = await self._final_parse(
            agent=agent,
            model=model,
            effort=effort,
            system=system,
            messages=messages,
            output_model=output_model,
            tool_defs=tool_defs,
        )
        return parsed, records
