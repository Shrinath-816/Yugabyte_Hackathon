"""Direct Google GenAI (Gemini) SDK provider with deterministic tool_loop state machine (P2.4)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import time
from typing import Any, Awaitable, Callable, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import Settings

T = TypeVar("T", bound=BaseModel)

MAX_TOKENS = 16000

_EFFORT_TO_THINKING_BUDGET: dict[str, int] = {
    "low": 1024,
    "medium": 4096,
    "high": 8192,
}

_REFUSAL_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "MODEL_ARMOR",
    }
)


class LLMRefusal(Exception):
    """Raised when the model stops due to safety/policy refusal."""


class LLMSchemaError(Exception):
    """Raised when structured output parsing fails twice."""


class LLMApiError(Exception):
    """Wraps google.genai.errors.APIError."""


@dataclass
class LLMCall:
    """Usage and timing record emitted for every Gemini API request."""

    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: int
    stop_reason: str


UsageHook = Callable[[LLMCall], Awaitable[None]]


def _clean_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON schema dict compatible with Gemini FunctionDeclaration."""
    out: dict[str, Any] = {}
    for key, val in schema.items():
        if key in ("$schema", "additionalProperties"):
            continue
        if key == "properties" and isinstance(val, dict):
            out[key] = {k: _clean_json_schema(v) for k, v in val.items()}
        elif key == "$defs" and isinstance(val, dict):
            out[key] = {k: _clean_json_schema(v) for k, v in val.items()}
        elif key == "items" and isinstance(val, dict):
            out[key] = _clean_json_schema(val)
        elif key == "anyOf" and isinstance(val, list):
            out[key] = [_clean_json_schema(v) if isinstance(v, dict) else v for v in val]
        else:
            out[key] = val
    return out


@dataclass
class ToolSpec:
    """Tool definition converted to a Gemini FunctionDeclaration."""

    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[Any], Awaitable[dict[str, Any]]]

    def to_gemini_declaration(self) -> types.FunctionDeclaration:
        schema = _clean_json_schema(self.args_model.model_json_schema())
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            parameters_json_schema=schema,
        )


def _normalize_finish_reason(candidate: Any) -> str:
    fr = getattr(candidate, "finish_reason", None)
    if fr is None:
        return ""
    name = getattr(fr, "name", None)
    return str(name if name is not None else fr).upper()


def _extract_usage(agent: str, model: str, resp: Any, latency_ms: int, stop_reason: str) -> LLMCall:
    usage = getattr(resp, "usage_metadata", None)
    prompt_total = int(getattr(usage, "prompt_token_count", 0) or 0)
    cached = int(getattr(usage, "cached_content_token_count", 0) or 0)
    candidates = int(getattr(usage, "candidates_token_count", 0) or 0)
    thoughts = int(getattr(usage, "thoughts_token_count", 0) or 0)
    return LLMCall(
        agent=agent,
        model=model,
        input_tokens=max(0, prompt_total - cached),
        output_tokens=candidates + thoughts,
        cache_read_tokens=cached,
        cache_write_tokens=0,
        latency_ms=latency_ms,
        stop_reason=stop_reason,
    )


def _to_user_content(user: str | list[Any]) -> types.Content:
    if isinstance(user, str):
        return types.Content(role="user", parts=[types.Part.from_text(text=user)])
    parts: list[Any] = []
    for item in user:
        if isinstance(item, str):
            parts.append(types.Part.from_text(text=item))
        else:
            parts.append(item)
    return types.Content(role="user", parts=parts)


def _thinking_config(effort: str) -> types.ThinkingConfig:
    budget = _EFFORT_TO_THINKING_BUDGET.get(effort, _EFFORT_TO_THINKING_BUDGET["medium"])
    return types.ThinkingConfig(thinking_budget=budget)


def _is_prompt_blocked(resp: Any) -> bool:
    feedback = getattr(resp, "prompt_feedback", None)
    return bool(feedback is not None and getattr(feedback, "block_reason", None))


def _extract_function_calls(candidate: Any) -> list[Any]:
    content = getattr(candidate, "content", None)
    parts = getattr(content, "parts", None) or []
    calls: list[Any] = []
    for part in parts:
        fc = getattr(part, "function_call", None)
        if fc is not None:
            calls.append(fc)
    return calls


def _parse_structured_output(resp: Any, output_model: type[T]) -> T | None:
    parsed = getattr(resp, "parsed", None)
    if isinstance(parsed, output_model):
        return parsed
    if isinstance(parsed, dict):
        return output_model.model_validate(parsed)
    text = getattr(resp, "text", None)
    if isinstance(text, str) and text.strip():
        return output_model.model_validate_json(text)
    return None


class LLMProvider:
    """Wrapper around google.genai.Client for Gemini structured outputs and tool loops."""

    def __init__(self, settings: Settings, on_usage: UsageHook, client: Any = None) -> None:
        self.settings = settings
        self.on_usage = on_usage
        if client is not None:
            self.client = client
        else:
            api_key = settings.GEMINI_API_KEY or None
            self.client = genai.Client(api_key=api_key)

    async def _final_parse(
        self,
        *,
        agent: str,
        model: str,
        effort: str,
        system: str,
        contents: list[types.Content],
        output_model: type[T],
        gemini_tools: list[types.Tool] | None = None,
    ) -> T:
        """Run generate_content with response_schema up to 2 identical attempts."""
        config_kwargs: dict[str, Any] = {
            "system_instruction": system,
            "max_output_tokens": MAX_TOKENS,
            "response_mime_type": "application/json",
            "response_schema": output_model,
            "thinking_config": _thinking_config(effort),
        }
        if gemini_tools is not None:
            config_kwargs["tools"] = gemini_tools
            config_kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode.NONE
                )
            )
        config = types.GenerateContentConfig(**config_kwargs)

        for _try_no in (1, 2):
            t0 = time.perf_counter()
            try:
                resp = await self.client.aio.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
            except genai_errors.APIError as exc:
                raise LLMApiError(f"Gemini API error: {type(exc).__name__}: {exc}") from exc

            latency_ms = int((time.perf_counter() - t0) * 1000)

            if _is_prompt_blocked(resp):
                await self.on_usage(_extract_usage(agent, model, resp, latency_ms, "SAFETY"))
                raise LLMRefusal(f"Model refused structured output for agent={agent}")

            candidates = getattr(resp, "candidates", None) or []
            candidate = candidates[0] if candidates else None
            finish_reason = _normalize_finish_reason(candidate) if candidate is not None else ""
            await self.on_usage(_extract_usage(agent, model, resp, latency_ms, finish_reason))

            if finish_reason in _REFUSAL_FINISH_REASONS:
                raise LLMRefusal(f"Model refused structured output for agent={agent} ({finish_reason})")

            if finish_reason == "STOP":
                try:
                    parsed = _parse_structured_output(resp, output_model)
                except (ValidationError, ValueError, json.JSONDecodeError):
                    parsed = None
                if parsed is not None:
                    return parsed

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
        contents = [_to_user_content(user)]
        return await self._final_parse(
            agent=agent,
            model=model,
            effort=effort,
            system=system,
            contents=contents,
            output_model=output_model,
            gemini_tools=None,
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
        """Run the deterministic tool_loop state machine followed by a final structured call."""
        spec_map = {spec.name: spec for spec in tools}
        declarations = [spec.to_gemini_declaration() for spec in tools]
        gemini_tools = [types.Tool(function_declarations=declarations)]
        config = types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=MAX_TOKENS,
            tools=gemini_tools,
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode.AUTO
                )
            ),
            thinking_config=_thinking_config(effort),
        )

        contents: list[types.Content] = [_to_user_content(user)]
        calls = 0
        turns = 0
        records: list[dict[str, Any]] = []
        final_appended = False
        max_turns = max_tool_calls + 2

        while turns < max_turns:
            t0 = time.perf_counter()
            try:
                resp = await self.client.aio.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
            except genai_errors.APIError as exc:
                raise LLMApiError(f"Gemini API error: {type(exc).__name__}: {exc}") from exc

            turns += 1
            latency_ms = int((time.perf_counter() - t0) * 1000)

            if _is_prompt_blocked(resp):
                await self.on_usage(_extract_usage(agent, model, resp, latency_ms, "SAFETY"))
                raise LLMRefusal(f"Model refused tool loop for agent={agent}")

            candidates = getattr(resp, "candidates", None) or []
            candidate = candidates[0] if candidates else None
            finish_reason = _normalize_finish_reason(candidate) if candidate is not None else ""
            await self.on_usage(_extract_usage(agent, model, resp, latency_ms, finish_reason))

            if finish_reason in _REFUSAL_FINISH_REASONS:
                raise LLMRefusal(f"Model refused tool loop for agent={agent} ({finish_reason})")

            if candidate is None or getattr(candidate, "content", None) is None:
                break

            contents.append(candidate.content)

            fn_calls = _extract_function_calls(candidate)
            if not fn_calls:
                break

            result_parts: list[types.Part] = []
            truncated = finish_reason == "MAX_TOKENS"
            for fc in fn_calls:
                fc_name = str(getattr(fc, "name", "") or "")
                raw_args = getattr(fc, "args", None)
                fc_args = dict(raw_args) if isinstance(raw_args, dict) else {}
                fc_id = getattr(fc, "id", None)

                t_tool = time.perf_counter()
                out: dict[str, Any] | None = None
                err: str | None = None
                if truncated:
                    err = "Truncated tool call; not executed."
                elif calls >= max_tool_calls:
                    err = "Tool budget exhausted. Do not call more tools."
                elif fc_name not in spec_map:
                    err = f"Unknown tool {fc_name}."
                else:
                    calls += 1
                    spec = spec_map[fc_name]
                    try:
                        args = spec.args_model.model_validate(fc_args)
                        out = await spec.fn(args)
                    except ValidationError as exc:
                        err = f"Invalid arguments: {exc.errors()[:3]}"
                    except Exception as exc:
                        err = f"Tool error: {type(exc).__name__}: {str(exc)[:300]}"

                tool_ms = int((time.perf_counter() - t_tool) * 1000)
                if err is not None:
                    content_str = err
                    response_payload: dict[str, Any] = {"error": err}
                else:
                    content_str = json.dumps(out, sort_keys=True, default=str)[:4000]
                    response_payload = {"result": content_str}

                result_parts.append(
                    types.Part.from_function_response(
                        name=fc_name,
                        response=response_payload,
                        id=fc_id,
                    )
                )
                records.append(
                    {
                        "name": fc_name,
                        "input": fc_args,
                        "output": content_str[:2000],
                        "is_error": err is not None,
                        "ms": tool_ms,
                    }
                )

            if calls >= max_tool_calls or truncated or turns == max_turns:
                result_parts.append(types.Part.from_text(text=final_instruction))
                contents.append(types.Content(role="user", parts=result_parts))
                final_appended = True
                break

            contents.append(types.Content(role="user", parts=result_parts))

        if not final_appended:
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=final_instruction)])
            )

        parsed = await self._final_parse(
            agent=agent,
            model=model,
            effort=effort,
            system=system,
            contents=contents,
            output_model=output_model,
            gemini_tools=gemini_tools,
        )
        return parsed, records
