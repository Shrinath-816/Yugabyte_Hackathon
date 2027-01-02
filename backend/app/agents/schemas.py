"""Closed Pydantic schemas for structured agent outputs (P3.1)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Area = Literal[
    "auth",
    "billing",
    "api-gateway",
    "webhooks",
    "storage",
    "notifications",
    "reports",
    "flags",
    "unknown",
]


class TriageOut(BaseModel):
    """Structured output returned by the Triage agent."""

    product_area: Area
    severity: Literal["low", "medium", "high", "critical"]
    entities: list[str]
    symptom_statement: str


class ScoutRank(BaseModel):
    """Structured output returned by the Memory Scout ranking step."""

    match: Literal["strong", "weak", "none"]
    best_memory_id: str | None
    anti_pattern_ids: list[str]
    rationale: str


class ActionParam(BaseModel):
    """Concrete parameter name/value pair for a fix action."""

    name: str
    value: str


class ParamSource(BaseModel):
    """Customer-agnostic parameter source: 'account.<field>' or 'literal:<value>'."""

    name: str
    source: str


class InvestigationOut(BaseModel):
    """Structured output returned by the Investigator agent."""

    root_cause_summary: str
    confirm_with: str
    proposed_action: str
    action_params: list[ActionParam]
    param_sources: list[ParamSource]
    evidence: list[str]
    confidence: Literal["high", "medium", "low"]


class ResolverOut(BaseModel):
    """Structured output returned by the Resolver agent."""

    customer_reply: str
