"""Simulator unit tests (P1.5)."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.sim.catalog import DIAGNOSTICS
from app.sim.ground_truth import PARAM_RULES, load_ground_truth
from app.sim.world import get_world

TICKET_IDS = sorted(load_ground_truth(get_settings().DATA_DIR / "ground_truth.json").keys())
GROUND_TRUTH = load_ground_truth(get_settings().DATA_DIR / "ground_truth.json")


@pytest.mark.parametrize("ticket_id", TICKET_IDS)
def test_gt_fix_resolves(ticket_id: str) -> None:
    tw = get_world().for_ticket(ticket_id)
    gt = GROUND_TRUTH[ticket_id]
    account = tw.get_account()
    params = PARAM_RULES[gt["param_rule"]](account)
    res = tw.apply_fix(gt["action"], params)
    assert res["applied"] is True
    assert tw.check_resolved() is True


@pytest.mark.parametrize("ticket_id", TICKET_IDS)
def test_restart_service_fails(ticket_id: str) -> None:
    tw = get_world().for_ticket(ticket_id)
    res = tw.apply_fix("restart_service", {"service": "auth"})
    assert res["applied"] is True
    assert tw.check_resolved() is False


@pytest.mark.parametrize("ticket_id", TICKET_IDS)
def test_correct_action_wrong_params_fails(ticket_id: str) -> None:
    tw = get_world().for_ticket(ticket_id)
    gt = GROUND_TRUTH[ticket_id]
    account = tw.get_account()
    expected = PARAM_RULES[gt["param_rule"]](account)
    wrong_params = {key: "__WRONG_VALUE__" for key in expected}
    res = tw.apply_fix(gt["action"], wrong_params)
    assert res["applied"] is True
    assert tw.check_resolved() is False


@pytest.mark.parametrize("ticket_id", TICKET_IDS)
def test_determinism_across_for_ticket(ticket_id: str) -> None:
    world = get_world()
    tw1 = world.for_ticket(ticket_id)
    tw2 = world.for_ticket(ticket_id)

    assert tw1.search_logs("error") == tw2.search_logs("error")
    assert tw1.search_logs("auth") == tw2.search_logs("auth")
    assert tw1.search_logs("") == tw2.search_logs("")
    assert tw1.get_account() == tw2.get_account()
    assert tw1.get_feature_flags() == tw2.get_feature_flags()
    assert tw1.get_recent_deploys() == tw2.get_recent_deploys()
    assert tw1.get_service_status() == tw2.get_service_status()
    for diag_name in sorted(DIAGNOSTICS):
        assert tw1.run_diagnostic(diag_name) == tw2.run_diagnostic(diag_name)


def test_call_counter_excludes_apply_and_verify() -> None:
    tw = get_world().for_ticket(TICKET_IDS[0])
    assert tw.calls == 0
    tw.search_logs("error")
    tw.get_account()
    tw.get_feature_flags()
    tw.get_recent_deploys()
    tw.get_service_status()
    tw.run_diagnostic("saml_cert_check")
    assert tw.calls == 6

    tw.apply_fix("restart_service", {"service": "auth"})
    assert tw.calls == 6
    tw.check_resolved()
    assert tw.calls == 6


def test_unknown_diagnostic_and_action() -> None:
    tw = get_world().for_ticket(TICKET_IDS[0])
    diag = tw.run_diagnostic("does_not_exist")
    assert diag["error"] == "unknown diagnostic"
    assert diag["available"] == sorted(DIAGNOSTICS)

    fix = tw.apply_fix("does_not_exist", {})
    assert fix["applied"] is False
    assert fix["message"] == "unknown action"


def test_normalization_accepts_string_bool_and_int() -> None:
    # Find an F05 (bool value) and F11 (int percentage) ticket
    f05_id = next(tid for tid, g in GROUND_TRUTH.items() if g["family_id"] == "F05")
    tw_f05 = get_world().for_ticket(f05_id)
    tw_f05.apply_fix("set_feature_flag", {"flag": "  BILLING_PRORATION ", "value": "TRUE"})
    assert tw_f05.check_resolved() is True

    f11_id = next(tid for tid, g in GROUND_TRUTH.items() if g["family_id"] == "F11")
    tw_f11 = get_world().for_ticket(f11_id)
    account = tw_f11.get_account()
    tw_f11.apply_fix("set_rollout_percentage", {"flag": account["pending_flag"], "percentage": "100"})
    assert tw_f11.check_resolved() is True
