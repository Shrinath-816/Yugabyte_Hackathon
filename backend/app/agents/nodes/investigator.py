"""Investigator agent node supporting confirm-before-reuse and full tool loop (P3.5)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import time
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from app.agents.nodes.common import deps_of, record_step
from app.agents.schemas import InvestigationOut
from app.agents.state import TicketState
from app.llm.provider import ToolSpec

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

FINAL_INSTRUCTION = (
    "Return your final answer. root_cause_summary must be generic (no customer identifiers). "
    "confirm_with = the diagnostic that returned 'fail'. action_params = concrete values for "
    "this customer. param_sources = for each param, 'account.<field>' if its value comes from "
    "the account, else 'literal:<value>'."
)


class _SearchLogsArgs(BaseModel):
    query: str
    limit: int = Field(default=20)


class _EmptyArgs(BaseModel):
    pass


class _RecentDeploysArgs(BaseModel):
    service: str = Field(default="")


class _DiagnosticArgs(BaseModel):
    name: str


class _KBSearchArgs(BaseModel):
    query: str


def _build_tools(state: TicketState, deps: Any) -> list[ToolSpec]:
    async def _search_logs(args: _SearchLogsArgs) -> dict[str, Any]:
        return {"logs": deps.tw.search_logs(args.query, limit=args.limit)}

    async def _get_account(_args: _EmptyArgs) -> dict[str, Any]:
        return deps.tw.get_account()

    async def _get_feature_flags(_args: _EmptyArgs) -> dict[str, Any]:
        return {"flags": deps.tw.get_feature_flags()}

    async def _get_recent_deploys(args: _RecentDeploysArgs) -> dict[str, Any]:
        return {"deploys": deps.tw.get_recent_deploys(args.service)}

    async def _get_service_status(_args: _EmptyArgs) -> dict[str, Any]:
        return {"services": deps.tw.get_service_status()}

    async def _run_diagnostic(args: _DiagnosticArgs) -> dict[str, Any]:
        return deps.tw.run_diagnostic(args.name)

    async def _kb_search(args: _KBSearchArgs) -> dict[str, Any]:
        hits = await deps.meko.knowledgebase_search(
            query=args.query,
            datapack_id=state["datapack_id"],
            conversation_id=state["conversation_id"],
            limit=3,
        )
        return {"hits": [{"id": h.id, "text": h.text, "score": h.score} for h in hits]}

    return [
        ToolSpec(
            name="search_logs",
            description="Search ticket logs by keyword query.",
            args_model=_SearchLogsArgs,
            fn=_search_logs,
        ),
        ToolSpec(
            name="get_account",
            description="Fetch public customer account details for the bound ticket.",
            args_model=_EmptyArgs,
            fn=_get_account,
        ),
        ToolSpec(
            name="get_feature_flags",
            description="Fetch feature flags enabled for the customer account.",
            args_model=_EmptyArgs,
            fn=_get_feature_flags,
        ),
        ToolSpec(
            name="get_recent_deploys",
            description="Fetch recent deployments, optionally filtered by service name.",
            args_model=_RecentDeploysArgs,
            fn=_get_recent_deploys,
        ),
        ToolSpec(
            name="get_service_status",
            description="Fetch current operational status of platform services.",
            args_model=_EmptyArgs,
            fn=_get_service_status,
        ),
        ToolSpec(
            name="run_diagnostic",
            description="Run a named diagnostic check from the Diagnostics Catalog.",
            args_model=_DiagnosticArgs,
            fn=_run_diagnostic,
        ),
        ToolSpec(
            name="knowledgebase_search",
            description="Search the Acme Cloud knowledge base catalogs and runbooks.",
            args_model=_KBSearchArgs,
            fn=_kb_search,
        ),
    ]


async def investigator_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Investigate the ticket using confirm-before-reuse or full tool loop (always MODEL_REASONING)."""
    t0 = time.perf_counter()
    deps = deps_of(config)

    mode = state.get("mode", "full")
    attempts = int(state.get("attempts", 0))
    hypothesis = state.get("hypothesis")
    memory_contradicted = bool(state.get("memory_contradicted", False))
    reused = bool(state.get("reused", False))
    kb_searches = int(state.get("kb_searches", 0))
    contradiction_note = ""
    tool_records: list[dict[str, Any]] = []
    meko_calls: list[dict[str, Any]] = []
    out: InvestigationOut | None = None

    user_text = f"Subject: {state['subject']}\n\nBody: {state['body']}"

    # Confirm path (possible only on attempt 1 with a strong Scout hypothesis)
    if mode == "confirm" and attempts == 0 and hypothesis and hypothesis.get("confirm_with"):
        diag_name = hypothesis["confirm_with"]
        diag = deps.tw.run_diagnostic(diag_name)
        tool_records.append(
            {
                "name": "run_diagnostic",
                "input": {"name": diag_name},
                "output": json.dumps(diag, default=str)[:2000],
                "is_error": "error" in diag,
                "ms": 0,
            }
        )
        if diag.get("status") != "fail":
            memory_contradicted = True
            mode = "full"
            contradiction_note = (
                f"A recalled memory suggested '{hypothesis.get('cause')}' but its diagnostic "
                f"{diag_name} passed, so that hypothesis is rejected."
            )
        else:
            account = deps.tw.get_account()
            tool_records.append(
                {
                    "name": "get_account",
                    "input": {},
                    "output": json.dumps(account, default=str)[:2000],
                    "is_error": False,
                    "ms": 0,
                }
            )
            template = (_PROMPTS_DIR / "investigator_confirm.md").read_text(encoding="utf-8")
            system = template.format(
                memory_text=hypothesis["text"],
                diag=json.dumps(diag, default=str),
                account_json=json.dumps(account, default=str),
            )
            out = await deps.llm.structured(
                agent="investigator",
                model=deps.settings.MODEL_REASONING,
                effort=deps.settings.EFFORT_REASONING,
                system=system,
                user=user_text,
                output_model=InvestigationOut,
            )
            reused = True

    # Full investigation path (identical across both arms)
    if out is None:
        if not contradiction_note and hypothesis and hypothesis.get("confirm_with") in (None, "", "none"):
            contradiction_note = (
                f"A recalled memory suggests: {hypothesis.get('text')}. Verify before applying."
            )
        combined_ap = list(state.get("failed_fixes") or []) + list(state.get("anti_patterns") or [])
        ap_text = "; ".join(combined_ap) if combined_ap else "none"
        template = (_PROMPTS_DIR / "investigator_full.md").read_text(encoding="utf-8")
        system = template.format(
            budget=deps.settings.BUDGET_FULL,
            anti_patterns=ap_text,
            contradiction_note=contradiction_note,
        )
        tools = _build_tools(state, deps)
        out, loop_records = await deps.llm.tool_loop(
            agent="investigator",
            model=deps.settings.MODEL_REASONING,
            effort=deps.settings.EFFORT_REASONING,
            system=system,
            user=user_text,
            tools=tools,
            output_model=InvestigationOut,
            max_tool_calls=deps.settings.BUDGET_FULL,
            final_instruction=FINAL_INSTRUCTION,
        )
        tool_records.extend(loop_records)
        kb_added = sum(1 for r in loop_records if r.get("name") == "knowledgebase_search")
        kb_searches += kb_added
        if kb_added:
            meko_calls.append({"tool": "knowledgebase_search", "count": kb_added})

    inv_data = out.model_dump()
    if deps.settings.ARTIFACTS_ENABLED and state.get("arm") == "meko":
        payload_b64 = base64.b64encode(json.dumps(inv_data, default=str).encode("utf-8")).decode("ascii")
        await deps.meko.artifact_put(
            filename=f"{state['run_id']}-diagnostic-{attempts + 1}.json",
            content_base64=payload_b64,
            content_type="application/json",
            conversation_id=state["conversation_id"],
            datapack_id=state["datapack_id"],
            agent_id="investigator",
        )
        meko_calls.append({"tool": "artifact_put", "name": f"{state['run_id']}-diagnostic-{attempts + 1}.json"})

    sim_tool_calls = deps.tw.calls
    plan = (
        [f"Confirm recalled hypothesis via {inv_data['confirm_with']}", f"Propose {inv_data['proposed_action']}"]
        if reused and not memory_contradicted and mode == "confirm"
        else [
            f"Run investigation (attempt {attempts + 1})",
            f"Confirm with {inv_data['confirm_with']}",
            f"Propose {inv_data['proposed_action']}",
        ]
    )
    step_patch = await record_step(
        state,
        deps,
        agent="investigator",
        model=deps.settings.MODEL_REASONING,
        reasoning=inv_data["root_cause_summary"],
        plan=plan,
        output=inv_data,
        tool_calls=tool_records,
        meko_calls=meko_calls,
        t0=t0,
    )
    return {
        "investigation": inv_data,
        "mode": mode,
        "memory_contradicted": memory_contradicted,
        "reused": reused,
        "sim_tool_calls": sim_tool_calls,
        "kb_searches": kb_searches,
        **step_patch,
    }
