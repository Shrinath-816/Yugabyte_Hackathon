"""Compiled LangGraph StateGraph for the FixOnce multi-agent workflow (P3.6)."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.nodes.curator import curator_node
from app.agents.nodes.investigator import investigator_node
from app.agents.nodes.resolver import resolver_node
from app.agents.nodes.scout import scout_node
from app.agents.nodes.triage import triage_node
from app.agents.nodes.verifier import verifier_node
from app.agents.router import after_curator
from app.agents.state import TicketState

NODES = {
    "triage": triage_node,
    "scout": scout_node,
    "investigator": investigator_node,
    "resolver": resolver_node,
    "verifier": verifier_node,
    "curator": curator_node,
}


def build_graph():
    g = StateGraph(TicketState)
    for name, node_fn in NODES.items():
        g.add_node(name, node_fn)
    g.add_edge(START, "triage")
    g.add_edge("triage", "scout")
    g.add_edge("scout", "investigator")
    g.add_edge("investigator", "resolver")
    g.add_edge("resolver", "verifier")
    g.add_edge("verifier", "curator")
    g.add_conditional_edges(
        "curator",
        after_curator,
        {"investigator": "investigator", END: END},
    )
    return g.compile()


GRAPH = build_graph()
