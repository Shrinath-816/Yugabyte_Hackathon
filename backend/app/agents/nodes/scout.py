"""Memory Scout agent node with deterministic supersession filtering (P3.5)."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.memory_format import parse as parse_memory
from app.agents.nodes.common import deps_of, record_step
from app.agents.schemas import ScoutRank
from app.agents.state import TicketState

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "scout.md"


async def scout_node(state: TicketState, config: RunnableConfig) -> dict[str, Any]:
    """Search collective memory (Meko arm only), filter superseded hits, and rank."""
    t0 = time.perf_counter()
    deps = deps_of(config)

    if state.get("arm") == "baseline":
        scout_data = {
            "match": "none",
            "best_memory_id": None,
            "anti_pattern_ids": [],
            "rationale": "Baseline arm skips shared memory search.",
        }
        step_patch = await record_step(
            state,
            deps,
            agent="memory_scout",
            model=None,
            reasoning=scout_data["rationale"],
            plan=["Skip context_search for baseline arm", "Proceed to full investigation"],
            output=scout_data,
            tool_calls=[],
            meko_calls=[],
            t0=t0,
        )
        return {
            "scout": scout_data,
            "scout_hits": [],
            "hypothesis": None,
            "mode": "full",
            "anti_patterns": [],
            **step_patch,
        }

    symptom = state["triage"]["symptom_statement"]
    ctx = await deps.meko.context_search(
        query=symptom,
        datapack_id=state["datapack_id"],
        conversation_id=state["conversation_id"],
        agent_id="memory_scout",
        limit=8,
    )

    # Ignore knowledge_base bucket so both arms access KB strictly via knowledgebase_search.
    raw_candidates: list[tuple[str, Any, Any]] = []
    for bucket_name, bucket_hits in (("memory", ctx.memory), ("conversation", ctx.conversation)):
        for hit in bucket_hits:
            parsed = parse_memory(hit.text)
            if parsed is not None:
                raw_candidates.append((bucket_name, hit, parsed))

    superseded_ids: set[str] = {
        parsed.supersedes
        for _bucket, _hit, parsed in raw_candidates
        if parsed.kind == "CORRECTION" and parsed.supersedes
    }

    scout_hits: list[dict[str, Any]] = []
    active_hits: list[dict[str, Any]] = []
    for bucket_name, hit, parsed in raw_candidates:
        is_superseded = bool(hit.id and hit.id in superseded_ids)
        entry = {
            "id": hit.id,
            "bucket": bucket_name,
            "text": hit.text,
            "score": hit.score,
            "kind": parsed.kind,
            "superseded": is_superseded,
        }
        scout_hits.append(entry)
        if not is_superseded:
            active_hits.append(entry)

    has_actionable = any(h["kind"] in ("RESOLUTION", "HUMAN-FIX") for h in active_hits)
    meko_calls = [{"tool": "context_search", "hits": len(scout_hits), "superseded": len(superseded_ids)}]

    if not has_actionable:
        scout_data = {
            "match": "none",
            "best_memory_id": None,
            "anti_pattern_ids": [h["id"] for h in active_hits if h["kind"] == "ANTI-PATTERN" and h["id"]],
            "rationale": "No non-superseded RESOLUTION or HUMAN-FIX memories retrieved.",
        }
        anti_patterns = [h["text"] for h in active_hits if h["kind"] == "ANTI-PATTERN"]
        step_patch = await record_step(
            state,
            deps,
            agent="memory_scout",
            model=None,
            reasoning=scout_data["rationale"],
            plan=["Query Meko context_search", "Proceed to full investigation (no match)"],
            output=scout_data,
            tool_calls=[],
            meko_calls=meko_calls,
            t0=t0,
        )
        return {
            "scout": scout_data,
            "scout_hits": scout_hits,
            "hypothesis": None,
            "mode": "full",
            "anti_patterns": anti_patterns,
            **step_patch,
        }

    system = _PROMPT_PATH.read_text(encoding="utf-8")
    candidates_text = "\n".join(f"- {h['id']}: {h['text']}" for h in active_hits)
    user = (
        f"Symptom statement: {symptom}\n"
        f"Product area: {state['triage'].get('product_area', 'unknown')}\n\n"
        f"Candidate memories:\n{candidates_text}"
    )

    rank: ScoutRank = await deps.llm.structured(
        agent="memory_scout",
        model=deps.settings.MODEL_FAST,
        effort=deps.settings.EFFORT_FAST,
        system=system,
        user=user,
        output_model=ScoutRank,
    )
    scout_data = rank.model_dump()

    hit_by_id = {h["id"]: h for h in active_hits if h["id"]}
    hypothesis: dict[str, Any] | None = None
    if rank.match in ("strong", "weak") and rank.best_memory_id in hit_by_id:
        best_hit = hit_by_id[rank.best_memory_id]
        parsed_best = parse_memory(best_hit["text"])
        if parsed_best is not None:
            hypothesis = {
                "memory_id": best_hit["id"],
                "text": best_hit["text"],
                "kind": parsed_best.kind,
                "area": parsed_best.area,
                "symptoms": parsed_best.symptoms,
                "cause": parsed_best.cause,
                "confirm_with": parsed_best.confirm_with,
                "fix_action": parsed_best.fix_action,
                "fix_params": [p.model_dump() for p in parsed_best.fix_params],
                "src": parsed_best.src,
            }

    can_confirm = bool(
        rank.match == "strong"
        and hypothesis is not None
        and hypothesis.get("confirm_with")
        and hypothesis.get("confirm_with") != "none"
        and hypothesis.get("fix_action")
    )
    mode = "confirm" if can_confirm else "full"
    ap_id_set = set(rank.anti_pattern_ids)
    anti_patterns = [
        h["text"]
        for h in active_hits
        if h["kind"] == "ANTI-PATTERN" and h["id"] in ap_id_set
    ]

    step_patch = await record_step(
        state,
        deps,
        agent="memory_scout",
        model=deps.settings.MODEL_FAST,
        reasoning=rank.rationale,
        plan=[
            "Query Meko context_search",
            f"Filter {len(superseded_ids)} superseded memory hit(s)",
            f"Rank candidates -> match={rank.match}, mode={mode}",
        ],
        output=scout_data,
        tool_calls=[],
        meko_calls=meko_calls,
        t0=t0,
    )
    return {
        "scout": scout_data,
        "scout_hits": scout_hits,
        "hypothesis": hypothesis,
        "mode": mode,
        "anti_patterns": anti_patterns,
        **step_patch,
    }
