"""Triage agent node (P3.5)."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.nodes.common import deps_of, record_step
from app.agents.schemas import TriageOut
from app.agents.state import TicketState

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "triage.md"


async def triage_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Classify product area, severity, entities, and generic symptom statement."""
    t0 = time.perf_counter()
    deps = deps_of(config)
    system = _PROMPT_PATH.read_text(encoding="utf-8")
    user = f"Subject: {state['subject']}\n\nBody: {state['body']}"

    out: TriageOut = await deps.llm.structured(
        agent="triage",
        model=deps.settings.MODEL_FAST,
        effort=deps.settings.EFFORT_FAST,
        system=system,
        user=user,
        output_model=TriageOut,
    )
    triage_data = out.model_dump()
    step_patch = await record_step(
        state,
        deps,
        agent="triage",
        model=deps.settings.MODEL_FAST,
        reasoning=triage_data["symptom_statement"],
        plan=[
            "Read support ticket subject and body",
            f"Classify as {triage_data['product_area']} ({triage_data['severity']})",
        ],
        output=triage_data,
        tool_calls=[],
        meko_calls=[],
        t0=t0,
    )
    return {"triage": triage_data, **step_patch}
