"""Shared node dependencies and step-recording helper (P3.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import time
from typing import Any

from app.agents.state import TicketState
from app.config import Settings
from app.llm.provider import LLMCall, LLMProvider
from app.meko.client import MekoClient
from app.meko.null import NullMeko
from app.sim.world import TicketWorld


@dataclass
class Deps:
    """Runtime dependencies injected into LangGraph nodes via config['configurable']['deps']."""

    settings: Settings
    llm: LLMProvider
    meko: MekoClient | NullMeko
    tw: TicketWorld
    repo: Any
    events: Any
    usage_acc: list[LLMCall] = field(default_factory=list)
    step_usage_start: int = 0


def deps_of(config: Any) -> Deps:
    """Extract Deps from a LangGraph RunnableConfig."""
    return config["configurable"]["deps"]


async def record_step(
    state: TicketState,
    deps: Deps,
    *,
    agent: str,
    model: str | None,
    reasoning: str,
    plan: list[str],
    output: dict[str, Any],
    tool_calls: list[dict[str, Any]],
    meko_calls: list[dict[str, Any]],
    t0: float,
) -> dict[str, Any]:
    """Persist a step row, emit step_finished SSE event, and log/buffer the Meko turn."""
    seq = int(state.get("step_seq", 0))
    step_calls = deps.usage_acc[deps.step_usage_start :]
    deps.step_usage_start = len(deps.usage_acc)

    in_tokens = sum(c.input_tokens for c in step_calls)
    out_tokens = sum(c.output_tokens for c in step_calls)
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    await deps.repo.add_step(
        run_id=state["run_id"],
        seq=seq,
        agent=agent,
        model=model,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        latency_ms=latency_ms,
        tool_calls=tool_calls,
        meko_calls=meko_calls,
        reasoning=reasoning,
        plan=plan,
        output=output,
    )

    if deps.events is not None:
        deps.events.publish(
            state["run_id"],
            {
                "type": "step_finished",
                "agent": agent,
                "seq": seq,
                "model": model,
                "input_tokens": in_tokens,
                "output_tokens": out_tokens,
                "latency_ms": latency_ms,
                "tool_calls_count": len(tool_calls),
                "meko_calls_count": len(meko_calls),
                "summary": reasoning[:240],
            },
        )

    short_input = f"[{agent}] {state.get('ticket_id', '')}: {state.get('subject', '')[:200]}".strip()
    output_str = json.dumps(output, default=str)[:4000]
    patch: dict[str, Any] = {"step_seq": seq + 1}

    if deps.settings.TURN_LOGGING == "full":
        await deps.meko.conversation_add_message(
            conversation_id=state["conversation_id"],
            agent_id="supervisor",
            datapack_id=state["datapack_id"],
            input=short_input,
            output=output_str,
            reasoning=reasoning,
            plan=plan,
        )
    else:
        buf = list(state.get("turn_buffer") or [])
        buf.append(
            {
                "agent": agent,
                "input": short_input,
                "output": output_str,
                "reasoning": reasoning,
                "plan": plan,
            }
        )
        patch["turn_buffer"] = buf

    return patch
