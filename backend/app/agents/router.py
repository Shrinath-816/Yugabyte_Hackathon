"""Conditional edge routing functions for the FixOnce LangGraph workflow (P3.6)."""

from __future__ import annotations

from langgraph.graph import END

from app.agents.state import TicketState


def after_verifier(state: TicketState) -> str:
    """Always route from verifier to curator so curator handles all outcomes."""
    return "curator"


def after_curator(state: TicketState) -> str:
    """Loop back to investigator on retry; otherwise terminate the graph."""
    return "investigator" if state.get("route") == "retry" else END
