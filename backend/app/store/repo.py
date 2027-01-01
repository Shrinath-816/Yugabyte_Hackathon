"""Typed async CRUD repository helpers for FixOnce store (P2.1)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select

from app.store.db import SessionLocal
from app.store.models import EvalRunRow, ReviewRow, RunRow, StepRow, TicketRow


async def create_ticket(
    *,
    id: str,
    subject: str,
    body: str,
    customer_id: str,
    source: str = "dataset",
) -> TicketRow:
    async with SessionLocal() as session:
        existing = await session.get(TicketRow, id)
        if existing is not None:
            return existing
        row = TicketRow(
            id=id,
            subject=subject,
            body=body,
            customer_id=customer_id,
            source=source,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def get_ticket(ticket_id: str) -> TicketRow | None:
    async with SessionLocal() as session:
        return await session.get(TicketRow, ticket_id)


async def list_tickets() -> list[TicketRow]:
    async with SessionLocal() as session:
        res = await session.execute(select(TicketRow).order_by(TicketRow.id))
        return list(res.scalars().all())


async def create_run(**fields: Any) -> RunRow:
    async with SessionLocal() as session:
        row = RunRow(**fields)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def get_run(run_id: str) -> RunRow | None:
    async with SessionLocal() as session:
        return await session.get(RunRow, run_id)


async def update_run(run_id: str, **fields: Any) -> RunRow | None:
    async with SessionLocal() as session:
        row = await session.get(RunRow, run_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        await session.commit()
        await session.refresh(row)
        return row


async def list_runs(
    *,
    limit: int = 50,
    outcome: str | None = None,
    human_resolved: bool | None = None,
    eval_run_id: str | None = None,
) -> list[RunRow]:
    async with SessionLocal() as session:
        stmt = select(RunRow)
        if outcome is not None:
            stmt = stmt.where(RunRow.outcome == outcome)
        if human_resolved is not None:
            stmt = stmt.where(RunRow.human_resolved == human_resolved)
        if eval_run_id is not None:
            stmt = stmt.where(RunRow.eval_run_id == eval_run_id)
        stmt = stmt.order_by(desc(RunRow.started_at)).limit(limit)
        res = await session.execute(stmt)
        return list(res.scalars().all())


async def add_step(**fields: Any) -> StepRow:
    async with SessionLocal() as session:
        row = StepRow(**fields)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def list_steps(run_id: str) -> list[StepRow]:
    async with SessionLocal() as session:
        stmt = select(StepRow).where(StepRow.run_id == run_id).order_by(StepRow.seq, StepRow.id)
        res = await session.execute(stmt)
        return list(res.scalars().all())


async def create_review(**fields: Any) -> ReviewRow:
    async with SessionLocal() as session:
        row = ReviewRow(**fields)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def list_reviews(status: str | None = None) -> list[ReviewRow]:
    async with SessionLocal() as session:
        stmt = select(ReviewRow)
        if status is not None:
            stmt = stmt.where(ReviewRow.status == status)
        stmt = stmt.order_by(desc(ReviewRow.id))
        res = await session.execute(stmt)
        return list(res.scalars().all())


async def get_review(review_id: int) -> ReviewRow | None:
    async with SessionLocal() as session:
        return await session.get(ReviewRow, review_id)


async def update_review(review_id: int, **fields: Any) -> ReviewRow | None:
    async with SessionLocal() as session:
        row = await session.get(ReviewRow, review_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        await session.commit()
        await session.refresh(row)
        return row


async def create_eval_run(
    *,
    id: str,
    config: dict[str, Any],
    status: str = "running",
    results: dict[str, Any] | None = None,
) -> EvalRunRow:
    async with SessionLocal() as session:
        row = EvalRunRow(id=id, config=config, status=status, results=results)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def get_eval_run(eval_run_id: str) -> EvalRunRow | None:
    async with SessionLocal() as session:
        return await session.get(EvalRunRow, eval_run_id)


async def update_eval_run(eval_run_id: str, **fields: Any) -> EvalRunRow | None:
    async with SessionLocal() as session:
        row = await session.get(EvalRunRow, eval_run_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        await session.commit()
        await session.refresh(row)
        return row


async def list_eval_runs() -> list[EvalRunRow]:
    async with SessionLocal() as session:
        stmt = select(EvalRunRow).order_by(desc(EvalRunRow.created_at))
        res = await session.execute(stmt)
        return list(res.scalars().all())
