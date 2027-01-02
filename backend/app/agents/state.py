"""LangGraph TicketState definition shared across all FixOnce agent nodes (P3.3)."""

from __future__ import annotations

from typing import Any, Literal, TypedDict


class TicketState(TypedDict, total=False):
    """Mutable workflow state carried through the FixOnce LangGraph StateGraph."""

    run_id: str
    ticket_id: str
    arm: Literal["meko", "baseline"]
    datapack_id: str
    conversation_id: str
    subject: str
    body: str
    customer_id: str
    triage: dict[str, Any]
    scout: dict[str, Any]
    scout_hits: list[dict[str, Any]]
    hypothesis: dict[str, Any] | None
    mode: Literal["confirm", "full"]
    memory_contradicted: bool
    reused: bool
    recalled_fix_failed: bool
    correction_written: bool
    investigation: dict[str, Any]
    fix_result: dict[str, Any]
    reply: str
    resolved: bool
    attempts: int
    failed_fixes: list[str]
    anti_patterns: list[str]
    route: Literal["retry", "done", "escalate"]
    outcome: str | None
    memory_ids_written: list[str]
    sim_tool_calls: int
    kb_searches: int
    step_seq: int
    turn_buffer: list[dict[str, Any]]
