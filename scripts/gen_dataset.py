"""Deterministic synthetic dataset and KB generator for FixOnce (P1.3).

Run from backend/:
    uv run python ../scripts/gen_dataset.py
"""

from __future__ import annotations

import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.sim.catalog import DIAGNOSTICS, public_actions  # noqa: E402
from app.sim.ground_truth import FAMILIES  # noqa: E402

DATA_DIR = ROOT / "data"
KB_DIR = DATA_DIR / "kb"
SEED = 20261228

ADJECTIVES = [
    "Apex", "Bright", "Cloud", "Delta", "Ever",
    "Fast", "Grid", "Hyper", "Iron", "Jade",
    "Kite", "Loom", "Mesa", "North", "Orbit",
    "Peak", "Quick", "Ridge", "Solar", "Terra",
]

NOUNS = [
    "Analytics", "Bridge", "Commerce", "Data", "Engine",
    "Forge", "Graph", "Harbor", "Insights", "Junction",
    "Labs", "Metrics", "Networks", "Ops", "Pulse",
    "Quantum", "Retail", "Stack", "Systems", "Works",
]

PLANS = ["free", "pro", "enterprise"]
REGIONS = ["us-east-1", "eu-west-1", "ap-south-1"]
TIMEZONES = [
    "Asia/Kolkata",
    "Europe/Berlin",
    "America/New_York",
    "America/Los_Angeles",
    "Australia/Sydney",
]
COUNTRIES = ["US", "DE", "IN"]

NOISE_POOL: list[str] = [
    "auth INFO session token validated latency_ms=12",
    "auth INFO sso metadata refresh scheduler idle next_run=6h",
    "auth WARN passwordless link delayed queue_depth=3",
    "auth INFO oauth token exchange succeeded provider=google",
    "auth INFO mfa challenge sent method=totp",
    "auth WARN jwt clock skew detected skew_ms=180",
    "auth INFO scim directory sync completed added=0 updated=2",
    "auth INFO api session cache hit_ratio=0.94",
    "auth WARN repeated login attempt throttled retries=2",
    "auth INFO certificate store healthcheck status=ok days_left=80",
    "api-gateway INFO ingress route table reloaded version=412",
    "api-gateway INFO upstream pool latency_p95=48ms",
    "api-gateway WARN slow downstream response latency_ms=610",
    "api-gateway INFO edge pop healthcheck pop=iad1 status=healthy",
    "api-gateway INFO edge pop healthcheck pop=fra1 status=healthy",
    "api-gateway INFO tls session ticket rotated",
    "api-gateway WARN client keepalive closed early",
    "api-gateway INFO request compression ratio=3.1",
    "api-gateway INFO waf rule bundle synced revision=89",
    "api-gateway WARN transient 502 retried once upstream=reports",
    "billing INFO invoice PDF worker heartbeat ok",
    "billing INFO payment gateway webhook acknowledged status=200",
    "billing WARN retry scheduled for card verification timeout",
    "billing INFO seat count snapshot completed",
    "billing INFO tax calculation cache warmed",
    "billing INFO monthly ledger reconciliation completed diff=0",
    "billing WARN minor currency rounding variance=0.01",
    "billing INFO subscription renewal reminder queued",
    "billing INFO discount coupon cache refreshed",
    "billing INFO billing portal session started",
    "storage INFO multipart upload cleanup deleted_parts=14",
    "storage WARN object replication lag_s=2",
    "storage INFO lifecycle archive scan completed objects=1204",
    "storage INFO checksum audit passed sampled=250",
    "storage INFO cdn origin shield hit_ratio=0.88",
    "storage WARN slow metadata listing prefix=exports/",
    "storage INFO bucket policy cache synced",
    "storage INFO object tiering job finished bytes=4.2GB",
    "storage INFO thumbnail worker queue depth=1",
    "storage WARN temporary write retry succeeded attempt=2",
    "notifications INFO email smtp relay pool healthy active=6",
    "notifications WARN push provider latency_p95=320ms",
    "notifications INFO template bundle cache refreshed",
    "notifications INFO digest batch dispatched count=48",
    "notifications WARN sms carrier status poll delayed",
    "notifications INFO bounce suppression list synced",
    "notifications INFO delivery metrics flushed interval=60s",
    "notifications WARN transient socket reset on secondary relay",
    "notifications INFO webhook callback for bounce processed",
    "notifications INFO sender reputation score=98",
    "webhooks INFO outbound dispatcher heartbeat ok",
    "webhooks WARN endpoint response latency_ms=490",
    "webhooks INFO dead-letter compaction completed purged=0",
    "webhooks INFO retry backoff worker idle",
    "webhooks INFO event schema registry synced version=19",
    "reports INFO scheduled export batch finished duration_s=11",
    "reports WARN warehouse query spill_mb=12",
    "reports INFO rollup cache hit_ratio=0.91",
    "flags INFO sdk polling interval=30s clients=42",
    "flags INFO flag definition snapshot published revision=305",
]

GLOBAL_DEPLOYS: list[dict[str, str]] = [
    {"ts": "2026-12-27T09:15:00Z", "service": "api-gateway", "description": "ingress proxy v4.8.2 rolled out"},
    {"ts": "2026-12-27T11:40:00Z", "service": "auth", "description": "session token parser optimization v2.1"},
    {"ts": "2026-12-27T14:05:00Z", "service": "billing", "description": "invoice PDF font update v1.9"},
    {"ts": "2026-12-27T16:30:00Z", "service": "storage", "description": "multipart upload retry tuning v3.4"},
    {"ts": "2026-12-27T19:00:00Z", "service": "notifications", "description": "email template engine bump v2.7"},
    {"ts": "2026-12-28T06:20:00Z", "service": "webhooks", "description": "dispatcher connection pool resize v5.0"},
    {"ts": "2026-12-28T08:10:00Z", "service": "reports", "description": "daily rollup query planner update v1.4"},
    {"ts": "2026-12-28T10:00:00Z", "service": "flags", "description": "sdk polling jitter adjustment v2.0"},
]

TICKET_TEXTS: dict[str, dict[str, tuple[str, str]]] = {
    "F01": {
        "v1": (
            "SSO login loops back to IdP",
            "Since this morning users are redirected back to our IdP endlessly after entering credentials. We rotated our IdP signing certificate yesterday.",
        ),
        "v2": (
            "Nobody can sign in",
            'Clicking "Sign in with SSO" just keeps reloading. Password login is disabled for us. Urgent.',
        ),
        "v3": (
            "SAML assertion rejected",
            'Our IdP logs show successful auth, but Acme returns "invalid response signature". Started after our quarterly key change.',
        ),
    },
    "F02": {
        "v1": (
            "Webhook signature verification failing",
            "Our endpoint rejects all Acme webhooks with HMAC mismatch since Tuesday.",
        ),
        "v2": (
            "Not receiving order events anymore",
            "Our integration stopped processing events; our server returns 401 to Acme.",
        ),
        "v3": (
            "Webhooks marked failed in dashboard",
            "Every delivery attempt fails. We regenerated credentials in settings last week.",
        ),
    },
    "F03": {
        "v1": (
            "Getting 429s at low volume",
            "After moving to Pro we hit 429 Too Many Requests at ~20 req/min, far below the documented limit.",
        ),
        "v2": (
            "API calls randomly failing",
            'Our nightly sync fails halfway with "rate limited". Only our billing changed.',
        ),
        "v3": (
            "Throttling after plan change",
            "Our effective limit seems lower than documented for our plan.",
        ),
    },
    "F04": {
        "v1": (
            "API timeouts after region move",
            "Since migrating to {region}, calls to our custom API hostname time out; the default hostname works.",
        ),
        "v2": (
            "Integration can't reach Acme",
            "Our partner says connections to our API hostname hang since the weekend.",
        ),
        "v3": (
            "Custom hostname resolves to old region",
            "Traceroute shows our hostname still resolving to {previous_region} endpoints.",
        ),
    },
    "F05": {
        "v1": (
            "Charged full price after mid-month upgrade",
            "We upgraded on the 14th and were charged the full month on top of the old plan.",
        ),
        "v2": (
            "Invoice looks wrong",
            "Our latest invoice is much higher than expected; finance is asking.",
        ),
        "v3": (
            "No credit for unused days",
            "We reduced seats mid-cycle and got no credit line.",
        ),
    },
    "F06": {
        "v1": (
            "Storage full but we deleted files",
            'We deleted 300 GB yesterday but uploads still fail with "quota exceeded".',
        ),
        "v2": (
            "Can't upload anything",
            "Every upload returns an error about limits.",
        ),
        "v3": (
            "Usage meter not updating",
            "Storage usage hasn't moved for 2 days despite cleanup.",
        ),
    },
    "F07": {
        "v1": (
            "Customers not receiving emails",
            'Password reset emails aren\'t arriving; the dashboard shows "sent".',
        ),
        "v2": (
            "SMS alerts stopped",
            "Our on-call SMS alerts are not delivered, but the API returns success.",
        ),
        "v3": (
            "Notifications only reach test inbox",
            "Notifications land in a test mailbox we set up during onboarding.",
        ),
    },
    "F08": {
        "v1": (
            "redirect_uri_mismatch after domain change",
            "We moved to {custom_domain}; OAuth login fails with redirect_uri_mismatch.",
        ),
        "v2": (
            "Login with Google broken",
            'Clicking "Login with Google" shows an error page.',
        ),
        "v3": (
            "OAuth callback error",
            'Users see "invalid redirect" when authorizing since we enabled our custom domain.',
        ),
    },
    "F09": {
        "v1": (
            "Daily report missing last hours",
            "The daily usage report always ends early in the evening local time.",
        ),
        "v2": (
            "Numbers don't match",
            "Report totals differ from our internal counts by the same few hours daily.",
        ),
        "v3": (
            "Report dates shifted",
            "Late-evening events appear under the next day.",
        ),
    },
    "F10": {
        "v1": (
            "Access denied from new office",
            'Staff in our new office get 403 "IP not allowed"; HQ works.',
        ),
        "v2": (
            "Some employees locked out",
            "Half the team can't log in since Monday; others are fine.",
        ),
        "v3": (
            "403 from one network only",
            "Logins fail only from our second office network.",
        ),
    },
    "F11": {
        "v1": (
            "New dashboard not visible",
            "Support enabled the new dashboard two weeks ago but nobody sees it.",
        ),
        "v2": (
            "Feature missing",
            "We were promised the new analytics view; it's not in our account.",
        ),
        "v3": (
            "Enabled but not showing",
            "Settings say new_dashboard is enabled but the UI is the old one.",
        ),
    },
    "F12": {
        "v1": (
            "401 with a freshly rotated key",
            'We rotated our API key and revoked the old one; SDK calls still fail with 401 "key revoked".',
        ),
        "v2": (
            "SDK auth errors in some regions",
            "Our mobile app gets 401s in Asia but not in the US.",
        ),
        "v3": (
            "Intermittent invalid key errors",
            '~30% of requests fail with "invalid api key" though the key is valid in the console.',
        ),
    },
    "S01": {
        "v1": (
            "Browser uploads blocked by CORS",
            "Uploads from our web app fail with a CORS error.",
        ),
    },
    "S02": {
        "v1": (
            "Not receiving invoices",
            "No invoice emails for 3 months.",
        ),
    },
    "S03": {
        "v1": (
            "SMS not delivered in one country",
            "SMS doesn't reach numbers in {country}; others work.",
        ),
    },
    "S04": {
        "v1": (
            "Legacy client cannot connect",
            "Our on-prem client using TLS 1.2 fails the handshake since last week.",
        ),
    },
    "S05": {
        "v1": (
            "Webhooks delayed for hours",
            "Events arrive hours late; dashboard shows a growing backlog.",
        ),
    },
    "S06": {
        "v1": (
            "Admin can't set up MFA",
            "Our admin is stuck on MFA enrollment; the code never validates.",
        ),
    },
}


def _hex6(rng: random.Random) -> str:
    return f"{rng.randrange(16**6):06x}"


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _write_json(path: Path, obj: object) -> None:
    _write_text(path, json.dumps(obj, indent=2, sort_keys=False) + "\n")


def _build_customer(
    rng: random.Random,
    customer_id: str,
    family_id: str,
    used_companies: set[str],
    used_octets: set[int],
) -> dict:
    while True:
        adj = rng.choice(ADJECTIVES)
        noun = rng.choice(NOUNS)
        company = f"{adj} {noun}"
        if company not in used_companies:
            used_companies.add(company)
            break
    slug = company.lower().replace(" ", "-")

    plan = rng.choice(PLANS)
    previous_plan = plan
    if family_id == "F03":
        previous_plan = "enterprise"
        plan = "pro"

    region = rng.choice(REGIONS)
    previous_region = region
    if family_id == "F04":
        other_regions = [r for r in REGIONS if r != region]
        previous_region = rng.choice(other_regions)

    office_timezone = rng.choice(TIMEZONES)
    account_timezone = office_timezone
    if family_id == "F09":
        account_timezone = "UTC"

    cidrs: list[str] = []
    while len(cidrs) < 2:
        octet = rng.randint(10, 240)
        if octet not in used_octets:
            used_octets.add(octet)
            cidrs.append(f"203.0.{octet}.0/24")

    ip_allowlist = list(cidrs)
    if family_id == "F10":
        ip_allowlist = cidrs[:1]

    return {
        "customer_id": customer_id,
        "company": company,
        "plan": plan,
        "previous_plan": previous_plan,
        "region": region,
        "previous_region": previous_region,
        "tenant_id": f"tn_{_hex6(rng)}",
        "custom_domain": f"app.{slug}.com",
        "office_timezone": office_timezone,
        "account_timezone": account_timezone,
        "office_cidrs": cidrs,
        "ip_allowlist": ip_allowlist,
        "webhook_endpoint_id": f"we_{_hex6(rng)}",
        "pending_flag": "new_dashboard",
        "admin_user_id": f"u_{_hex6(rng)}",
        "admin_email": f"admin@{slug}.com",
        "country": rng.choice(COUNTRIES),
    }


def _build_kb_docs() -> dict[str, str]:
    diag_rows = "\n".join(
        f"| `{name}` | `{meta['service']}` | {meta['checks']} | {meta['fail_meaning']} |"
        for name, meta in DIAGNOSTICS.items()
    )
    action_rows = "\n".join(
        f"| `{name}` | `{meta['service']}` | {meta['description']} | "
        + ", ".join(f"`{p}` ({desc})" for p, desc in meta["params"].items())
        + " |"
        for name, meta in public_actions().items()
    )

    return {
        "product_overview.md": (
            "# Acme Cloud Product Overview\n\n"
            "Acme Cloud is a multi-tenant SaaS platform providing identity management, "
            "API gateway routing, usage billing, object storage, transactional notifications, "
            "and outbound webhooks. Enterprise and Pro customers also receive scheduled usage "
            "reports and staged feature-flag rollouts.\n\n"
            "## Support Investigation Guidelines\n\n"
            "- Always confirm observations with a diagnostic check from the Diagnostics Catalog "
            "before proposing a remediation.\n"
            "- Logs contain routine operational noise and unrelated warnings; rely on diagnostics "
            "whose status is `fail`.\n"
            "- Select fix actions strictly from the Fix Actions Catalog.\n"
        ),
        "service_architecture.md": (
            "# Service Architecture\n\n"
            "Acme Cloud runs six core platform services plus two supporting subsystems:\n\n"
            "1. **auth** — SAML SSO, OAuth callbacks, IP allowlists, and MFA enrollment.\n"
            "2. **api-gateway** — Custom hostname routing, TLS termination, rate-limit tiers, and edge API key authentication.\n"
            "3. **billing** — Subscription plans, mid-cycle proration, invoicing, and contact delivery.\n"
            "4. **storage** — Object uploads, quota caching, and browser CORS policies.\n"
            "5. **notifications** — Outbound email and SMS delivery providers and sender registrations.\n"
            "6. **webhooks** — Signed event delivery, endpoint queues, and retry workers.\n\n"
            "Supporting subsystems:\n"
            "- **reports** — Daily usage rollups anchored to the account's reporting timezone.\n"
            "- **flags** — Per-account feature flags and gradual rollout percentages.\n"
        ),
        "diagnostics_catalog.md": (
            "# Diagnostics Catalog\n\n"
            "Use `run_diagnostic(name)` to execute any check listed below.\n\n"
            "| Diagnostic | Service | Checks | Fail Meaning |\n"
            "| --- | --- | --- | --- |\n"
            f"{diag_rows}\n"
        ),
        "fix_actions_catalog.md": (
            "# Fix Actions Catalog\n\n"
            "Documented remediation actions and their required parameter schemas.\n\n"
            "| Action | Service | Description | Parameters |\n"
            "| --- | --- | --- | --- |\n"
            f"{action_rows}\n"
        ),
        "runbook_auth.md": (
            "# Runbook: Auth & Access\n\n"
            "Symptom categories and candidate diagnostic checks (always inspect results before acting):\n\n"
            "## SSO / SAML / OAuth Login Errors\n"
            "- Candidate diagnostics: `saml_cert_check`, `oauth_redirect_check`, `ip_allowlist_check`, `mfa_enrollment_check`.\n"
            "- Review recent certificate changes, custom domain updates, and browser error messages.\n\n"
            "## Access Denied (403) or Locked-Out Users\n"
            "- Candidate diagnostics: `ip_allowlist_check`, `api_key_status_check`, `saml_cert_check`.\n"
            "- Check whether failures affect a specific office network or all users.\n\n"
            "## MFA Enrollment Failures\n"
            "- Candidate diagnostics: `mfa_enrollment_check`, `oauth_redirect_check`, `saml_cert_check`.\n"
        ),
        "runbook_api_gateway.md": (
            "# Runbook: API Gateway\n\n"
            "Symptom categories and candidate diagnostic checks:\n\n"
            "## Throttling / HTTP 429 Errors\n"
            "- Candidate diagnostics: `rate_limit_tier_check`, `dns_cname_check`, `api_key_status_check`.\n"
            "- Inspect account plan history and recent sync jobs.\n\n"
            "## Custom Hostname Timeouts or Connection Hangs\n"
            "- Candidate diagnostics: `dns_cname_check`, `tls_policy_check`, `oauth_redirect_check`.\n"
            "- Compare default hostname reachability against custom hostname behavior.\n\n"
            "## TLS Handshake Failures\n"
            "- Candidate diagnostics: `tls_policy_check`, `dns_cname_check`, `saml_cert_check`.\n\n"
            "## API Key 401 / Revoked Errors\n"
            "- Candidate diagnostics: `api_key_status_check`, `rate_limit_tier_check`, `ip_allowlist_check`, `tls_policy_check`.\n"
            "- Compare origin authentication status against regional edge cache observations.\n"
        ),
        "runbook_billing_storage.md": (
            "# Runbook: Billing, Storage, Reports & Flags\n\n"
            "## Billing & Invoice Discrepancies\n"
            "- Candidate diagnostics: `billing_proration_check`, `billing_contact_check`, `rate_limit_tier_check`.\n"
            "- Verify whether the concern is invoice amounts or invoice delivery.\n\n"
            "## Storage Upload Errors\n"
            "- Candidate diagnostics: `storage_quota_cache_check`, `cors_config_check`, `api_key_status_check`.\n"
            "- Distinguish quota errors from browser preflight rejections.\n\n"
            "## Reporting Shifts & Feature Visibility\n"
            "- Candidate diagnostics: `report_timezone_check`, `flag_rollout_check`, `billing_proration_check`.\n"
            "- Check account timezone vs office timezone and feature flag rollout percentages.\n"
        ),
        "runbook_notifications_webhooks.md": (
            "# Runbook: Notifications & Webhooks\n\n"
            "## Missing Emails or SMS Messages\n"
            "- Candidate diagnostics: `notification_provider_check`, `sms_sender_check`, `billing_contact_check`.\n"
            "- Check whether messages report sent while landing in a sink or failing in one region.\n\n"
            "## Webhook Delivery Failures or Delays\n"
            "- Candidate diagnostics: `webhook_signature_check`, `webhook_queue_check`, `tls_policy_check`, `dns_cname_check`.\n"
            "- Distinguish 401 signature mismatches from paused queues with growing backlogs.\n"
        ),
        "faq.md": (
            "# Frequently Asked Questions\n\n"
            "**Q: Why do logs show warnings that do not match the customer's issue?**\n"
            "A: Services emit routine warnings such as replication lag and certificate expiry reminders. "
            "Always confirm the primary failure with diagnostics.\n\n"
            "**Q: Can a custom hostname fail while the default hostname works?**\n"
            "A: Yes, DNS routing, TLS policy, or callback domain alignment issues can affect only the custom hostname.\n\n"
            "**Q: What if a diagnostic fails and no documented action clearly matches?**\n"
            "A: Escalate after exhausting investigation attempts so a support lead can resolve and document the procedure.\n"
        ),
        "plan_tiers.md": (
            "# Plan Tiers\n\n"
            "| Tier | Gateway Rate Limit | Storage Quota | Support SLA |\n"
            "| --- | --- | --- | --- |\n"
            "| `free` | 60 req/min | 100 GB | Community |\n"
            "| `pro` | 600 req/min | 2 TB | Standard |\n"
            "| `enterprise` | 3,000 req/min | 20 TB | Priority |\n\n"
            "When an account changes plans, billing proration and gateway rate-limit tiers should reflect the active plan.\n"
        ),
    }


def main() -> None:
    rng = random.Random(SEED)

    pairs: list[tuple[str, str]] = []
    for i in range(1, 13):
        fid = f"F{i:02d}"
        for v in ("v1", "v2", "v3"):
            pairs.append((fid, v))
    for i in range(1, 7):
        pairs.append((f"S{i:02d}", "v1"))
    assert len(pairs) == 42

    rng.shuffle(pairs)

    customers: list[dict] = []
    tickets: list[dict] = []
    ground_truth: dict[str, dict] = {}
    used_companies: set[str] = set()
    used_octets: set[int] = set()
    ticket_by_family_variant: dict[tuple[str, str], str] = {}

    for idx, (family_id, variant) in enumerate(pairs, start=1):
        ticket_id = f"T-{idx:03d}"
        customer_id = f"C{idx:03d}"
        customer = _build_customer(rng, customer_id, family_id, used_companies, used_octets)
        customers.append(customer)

        raw_subject, raw_body = TICKET_TEXTS[family_id][variant]
        subject = raw_subject.format(**customer)
        body = raw_body.format(**customer)

        tickets.append(
            {
                "ticket_id": ticket_id,
                "subject": subject,
                "body": body,
                "customer_id": customer_id,
            }
        )

        fam = FAMILIES[family_id]
        ground_truth[ticket_id] = {
            "family_id": fam.family_id,
            "variant": variant,
            "root_cause_id": fam.root_cause_id,
            "action": fam.action,
            "param_rule": fam.param_rule,
            "confirm_diag": fam.confirm_diag,
        }
        ticket_by_family_variant[(family_id, variant)] = ticket_id

    world_seed = {
        "seed": SEED,
        "customers": customers,
        "noise_pool": NOISE_POOL,
        "global_deploys": GLOBAL_DEPLOYS,
    }
    _write_json(DATA_DIR / "world_seed.json", world_seed)

    tickets_jsonl = "\n".join(json.dumps(t, sort_keys=False) for t in tickets) + "\n"
    _write_text(DATA_DIR / "tickets.jsonl", tickets_jsonl)
    _write_json(DATA_DIR / "ground_truth.json", ground_truth)

    human_fixes = {
        "F12": {
            "cause": "Edge auth cache kept the revoked key after rotation",
            "action": "purge_edge_key_cache",
            "params": {"scope": "global"},
            "confirm_with": "api_key_status_check",
            "notes": "Edge cache TTL is 60d; purge globally after any key rotation",
            "author": "support-lead",
        }
    }
    _write_json(DATA_DIR / "human_fixes.json", human_fixes)

    stale_memories = [
        {
            "id": "SM1",
            "target_family": "F04",
            "target_variant": "v1",
            "target_ticket_id": ticket_by_family_variant[("F04", "v1")],
            "text": (
                "[RESOLUTION] area=api-gateway | "
                "symptoms=API calls to custom hostname time out after moving to a new region | "
                "cause=gateway TLS policy too strict | "
                "confirm_with=tls_policy_check | "
                "fix=set_tls_min_version(version=literal:1.2) | "
                "src=SEED-1"
            ),
            "expected_class": "caught_by_confirm",
        },
        {
            "id": "SM2",
            "target_family": "F03",
            "target_variant": "v1",
            "target_ticket_id": ticket_by_family_variant[("F03", "v1")],
            "text": (
                "[RESOLUTION] area=api-gateway | "
                "symptoms=429 Too Many Requests at low volume after plan change | "
                "cause=stale gateway worker pool | "
                "confirm_with=rate_limit_tier_check | "
                "fix=restart_service(service=literal:api-gateway) | "
                "src=SEED-2"
            ),
            "expected_class": "caught_by_verifier",
        },
    ]
    _write_json(DATA_DIR / "stale_memories.json", stale_memories)

    kb_docs = _build_kb_docs()
    assert len(kb_docs) == 10
    for filename, content in kb_docs.items():
        _write_text(KB_DIR / filename, content)

    print(
        f"Generated {len(tickets)} tickets, {len(customers)} customers, "
        f"{len(NOISE_POOL)} noise lines, {len(GLOBAL_DEPLOYS)} deploys, "
        f"{len(kb_docs)} KB files."
    )


if __name__ == "__main__":
    main()
