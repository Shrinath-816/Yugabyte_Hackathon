"""Deterministic Verifier node grading the applied fix via the simulator (P3.5)."""

from __future__ import annotations

import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.nodes.common import deps_of, record_step
from app.agents.state import TicketState


async def verifier_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Check ticket resolution deterministically without calling an LLM."""
    t0 = time.perf_counter()
    deps = deps_of(config)

    resolved = bool(deps.tw.check_resolved())
    attempts = int(state.get("attempts", 0))
    failed_fixes = list(state.get("failed_fixes") or [])
    recalled_fix_failed = bool(state.get("recalled_fix_failed", False))

    if not resolved:
        inv = state["investigation"]
        param_sources = inv.get("param_sources") or [
            {"name": p["name"], "source": f"literal:{p['value']}"}
            for p in inv.get("action_params", [])
        ]
        failed_expr = f"{inv['proposed_action']}({', '.join(ps['name'] + '=' + ps['source'] for ps in param_sources)})"
        failed_fixes.append(failed_expr)
        if attempts == 1 and state.get("reused"):
            recalled_fix_failed = True

    if resolved:
        route = "done"
    elif attempts < deps.settings.MAX_ATTEMPTS:
        route = "retry"
    else:
        route = "escalate"

    reasoning = f"Simulator check_resolved={resolved} on attempt {attempts} -> route={route}."
    step_patch = await record_step(
        state,
        deps,
        agent="verifier",
        model=None,
        reasoning=reasoning,
        plan=["Verify applied fix against simulator", f"Route -> {route}"],
        output={"resolved": resolved, "route": route, "failed_fixes": failed_fixes},
        tool_calls=[
            {
                "name": "check_resolved",
                "input": {},
                "output": str(resolved),
                "is_error": False,
                "ms": 0,
            }
        ],
        meko_calls=[],
        t0=t0,
    )
    return {
        "resolved": resolved,
        "failed_fixes": failed_fixes,
        "recalled_fix_failed": recalled_fix_failed,
        "route": route,
        **step_patch,
    }
