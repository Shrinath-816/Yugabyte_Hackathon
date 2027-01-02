"""Deterministic Curator node writing memories, corrections, and review items (P3.5)."""

from __future__ import annotations

import json
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.memory_format import (
    build_anti_pattern,
    build_correction,
    build_resolution,
    ensure_safe,
    redact,
)
from app.agents.nodes.common import deps_of, record_step
from app.agents.schemas import ParamSource
from app.agents.state import TicketState


def _param_sources_from_inv(inv: dict[str, Any]) -> list[ParamSource]:
    raw_sources = inv.get("param_sources") or []
    if raw_sources:
        return [ParamSource(name=p["name"], source=p["source"]) for p in raw_sources]
    return [
        ParamSource(name=p["name"], source=f"literal:{p['value']}")
        for p in inv.get("action_params", [])
    ]


async def curator_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Deterministically persist memories, corrections, and review queue rows."""
    t0 = time.perf_counter()
    deps = deps_of(config)

    arm = state.get("arm", "baseline")
    route = state["route"]
    attempts = int(state.get("attempts", 0))
    triage = state.get("triage") or {}
    inv = state.get("investigation") or {}
    hypothesis = state.get("hypothesis")
    memory_ids_written = list(state.get("memory_ids_written") or [])
    correction_written = bool(state.get("correction_written", False))
    mode = state.get("mode", "full")
    outcome = state.get("outcome")
    meko_calls: list[dict[str, Any]] = []
    # Access internal account dict directly so Curator redaction does not inflate sim_tool_calls.
    account = getattr(deps.tw, "_account", {}) or {}

    async def write_memory(text: str, mem_type: str, verified: bool) -> tuple[str, list[str]]:
        safe_text = redact(text, account)
        ensure_safe(safe_text, account)
        ids = await deps.meko.memory_add(
            text=safe_text,
            datapack_id=state["datapack_id"],
            conversation_id=state["conversation_id"],
            agent_id="curator",
            run_id=state["run_id"],
            metadata={
                "type": mem_type,
                "ticket_id": state["ticket_id"],
                "run_id": state["run_id"],
                "agent": "curator",
                "verified": verified,
                "source": "agent",
            },
        )
        meko_calls.append({"tool": "memory_add", "type": mem_type, "ids": ids})
        memory_ids_written.extend(ids)
        return safe_text, ids

    async def maybe_promote(ids: list[str]) -> str:
        if deps.settings.SHARING_MODE == "auto_promote" and ids:
            await deps.meko.memory_promote(
                memory_ids=ids,
                datapack_id=state["datapack_id"],
                conversation_id=state["conversation_id"],
                agent_id="curator",
            )
            meko_calls.append({"tool": "memory_promote", "ids": ids})
            return "auto_promoted"
        return "pending"

    async def maybe_write_correction() -> None:
        nonlocal correction_written
        if not (state.get("memory_contradicted") or state.get("recalled_fix_failed")):
            return
        if correction_written:
            return
        stale_id = hypothesis.get("memory_id") if isinstance(hypothesis, dict) else None
        if not stale_id:
            return
        reason = "diagnostic contradicted" if state.get("memory_contradicted") else "recalled fix did not resolve"
        corr_text = build_correction(
            area=triage.get("product_area", "unknown"),
            symptoms=triage.get("symptom_statement", ""),
            supersedes=stale_id,
            reason=reason,
            src=state["ticket_id"],
        )
        safe_corr, corr_ids = await write_memory(corr_text, "correction", verified=False)
        await maybe_promote(corr_ids)
        await deps.repo.create_review(
            run_id=state["run_id"],
            datapack_id=state["datapack_id"],
            type="stale_flag",
            memory_ids=[*corr_ids, stale_id],  # last element is always the stale memory
            memory_text=safe_corr,
            status="pending",
        )
        correction_written = True

    summary_notes: list[str] = []

    if route == "done":
        outcome = "resolved"
        if arm == "meko":
            if state.get("reused") and not state.get("memory_contradicted") and attempts == 1:
                summary_notes.append("Reused verified memory on attempt 1; no new resolution stored.")
            else:
                res_text = build_resolution(
                    area=triage.get("product_area", "unknown"),
                    symptoms=triage.get("symptom_statement", ""),
                    cause=inv.get("root_cause_summary", ""),
                    confirm_with=inv.get("confirm_with", "none"),
                    fix_action=inv.get("proposed_action", ""),
                    fix_params=_param_sources_from_inv(inv),
                    src=state["ticket_id"],
                )
                safe_res, res_ids = await write_memory(res_text, "resolution", verified=True)
                review_status = await maybe_promote(res_ids)
                await deps.repo.create_review(
                    run_id=state["run_id"],
                    datapack_id=state["datapack_id"],
                    type="resolution",
                    memory_ids=res_ids,
                    memory_text=safe_res,
                    status=review_status,
                )
                summary_notes.append(f"Stored [RESOLUTION] memory ({len(res_ids)} id(s)).")
            await maybe_write_correction()
        else:
            summary_notes.append("Baseline resolved; no memory written.")

    elif route == "retry":
        mode = "full"
        if arm == "meko":
            ap_text = build_anti_pattern(
                area=triage.get("product_area", "unknown"),
                symptoms=triage.get("symptom_statement", ""),
                tried_action=inv.get("proposed_action", ""),
                tried_params=_param_sources_from_inv(inv),
                src=state["ticket_id"],
            )
            safe_ap, ap_ids = await write_memory(ap_text, "anti_pattern", verified=False)
            review_status = await maybe_promote(ap_ids)
            await deps.repo.create_review(
                run_id=state["run_id"],
                datapack_id=state["datapack_id"],
                type="anti_pattern",
                memory_ids=ap_ids,
                memory_text=safe_ap,
                status=review_status,
            )
            summary_notes.append(f"Stored [ANTI-PATTERN] memory ({len(ap_ids)} id(s)); retrying in full mode.")
            await maybe_write_correction()
        else:
            summary_notes.append("Baseline retry in full mode; no memory written.")

    elif route == "escalate":
        outcome = "escalated"
        if arm == "meko":
            ap_text = build_anti_pattern(
                area=triage.get("product_area", "unknown"),
                symptoms=triage.get("symptom_statement", ""),
                tried_action=inv.get("proposed_action", ""),
                tried_params=_param_sources_from_inv(inv),
                src=state["ticket_id"],
            )
            safe_ap, ap_ids = await write_memory(ap_text, "anti_pattern", verified=False)
            review_status = await maybe_promote(ap_ids)
            await deps.repo.create_review(
                run_id=state["run_id"],
                datapack_id=state["datapack_id"],
                type="anti_pattern",
                memory_ids=ap_ids,
                memory_text=safe_ap,
                status=review_status,
            )
            await deps.repo.create_review(
                run_id=state["run_id"],
                datapack_id=state["datapack_id"],
                type="human_fix_needed",
                memory_ids=[],
                memory_text=triage.get("symptom_statement", ""),
                status="pending",
            )
            await maybe_write_correction()
            summary_notes.append("Escalated; stored [ANTI-PATTERN] and human_fix_needed review.")
        else:
            summary_notes.append("Baseline escalated; no memory written.")

    reasoning = " ".join(summary_notes)
    step_patch = await record_step(
        state,
        deps,
        agent="curator",
        model=None,
        reasoning=reasoning,
        plan=[f"Handle route={route} for arm={arm}", "Persist memory/review state"],
        output={
            "outcome": outcome,
            "memory_ids_written": memory_ids_written,
            "correction_written": correction_written,
        },
        tool_calls=[],
        meko_calls=meko_calls,
        t0=t0,
    )

    result_patch: dict[str, Any] = {
        "outcome": outcome,
        "mode": mode,
        "memory_ids_written": memory_ids_written,
        "correction_written": correction_written,
        **step_patch,
    }

    if deps.settings.TURN_LOGGING == "compact" and route != "retry":
        buf = list(result_patch.get("turn_buffer") or state.get("turn_buffer") or [])
        if buf:
            plan_lines = [
                f"{item['agent']}: {item['plan'][0]}" if item.get("plan") else item["agent"]
                for item in buf
            ]
            combined_reasoning = "\n\n".join(
                f"[{item['agent']}] {item.get('reasoning', '')}" for item in buf
            )
            await deps.meko.conversation_add_message(
                conversation_id=state["conversation_id"],
                agent_id="supervisor",
                datapack_id=state["datapack_id"],
                input=f"{state.get('ticket_id', '')}: {state.get('subject', '')[:200]}",
                output=json.dumps({"outcome": outcome, "attempts": attempts, "route": route}),
                reasoning=combined_reasoning[:4000],
                plan=plan_lines[:4],
            )
            result_patch["turn_buffer"] = []

    return result_patch
