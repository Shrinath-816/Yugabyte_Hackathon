"""Ground-truth leakage prevention tests (P1.5)."""

from __future__ import annotations

import ast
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


def test_prompts_have_no_ground_truth() -> None:
    prompts_dir = Path(__file__).resolve().parents[2] / "app" / "agents" / "prompts"
    world = get_world()
    sample_ids = TICKET_IDS[:5]
    templates = {p.name: p.read_text(encoding="utf-8") for p in sorted(prompts_dir.glob("*.md"))}
    assert len(templates) == 5

    for ticket_id in sample_ids:
        tw = world.for_ticket(ticket_id)
        diag = tw.run_diagnostic("saml_cert_check")
        account = tw.get_account()
        rendered = [
            templates["triage.md"],
            templates["scout.md"],
            templates["resolver.md"],
            templates["investigator_full.md"].format(
                budget=8,
                anti_patterns="none",
                contradiction_note="",
            ),
            templates["investigator_confirm.md"].format(
                memory_text="[RESOLUTION] area=auth | symptoms=SSO redirect loop | cause=stale cert | confirm_with=saml_cert_check | fix=refresh_saml_metadata(tenant_id=account.tenant_id) | src=T-001",
                diag=json.dumps(diag),
                account_json=json.dumps(account),
            ),
        ]
        for idx, text in enumerate(rendered):
            # The verbatim P3.4 prompt names the output schema field `root_cause_summary`.
            _assert_no_leakage(
                text.replace("root_cause_summary", ""),
                f"prompt #{idx} for {ticket_id}",
            )

    # AST import scan: app/agents/** and app/services/** must never import app.sim.ground_truth
    app_dir = Path(__file__).resolve().parents[2] / "app"
    for folder in (app_dir / "agents", app_dir / "services"):
        for py_file in sorted(folder.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert "ground_truth" not in alias.name, f"{py_file} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    assert "ground_truth" not in mod, f"{py_file} imports from {mod}"

