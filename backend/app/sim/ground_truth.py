"""Ground truth fault families, parameter rules, and loader (hidden from agents)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Callable, TypedDict


class GT(TypedDict):
    """Ground truth entry keyed by ticket_id in data/ground_truth.json."""

    family_id: str
    variant: str
    root_cause_id: str
    action: str
    param_rule: str
    confirm_diag: str


@dataclass(frozen=True)
class Family:
    """Definition of a synthetic fault family."""

    family_id: str
    service: str
    area: str
    root_cause_id: str
    confirm_diag: str
    fail_detail: str
    action: str
    param_rule: str
    signals: list[str]
    deploy_hint: str | None = None
    flags: dict[str, bool | int | str] = field(default_factory=dict)


def _first_missing_cidr(account: dict) -> str:
    allowlist = set(account.get("ip_allowlist", []))
    for cidr in account.get("office_cidrs", []):
        if cidr not in allowlist:
            return cidr
    return account["office_cidrs"][0]


PARAM_RULES: dict[str, Callable[[dict], dict]] = {
    "rule_tenant_id": lambda account: {"tenant_id": account["tenant_id"]},
    "rule_endpoint_id": lambda account: {"endpoint_id": account["webhook_endpoint_id"]},
    "rule_plan_tier": lambda account: {"tier": account["plan"]},
    "rule_region": lambda account: {"region": account["region"]},
    "rule_proration_flag": lambda _account: {"flag": "billing_proration", "value": True},
    "rule_customer_id": lambda account: {"customer_id": account["customer_id"]},
    "rule_notif_sandbox_flag": lambda _account: {"flag": "notif_sandbox_mode", "value": False},
    "rule_oauth_domain": lambda account: {"domain": account["custom_domain"]},
    "rule_office_timezone": lambda account: {"timezone": account["office_timezone"]},
    "rule_missing_cidr": lambda account: {"cidr": _first_missing_cidr(account)},
    "rule_pending_flag_rollout": lambda account: {"flag": account["pending_flag"], "percentage": 100},
    "rule_edge_scope_global": lambda _account: {"scope": "global"},
    "rule_cors_origin": lambda account: {"origin": f"https://{account['custom_domain']}"},
    "rule_admin_email": lambda account: {"email": account["admin_email"]},
    "rule_sms_country": lambda account: {"country": account["country"]},
    "rule_tls_min_version": lambda _account: {"version": "1.2"},
    "rule_admin_user_id": lambda account: {"user_id": account["admin_user_id"]},
}


FAMILIES: dict[str, Family] = {
    "F01": Family(
        family_id="F01",
        service="auth",
        area="auth",
        root_cause_id="rc_saml_cert_stale",
        confirm_diag="saml_cert_check",
        fail_detail="IdP cert fingerprint in tenant config does not match IdP metadata",
        action="refresh_saml_metadata",
        param_rule="rule_tenant_id",
        signals=[
            "auth ERROR saml: response signature invalid tenant={tenant_id} reason=cert_fingerprint_mismatch",
            "auth WARN saml: redirect loop detected after IdP assertion",
        ],
    ),
    "F02": Family(
        family_id="F02",
        service="webhooks",
        area="webhooks",
        root_cause_id="rc_webhook_secret_rotated",
        confirm_diag="webhook_signature_check",
        fail_detail="signing secret version mismatch: endpoint v3, Acme v2",
        action="resync_webhook_secret",
        param_rule="rule_endpoint_id",
        signals=[
            "webhooks ERROR delivery failed endpoint={webhook_endpoint_id} status=401 reason=hmac_mismatch",
            "webhooks WARN signing secret version drift detected endpoint={webhook_endpoint_id}",
        ],
    ),
    "F03": Family(
        family_id="F03",
        service="api-gateway",
        area="api-gateway",
        root_cause_id="rc_rate_tier_after_downgrade",
        confirm_diag="rate_limit_tier_check",
        fail_detail="gateway tier=enterprise-legacy does not match plan",
        action="reset_rate_limit_tier",
        param_rule="rule_plan_tier",
        signals=[
            "api-gateway WARN 429 client={customer_id} limit=enterprise-legacy observed_rate=21rpm",
            "billing INFO plan changed {previous_plan}->{plan}",
        ],
        deploy_hint="billing plan sync job v2.3",
    ),
    "F04": Family(
        family_id="F04",
        service="api-gateway",
        area="api-gateway",
        root_cause_id="rc_cname_stale_region",
        confirm_diag="dns_cname_check",
        fail_detail="custom hostname CNAME targets previous region",
        action="update_cname_target",
        param_rule="rule_region",
        signals=[
            "api-gateway ERROR upstream timeout host={custom_domain} target={previous_region}",
            "api-gateway INFO default hostname healthy in {region} for client={customer_id}",
        ],
        deploy_hint="region migration {previous_region}->{region} completed for {customer_id}",
    ),
    "F05": Family(
        family_id="F05",
        service="billing",
        area="billing",
        root_cause_id="rc_proration_flag_off",
        confirm_diag="billing_proration_check",
        fail_detail="proration disabled for account",
        action="set_feature_flag",
        param_rule="rule_proration_flag",
        signals=[
            "billing WARN invoice generated without proration credit client={customer_id}",
            "billing INFO full-cycle charge applied after mid-month seat adjustment client={customer_id}",
        ],
        flags={"billing_proration": False},
    ),
    "F06": Family(
        family_id="F06",
        service="storage",
        area="storage",
        root_cause_id="rc_quota_cache_stale",
        confirm_diag="storage_quota_cache_check",
        fail_detail="cached usage 1.2 TB vs actual 0.9 TB, cache age 52h",
        action="invalidate_quota_cache",
        param_rule="rule_customer_id",
        signals=[
            "storage ERROR upload rejected client={customer_id} reason=quota_exceeded cached_usage=1.2TB",
            "storage INFO object store scan reports actual_usage=0.9TB cache_age=52h client={customer_id}",
        ],
    ),
    "F07": Family(
        family_id="F07",
        service="notifications",
        area="notifications",
        root_cause_id="rc_notif_sandbox_on",
        confirm_diag="notification_provider_check",
        fail_detail="provider in sandbox mode; messages routed to test sink",
        action="set_feature_flag",
        param_rule="rule_notif_sandbox_flag",
        signals=[
            "notifications WARN outbound message routed to test_sink client={customer_id}",
            "notifications INFO provider status=sandbox email_sent=true delivered=false",
        ],
        flags={"notif_sandbox_mode": True},
    ),
    "F08": Family(
        family_id="F08",
        service="auth",
        area="auth",
        root_cause_id="rc_oauth_redirect_mismatch",
        confirm_diag="oauth_redirect_check",
        fail_detail="registered redirect URI host differs from custom domain",
        action="update_oauth_redirect_uri",
        param_rule="rule_oauth_domain",
        signals=[
            "auth ERROR oauth callback rejected tenant={tenant_id} reason=redirect_uri_mismatch",
            "auth WARN callback host does not match {custom_domain}",
        ],
    ),
    "F09": Family(
        family_id="F09",
        service="reports",
        area="reports",
        root_cause_id="rc_report_timezone",
        confirm_diag="report_timezone_check",
        fail_detail="account timezone UTC differs from office timezone",
        action="set_account_timezone",
        param_rule="rule_office_timezone",
        signals=[
            "reports INFO daily usage rollup closed at 00:00Z client={customer_id}",
            "reports WARN configured_tz=UTC office_tz={office_timezone} shift_detected=true",
        ],
    ),
    "F10": Family(
        family_id="F10",
        service="auth",
        area="auth",
        root_cause_id="rc_ip_allowlist_missing",
        confirm_diag="ip_allowlist_check",
        fail_detail="office CIDR not present in allowlist",
        action="add_ip_allowlist_range",
        param_rule="rule_missing_cidr",
        signals=[
            "auth WARN login blocked status=403 tenant={tenant_id} reason=ip_not_allowed",
            "auth INFO access denied from secondary office subnet client={customer_id}",
        ],
    ),
    "F11": Family(
        family_id="F11",
        service="flags",
        area="flags",
        root_cause_id="rc_rollout_stuck_zero",
        confirm_diag="flag_rollout_check",
        fail_detail="flag enabled but rollout percentage = 0",
        action="set_rollout_percentage",
        param_rule="rule_pending_flag_rollout",
        signals=[
            "flags INFO flag={pending_flag} enabled=true rollout_pct=0 client={customer_id}",
            "flags WARN user bucket evaluation returned legacy UI for {pending_flag}",
        ],
        flags={"new_dashboard": 0},
    ),
    "F12": Family(
        family_id="F12",
        service="api-gateway",
        area="api-gateway",
        root_cause_id="rc_edge_key_cache",
        confirm_diag="api_key_status_check",
        fail_detail="key valid at origin; edge cache holds revoked key entry, age 41d",
        action="purge_edge_key_cache",
        param_rule="rule_edge_scope_global",
        signals=[
            "api-gateway ERROR auth: key revoked (edge-cache hit) pop=sin1",
            "api-gateway INFO origin auth ok for new key",
        ],
        deploy_hint="edge key cache TTL extended to 60d",
    ),
    "S01": Family(
        family_id="S01",
        service="storage",
        area="storage",
        root_cause_id="rc_cors_origin_missing",
        confirm_diag="cors_config_check",
        fail_detail="origin https://<custom_domain> missing from storage CORS rules",
        action="add_cors_origin",
        param_rule="rule_cors_origin",
        signals=[
            "storage ERROR preflight rejected origin=https://{custom_domain} reason=cors_blocked",
            "storage WARN bucket CORS policy missing web app origin client={customer_id}",
        ],
    ),
    "S02": Family(
        family_id="S02",
        service="billing",
        area="billing",
        root_cause_id="rc_billing_email_bounce",
        confirm_diag="billing_contact_check",
        fail_detail="configured billing contact address is hard-bouncing",
        action="update_billing_email",
        param_rule="rule_admin_email",
        signals=[
            "billing ERROR invoice delivery hard_bounce client={customer_id} status=550",
            "billing WARN billing contact unreachable; admin mailbox is {admin_email}",
        ],
    ),
    "S03": Family(
        family_id="S03",
        service="notifications",
        area="notifications",
        root_cause_id="rc_sms_sender_unregistered",
        confirm_diag="sms_sender_check",
        fail_detail="SMS sender ID not registered for destination country",
        action="register_sms_sender",
        param_rule="rule_sms_country",
        signals=[
            "notifications ERROR sms carrier rejected destination={country} reason=unregistered_sender",
            "notifications INFO outbound sms healthy for other destinations client={customer_id}",
        ],
    ),
    "S04": Family(
        family_id="S04",
        service="api-gateway",
        area="api-gateway",
        root_cause_id="rc_tls_min_too_high",
        confirm_diag="tls_policy_check",
        fail_detail="gateway listener enforces minimum TLS 1.3 and rejects TLS 1.2 clients",
        action="set_tls_min_version",
        param_rule="rule_tls_min_version",
        signals=[
            "api-gateway ERROR tls handshake failed client={customer_id} offered=TLSv1.2 min=TLSv1.3",
            "api-gateway WARN legacy on-prem integration dropped during handshake",
        ],
    ),
    "S05": Family(
        family_id="S05",
        service="webhooks",
        area="webhooks",
        root_cause_id="rc_webhook_queue_paused",
        confirm_diag="webhook_queue_check",
        fail_detail="webhook delivery queue state is paused with growing backlog",
        action="resume_webhook_queue",
        param_rule="rule_endpoint_id",
        signals=[
            "webhooks WARN queue_state=paused endpoint={webhook_endpoint_id} backlog=482",
            "webhooks INFO inbound event enqueue succeeding for endpoint={webhook_endpoint_id}",
        ],
    ),
    "S06": Family(
        family_id="S06",
        service="auth",
        area="auth",
        root_cause_id="rc_mfa_enrollment_stuck",
        confirm_diag="mfa_enrollment_check",
        fail_detail="admin MFA enrollment stuck in pending state and rejects TOTP codes",
        action="reset_mfa_enrollment",
        param_rule="rule_admin_user_id",
        signals=[
            "auth ERROR totp verify failed user={admin_user_id} enrollment_state=pending_stale",
            "auth WARN admin MFA setup loop detected tenant={tenant_id}",
        ],
    ),
}


def load_ground_truth(path: Path | str) -> dict[str, GT]:
    """Load ticket-level ground truth mapping from ground_truth.json."""
    with Path(path).open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data
