"""Unit tests for memory formatting, parsing, redaction, and safety checks (P3.2)."""

from __future__ import annotations

import pytest

from app.agents.memory_format import (
    build_anti_pattern,
    build_correction,
    build_human_fix,
    build_resolution,
    ensure_safe,
    parse,
    redact,
)
from app.agents.schemas import ParamSource

SAMPLE_ACCOUNT = {
    "customer_id": "C007",
    "company": "Apex Bridge",
    "tenant_id": "tn_a1b2c3",
    "custom_domain": "app.apex-bridge.com",
    "office_cidrs": ["203.0.42.0/24", "203.0.99.0/24"],
    "ip_allowlist": ["203.0.42.0/24"],
    "webhook_endpoint_id": "we_deadbe",
    "admin_user_id": "u_cafe01",
    "admin_email": "admin@apex-bridge.com",
    "plan": "pro",
    "region": "us-east-1",
    "country": "IN",
}


def test_roundtrip_resolution() -> None:
    params = [
        ParamSource(name="flag", source="literal:billing_proration"),
        ParamSource(name="value", source="literal:true"),
    ]
    text = build_resolution(
        area="billing",
        symptoms="Full price charged after mid-cycle upgrade",
        cause="proration flag disabled for account",
        confirm_with="billing_proration_check",
        fix_action="set_feature_flag",
        fix_params=params,
        src="T-012",
    )
    parsed = parse(text)
    assert parsed is not None
    assert parsed.kind == "RESOLUTION"
    assert parsed.area == "billing"
    assert parsed.symptoms == "Full price charged after mid-cycle upgrade"
    assert parsed.cause == "proration flag disabled for account"
    assert parsed.confirm_with == "billing_proration_check"
    assert parsed.fix_action == "set_feature_flag"
    assert parsed.fix_params == params
    assert parsed.src == "T-012"
    assert parsed.supersedes is None


def test_roundtrip_anti_pattern() -> None:
    params = [ParamSource(name="service", source="literal:api-gateway")]
    text = build_anti_pattern(
        area="api-gateway",
        symptoms="429 errors at low volume",
        tried_action="restart_service",
        tried_params=params,
        src="T-026",
    )
    assert "result=did not resolve" in text
    parsed = parse(text)
    assert parsed is not None
    assert parsed.kind == "ANTI-PATTERN"
    assert parsed.area == "api-gateway"
    assert parsed.fix_action == "restart_service"
    assert parsed.fix_params == params
    assert parsed.src == "T-026"


def test_roundtrip_human_fix() -> None:
    params = [ParamSource(name="scope", source="literal:global")]
    text = build_human_fix(
        area="api-gateway",
        symptoms="401 revoked key after rotation",
        cause="edge auth cache kept revoked key",
        confirm_with="api_key_status_check",
        fix_action="purge_edge_key_cache",
        fix_params=params,
        author="support-lead",
        src="T-015",
    )
    parsed = parse(text)
    assert parsed is not None
    assert parsed.kind == "HUMAN-FIX"
    assert parsed.confirm_with == "api_key_status_check"
    assert parsed.fix_action == "purge_edge_key_cache"
    assert parsed.fix_params == params
    assert parsed.author == "support-lead"
    assert parsed.src == "T-015"


def test_roundtrip_correction() -> None:
    text = build_correction(
        area="api-gateway",
        symptoms="429 errors after plan change",
        supersedes="mem-123",
        reason="recalled fix did not resolve",
        src="T-026",
    )
    parsed = parse(text)
    assert parsed is not None
    assert parsed.kind == "CORRECTION"
    assert parsed.area == "api-gateway"
    assert parsed.supersedes == "mem-123"
    assert parsed.reason == "recalled fix did not resolve"
    assert parsed.src == "T-026"


def test_parse_invalid_returns_none() -> None:
    assert parse("plain prose memory") is None
    assert parse("[UNKNOWN] area=auth | symptoms=x") is None
    assert parse("[RESOLUTION] area=auth") is None


def test_redact_removes_tenant_domain_cidr_and_passes_safety() -> None:
    raw = (
        "[RESOLUTION] area=auth | "
        "symptoms=Login failed for tn_a1b2c3 on app.apex-bridge.com from 203.0.99.0/24 "
        "admin@apex-bridge.com customer C007 | "
        "cause=stale cert | confirm_with=saml_cert_check | "
        "fix=refresh_saml_metadata(tenant_id=account.tenant_id) | src=T-001"
    )
    clean = redact(raw, SAMPLE_ACCOUNT)
    assert "tn_a1b2c3" not in clean
    assert "app.apex-bridge.com" not in clean
    assert "203.0.99.0/24" not in clean
    assert "admin@apex-bridge.com" not in clean
    assert "C007" not in clean
    assert "<account.tenant_id>" in clean
    assert "<account.custom_domain>" in clean
    assert "<account.office_cidrs>" in clean
    ensure_safe(clean, SAMPLE_ACCOUNT)


def test_ensure_safe_rejects_gt_tokens_and_account_values() -> None:
    with pytest.raises(ValueError):
        ensure_safe("cause=rc_saml_cert_stale", SAMPLE_ACCOUNT)
    with pytest.raises(ValueError):
        ensure_safe("family F01 issue", SAMPLE_ACCOUNT)
    with pytest.raises(ValueError):
        ensure_safe("family S03 issue", SAMPLE_ACCOUNT)
    with pytest.raises(ValueError):
        ensure_safe("tenant tn_a1b2c3 leaked", SAMPLE_ACCOUNT)
