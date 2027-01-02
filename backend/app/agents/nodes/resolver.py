"""Resolver agent node applying the proposed fix and drafting a customer reply (P3.5)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.nodes.common import deps_of, record_step
from app.agents.schemas import ResolverOut
from app.agents.state import TicketState

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "resolver.md"


async def resolver_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Execute the proposed remediation action and draft a plain-language reply."""
    t0 = time.perf_counter()
    deps = deps_of(config)

    inv = state["investigation"]
    params = {p["name"]: p["value"] for p in inv.get("action_params", [])}
    fix_result = deps.tw.apply_fix(inv["proposed_action"], params)
    attempts = int(state.get("attempts", 0)) + 1

    system = _PROMPT_PATH.read_text(encoding="utf-8")
    user = (
        f"Ticket subject: {state['subject']}\n"
        f"Ticket body: {state['body']}\n\n"
        f"Investigation summary: {inv.get('root_cause_summary', '')}\n"
        f"Fix execution result: {json.dumps(fix_result, default=str)}"
    )
    out: ResolverOut = await deps.llm.structured(
        agent="resolver",
        model=deps.settings.MODEL_FAST,
        effort=deps.settings.EFFORT_FAST,
        system=system,
        user=user,
        output_model=ResolverOut,
    )

    meko_calls: list[dict[str, Any]] = []
    if deps.settings.ARTIFACTS_ENABLED and state.get("arm") == "meko":
        payload_b64 = base64.b64encode(
            json.dumps({"reply": out.customer_reply, "fix_result": fix_result}).encode("utf-8")
        ).decode("ascii")
        await deps.meko.artifact_put(
            filename=f"{state['run_id']}-reply-{attempts}.json",
            content_base64=payload_b64,
            content_type="application/json",
            conversation_id=state["conversation_id"],
            datapack_id=state["datapack_id"],
            agent_id="resolver",
        )
        meko_calls.append({"tool": "artifact_put", "name": f"{state['run_id']}-reply-{attempts}.json"})

    tool_calls = [
        {
            "name": "apply_fix",
            "input": {"action": inv["proposed_action"], "params": params},
            "output": json.dumps(fix_result, default=str),
            "is_error": not fix_result.get("applied", False),
            "ms": 0,
        }
    ]
    step_patch = await record_step(
        state,
        deps,
        agent="resolver",
        model=deps.settings.MODEL_FAST,
        reasoning=f"Applied {inv['proposed_action']} (applied={fix_result.get('applied')}) and drafted reply.",
        plan=[f"Apply {inv['proposed_action']}", "Draft plain-language customer reply"],
        output={"fix_result": fix_result, "customer_reply": out.customer_reply},
        tool_calls=tool_calls,
        meko_calls=meko_calls,
        t0=t0,
    )
    return {
        "fix_result": fix_result,
        "attempts": attempts,
        "reply": out.customer_reply,
        **step_patch,
    }
