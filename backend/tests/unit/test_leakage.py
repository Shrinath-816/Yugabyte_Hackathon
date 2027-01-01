"""Ground-truth leakage prevention tests (P1.5)."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from app.config import get_settings
from app.sim.catalog import DIAGNOSTICS
from app.sim.ground_truth import FAMILIES, PARAM_RULES, load_ground_truth
from app.sim.world import get_world

DATA_DIR = get_settings().DATA_DIR
GROUND_TRUTH = load_ground_truth(DATA_DIR / "ground_truth.json")
TICKET_IDS = sorted(GROUND_TRUTH.keys())
KB_FILES = sorted((DATA_DIR / "kb").glob("*.md"))

FORBIDDEN_LITERALS = (
    "root_cause",
    "correct_action",
    "family_id",
    "param_rule",
    "ground_truth",
    "purge_edge_key_cache",
)
FORBIDDEN_RC_IDS = tuple(sorted({fam.root_cause_id for fam in FAMILIES.values()}))
FORBIDDEN_PARAM_RULES = tuple(sorted(PARAM_RULES.keys()))
FAMILY_ID_RE = re.compile(r"\b(F\d\d|S0\d)\b")


def _assert_no_leakage(blob: str, context: str) -> None:
    for token in FORBIDDEN_LITERALS:
        assert token not in blob, f"Forbidden literal {token!r} leaked in {context}"
    for rc_id in FORBIDDEN_RC_IDS:
        assert rc_id not in blob, f"root_cause_id {rc_id!r} leaked in {context}"
    for rule_name in FORBIDDEN_PARAM_RULES:
        assert rule_name not in blob, f"param_rule {rule_name!r} leaked in {context}"
    match = FAMILY_ID_RE.search(blob)
    assert match is None, f"Family id {match.group(0)!r} leaked in {context}"


@pytest.mark.parametrize("ticket_id", TICKET_IDS)
def test_ticket_outputs_have_no_leakage(ticket_id: str) -> None:
    world = get_world()
    public_ticket = world.public_ticket(ticket_id)
    assert set(public_ticket.keys()) == {"ticket_id", "subject", "body", "customer_id"}

    tw = world.for_ticket(ticket_id)
    bundle = {
        "public_ticket": public_ticket,
        "logs_error": tw.search_logs("error"),
        "logs_auth": tw.search_logs("auth"),
        "logs_empty": tw.search_logs(""),
        "account": tw.get_account(),
        "feature_flags": tw.get_feature_flags(),
        "recent_deploys": tw.get_recent_deploys(),
        "service_status": tw.get_service_status(),
        "diagnostics": {name: tw.run_diagnostic(name) for name in sorted(DIAGNOSTICS)},
    }
    _assert_no_leakage(json.dumps(bundle), f"ticket {ticket_id}")


@pytest.mark.parametrize("kb_path", KB_FILES, ids=lambda p: p.name)
def test_kb_file_has_no_leakage(kb_path: Path) -> None:
    content = kb_path.read_text(encoding="utf-8")
    _assert_no_leakage(content, f"KB file {kb_path.name}")
