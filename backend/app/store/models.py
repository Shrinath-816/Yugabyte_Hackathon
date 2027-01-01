"""SQLAlchemy 2.0 ORM models for tickets, runs, steps, reviews, and eval runs (P2.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.store.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TicketRow(Base):
    """Support ticket record (dataset or UI)."""

    __tablename__ = "tickets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    customer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="dataset")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class RunRow(Base):
    """Single execution run of a ticket in an arm."""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ticket_id: Mapped[str] = mapped_column(String(64), ForeignKey("tickets.id"), nullable=False, index=True)
    eval_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    arm: Mapped[str] = mapped_column(String(32), nullable=False)
    repetition: Mapped[int | None] = mapped_column(Integer, nullable=True)
    datapack_id: Mapped[str] = mapped_column(String(128), nullable=False)
    meko_conversation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    human_resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    memory_match: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cited_memory_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cited_src_ticket: Mapped[str | None] = mapped_column(String(64), nullable=True)
    memory_contradicted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recalled_fix_failed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    meko_degraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    total_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    scout_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scout_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    meko_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sim_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kb_searches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    meko_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    memory_ids_written: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StepRow(Base):
    """Per-agent execution step belonging to a run."""

    __tablename__ = "steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    agent: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    meko_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    plan: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    output: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ReviewRow(Base):
    """Human-in-the-loop review item linked to a run and Meko memories."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id"), nullable=False, index=True)
    datapack_id: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    memory_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    memory_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    reviewer: Mapped[str | None] = mapped_column(String(128), nullable=True)
    selflearning_log_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meko_response: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class EvalRunRow(Base):
    """Evaluation suite run record and serialized results."""

    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    results: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
