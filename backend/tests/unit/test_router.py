"""Router and compiled LangGraph workflow unit tests using fakes (P3.7)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

import pytest

from app.agents.graph import GRAPH
from app.agents.memory_format import build_resolution
from app.agents.nodes.common import Deps
from app.agents.schemas import (
    ActionParam,
    InvestigationOut,
    ParamSource,
    ResolverOut,
    ScoutRank,
    TriageOut,
)
from app.config import get_settings
from app.meko.client import MekoUnavailable
from app.meko.models import ContextResult, Hit
from app.sim.ground_truth import FAMILIES, PARAM_RULES, load_ground_truth
from app.sim.world import get_world

DATA_DIR = get_settings().DATA_DIR
GROUND_TRUTH = load_ground_truth(DATA_DIR / "ground_truth.json")


def _pick_ticket(family_id: str, variant: str = "v1") -> str:
    for tid, gt in GROUND_TRUTH.items():
        if gt["family_id"] == family_id and gt["variant"] == variant:
            return tid
    raise KeyError(f"No ticket for {family_id} {variant}")


def _gt_investigation(ticket_id: str) -> InvestigationOut:
    gt = GROUND_TRUTH[ticket_id]
    fam = FAMILIES[gt["family_id"]]
    acct = get_world().for_ticket(ticket_id).get_account()
    params = PARAM_RULES[gt["param_rule"]](acct)
    return InvestigationOut(
        root_cause_summary="generic root cause summary",
        confirm_with=gt["confirm_diag"],
        proposed_action=gt["action"],
        action_params=[ActionParam(name=k, value=str(v)) for k, v in params.items()],
        param_sources=[ParamSource(name=k, source=f"literal:{v}") for k, v in params.items()],
        evidence=[f"{fam.confirm_diag} failed"],
        confidence="high",
    )


def _wrong_investigation(diag: str = "saml_cert_check") -> InvestigationOut:
    return InvestigationOut(
        root_cause_summary="wrong hypothesis summary",
        confirm_with=diag,
        proposed_action="restart_service",
        action_params=[ActionParam(name="service", value="api-gateway")],
        param_sources=[ParamSource(name="service", source="literal:api-gateway")],
        evidence=["decoy warning"],
        confidence="medium",
    )


class FakeLLM:
    """Returns canned Pydantic outputs per agent and records call arguments."""

    def __init__(
        self,
        *,
        triage: TriageOut,
        scout: ScoutRank | None = None,
        investigations: list[InvestigationOut],
        reply: str = "Your issue has been resolved.",
    ) -> None:
        self._triage = triage
        self._scout = scout or ScoutRank(
            match="none", best_memory_id=None, anti_pattern_ids=[], rationale="No match."
        )
        self._investigations = list(investigations)
        self._reply = reply
        self.calls: list[dict[str, Any]] = []

    async def structured(self, *, agent, model, effort, system, user, output_model):
        self.calls.append(
            {"kind": "structured", "agent": agent, "model": model, "effort": effort, "system": system, "user": user}
        )
        if agent == "triage":
            return self._triage
        if agent == "memory_scout":
            return self._scout
        if agent == "investigator":
            return self._investigations.pop(0)
        if agent == "resolver":
            return ResolverOut(customer_reply=self._reply)
        raise AssertionError(f"Unexpected agent {agent}")

    async def tool_loop(self, *, agent, model, effort, system, user, tools, output_model, max_tool_calls, final_instruction):
        self.calls.append(
            {
                "kind": "tool_loop",
                "agent": agent,
                "model": model,
                "effort": effort,
                "system": system,
                "user": user,
                "tool_names": [t.name for t in tools],
                "max_tool_calls": max_tool_calls,
            }
        )
        return self._investigations.pop(0), []


class FakeMeko:
    """Records Meko calls and optionally returns seeded hits or raises MekoUnavailable."""

    def __init__(
        self,
        *,
        memory_hits: list[Hit] | None = None,
        raise_on_context_search: bool = False,
    ) -> None:
        self.memory_hits = list(memory_hits or [])
        self.raise_on_context_search = raise_on_context_search
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._mem_counter = 0

    async def context_search(self, **kwargs):
        self.calls.append(("context_search", kwargs))
        if self.raise_on_context_search:
            raise MekoUnavailable("simulated outage")
        return ContextResult(memory=self.memory_hits, knowledge_base=[], conversation=[], raw={})

    async def memory_add(self, **kwargs):
        self._mem_counter += 1
        self.calls.append(("memory_add", kwargs))
        return [f"mem-{self._mem_counter}"]

    async def memory_promote(self, **kwargs):
        self.calls.append(("memory_promote", kwargs))
        return {"inserted_ids": kwargs.get("memory_ids", [])}

    async def knowledgebase_search(self, **kwargs):
        self.calls.append(("knowledgebase_search", kwargs))
        return []

    async def artifact_put(self, **kwargs):
        self.calls.append(("artifact_put", kwargs))
        return {"artifact_id": "art-1", "content_hash": "hash-1"}

    async def conversation_add_message(self, **kwargs):
        self.calls.append(("conversation_add_message", kwargs))
        return {"status": "accepted", "message_id": "msg-1"}


@dataclass
class FakeRepo:
    steps: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)

    async def add_step(self, **kwargs):
        self.steps.append(kwargs)
        return kwargs

    async def create_review(self, **kwargs):
        self.reviews.append(kwargs)
        return kwargs


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, run_id: str, event: dict[str, Any]) -> None:
        self.events.append((run_id, event))


def _initial_state(ticket_id: str, arm: str) -> dict[str, Any]:
    pt = get_world().public_ticket(ticket_id)
    return {
        "run_id": "R-000000000001",
        "ticket_id": ticket_id,
        "arm": arm,
        "datapack_id": "dp-test",
        "conversation_id": "conv-test",
        "subject": pt["subject"],
        "body": pt["body"],
        "customer_id": pt["customer_id"],
        "attempts": 0,
        "failed_fixes": [],
        "anti_patterns": [],
        "memory_ids_written": [],
        "sim_tool_calls": 0,
        "kb_searches": 0,
        "step_seq": 0,
        "turn_buffer": [],
        "memory_contradicted": False,
        "reused": False,
        "recalled_fix_failed": False,
        "correction_written": False,
    }


def _make_deps(ticket_id: str, llm: FakeLLM, meko: FakeMeko, *, artifacts: bool = False):
    settings = get_settings().model_copy(
        update={"ARTIFACTS_ENABLED": artifacts, "TURN_LOGGING": "compact", "SHARING_MODE": "implicit"}
    )
    repo = FakeRepo()
    events = FakeEvents()
    deps = Deps(
        settings=settings,
        llm=llm,  # type: ignore[arg-type]
        meko=meko,  # type: ignore[arg-type]
        tw=get_world().for_ticket(ticket_id),
        repo=repo,
        events=events,
    )
    return deps, repo, events


async def test_1_baseline_correct_fix() -> None:
    tid = _pick_ticket("F01", "v1")
    llm = FakeLLM(
        triage=TriageOut(product_area="auth", severity="high", entities=["SAML"], symptom_statement="SSO redirect loop"),
        investigations=[_gt_investigation(tid)],
    )
    meko = FakeMeko()
    deps, _repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "baseline"), config={"configurable": {"deps": deps}})
    assert final["attempts"] == 1
    assert final["outcome"] == "resolved"
    assert not any(name in ("context_search", "memory_add") for name, _ in meko.calls)


async def test_2_meko_no_hits_writes_resolution() -> None:
    tid = _pick_ticket("F01", "v1")
    llm = FakeLLM(
        triage=TriageOut(product_area="auth", severity="high", entities=["SAML"], symptom_statement="SSO redirect loop"),
        investigations=[_gt_investigation(tid)],
    )
    meko = FakeMeko(memory_hits=[])
    deps, repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})
    assert final["outcome"] == "resolved"
    add_calls = [args for name, args in meko.calls if name == "memory_add"]
    assert len(add_calls) == 1
    assert add_calls[0]["text"].startswith("[RESOLUTION]")
    assert any(r["type"] == "resolution" for r in repo.reviews)


async def test_3_meko_strong_hit_confirm_reuse() -> None:
    tid = _pick_ticket("F01", "v2")
    mem_text = build_resolution(
        area="auth",
        symptoms="SSO redirect loop after cert rotation",
        cause="stale cert fingerprint",
        confirm_with="saml_cert_check",
        fix_action="refresh_saml_metadata",
        fix_params=[ParamSource(name="tenant_id", source="account.tenant_id")],
        src="T-SRC",
    )
    hit = Hit(id="m-good", text=mem_text, score=0.95)
    llm = FakeLLM(
        triage=TriageOut(product_area="auth", severity="high", entities=["SAML"], symptom_statement="SSO redirect loop"),
        scout=ScoutRank(match="strong", best_memory_id="m-good", anti_pattern_ids=[], rationale="Exact match m-good."),
        investigations=[_gt_investigation(tid)],
    )
    meko = FakeMeko(memory_hits=[hit])
    deps, _repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})
    assert final["outcome"] == "resolved"
    assert final["reused"] is True
    assert final["sim_tool_calls"] == 2
    assert not any(name == "memory_add" for name, _ in meko.calls)


async def test_4_strong_hit_diagnostic_passes_contradicted() -> None:
    tid = _pick_ticket("F04", "v1")
    bad_mem = (
        "[RESOLUTION] area=api-gateway | "
        "symptoms=API timeouts after region move | "
        "cause=TLS policy too strict | "
        "confirm_with=tls_policy_check | "
        "fix=set_tls_min_version(version=literal:1.2) | "
        "src=SEED-1"
    )
    hit = Hit(id="m-stale-1", text=bad_mem, score=0.9)
    llm = FakeLLM(
        triage=TriageOut(product_area="api-gateway", severity="high", entities=["CNAME"], symptom_statement="API timeouts after region move"),
        scout=ScoutRank(match="strong", best_memory_id="m-stale-1", anti_pattern_ids=[], rationale="Matches m-stale-1."),
        investigations=[_gt_investigation(tid)],
    )
    meko = FakeMeko(memory_hits=[hit])
    deps, repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})
    assert final["memory_contradicted"] is True
    assert final["mode"] == "full"
    assert final["outcome"] == "resolved"
    add_texts = [args["text"] for name, args in meko.calls if name == "memory_add"]
    assert any(t.startswith("[CORRECTION]") for t in add_texts)
    stale_flags = [r for r in repo.reviews if r["type"] == "stale_flag"]
    assert len(stale_flags) == 1
    assert stale_flags[0]["memory_ids"][-1] == "m-stale-1"


async def test_5_wrong_fix_twice_escalates() -> None:
    tid = _pick_ticket("F12", "v1")
    llm = FakeLLM(
        triage=TriageOut(product_area="api-gateway", severity="high", entities=["API key"], symptom_statement="401 revoked key"),
        investigations=[_wrong_investigation("api_key_status_check"), _wrong_investigation("api_key_status_check")],
    )
    meko = FakeMeko(memory_hits=[])
    deps, repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})
    assert final["outcome"] == "escalated"
    add_texts = [args["text"] for name, args in meko.calls if name == "memory_add"]
    assert sum(1 for t in add_texts if t.startswith("[ANTI-PATTERN]")) == 2
    assert any(r["type"] == "human_fix_needed" for r in repo.reviews)


async def test_6_arm_equivalence() -> None:
    tid = _pick_ticket("F03", "v1")
    triage = TriageOut(product_area="api-gateway", severity="high", entities=["429"], symptom_statement="429 at low volume")

    # Baseline arm: wrong then correct
    llm_base = FakeLLM(triage=triage, investigations=[_wrong_investigation("rate_limit_tier_check"), _gt_investigation(tid)])
    deps_base, _, _ = _make_deps(tid, llm_base, FakeMeko())
    final_base = await GRAPH.ainvoke(_initial_state(tid, "baseline"), config={"configurable": {"deps": deps_base}})
    assert final_base["outcome"] == "resolved"
    base_inv_calls = [c for c in llm_base.calls if c["agent"] == "investigator"]
    assert len(base_inv_calls) == 2
    assert "restart_service(service=literal:api-gateway)" in base_inv_calls[1]["system"]

    # Meko arm with no hits: identical scripted sequence
    llm_meko = FakeLLM(triage=triage, investigations=[_wrong_investigation("rate_limit_tier_check"), _gt_investigation(tid)])
    deps_meko, _, _ = _make_deps(tid, llm_meko, FakeMeko(memory_hits=[]))
    final_meko = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps_meko}})
    assert final_meko["outcome"] == "resolved"
    meko_inv_calls = [c for c in llm_meko.calls if c["agent"] == "investigator"]
    assert len(meko_inv_calls) == 2

    for c_base, c_meko in zip(base_inv_calls, meko_inv_calls):
        assert c_base["tool_names"] == c_meko["tool_names"]
        assert c_base["model"] == c_meko["model"]
        assert c_base["max_tool_calls"] == c_meko["max_tool_calls"]


async def test_7_strict_meko_unavailable_propagates() -> None:
    tid = _pick_ticket("F01", "v1")
    llm = FakeLLM(
        triage=TriageOut(product_area="auth", severity="high", entities=["SAML"], symptom_statement="SSO redirect loop"),
        investigations=[_gt_investigation(tid)],
    )
    meko = FakeMeko(raise_on_context_search=True)
    deps, _, _ = _make_deps(tid, llm, meko)

    with pytest.raises(MekoUnavailable):
        await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})


async def test_8_recalled_fix_fails_writes_single_correction() -> None:
    tid = _pick_ticket("F03", "v1")
    bad_mem = (
        "[RESOLUTION] area=api-gateway | "
        "symptoms=429 Too Many Requests at low volume after plan change | "
        "cause=stale worker pool | "
        "confirm_with=rate_limit_tier_check | "
        "fix=restart_service(service=literal:api-gateway) | "
        "src=SEED-2"
    )
    hit = Hit(id="m-stale-2", text=bad_mem, score=0.92)
    llm = FakeLLM(
        triage=TriageOut(product_area="api-gateway", severity="high", entities=["429"], symptom_statement="429 at low volume"),
        scout=ScoutRank(match="strong", best_memory_id="m-stale-2", anti_pattern_ids=[], rationale="Matches m-stale-2."),
        investigations=[_wrong_investigation("rate_limit_tier_check"), _gt_investigation(tid)],
    )
    meko = FakeMeko(memory_hits=[hit])
    deps, repo, _ = _make_deps(tid, llm, meko)

    final = await GRAPH.ainvoke(_initial_state(tid, "meko"), config={"configurable": {"deps": deps}})
    assert final["recalled_fix_failed"] is True
    assert final["outcome"] == "resolved"
    add_texts = [args["text"] for name, args in meko.calls if name == "memory_add"]
    corrections = [t for t in add_texts if t.startswith("[CORRECTION]")]
    assert len(corrections) == 1
    stale_flags = [r for r in repo.reviews if r["type"] == "stale_flag"]
    assert len(stale_flags) == 1
    assert stale_flags[0]["memory_ids"][-1] == "m-stale-2"
