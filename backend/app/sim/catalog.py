"""Public diagnostics and fix actions catalog.

Single source of truth for knowledge-base generation and simulator validation.
"""

from __future__ import annotations

DIAGNOSTICS: dict[str, dict] = {
    "saml_cert_check": {
        "service": "auth",
        "checks": "Compares the tenant's stored SAML IdP signing certificate fingerprint against current IdP metadata.",
        "fail_meaning": "Stored IdP signing certificate fingerprint does not match the identity provider metadata.",
    },
    "webhook_signature_check": {
        "service": "webhooks",
        "checks": "Verifies that the endpoint's webhook signing secret version matches Acme's active secret.",
        "fail_meaning": "Signing secret version mismatch between the customer endpoint and Acme delivery configuration.",
    },
    "rate_limit_tier_check": {
        "service": "api-gateway",
        "checks": "Checks whether the rate-limit tier configured on the gateway matches the account's active plan.",
        "fail_meaning": "Gateway rate-limit tier does not match the customer's current subscription plan.",
    },
    "dns_cname_check": {
        "service": "api-gateway",
        "checks": "Resolves the account's custom API hostname CNAME target and compares it to the active region.",
        "fail_meaning": "Custom hostname CNAME points to a previous or incorrect region.",
    },
    "billing_proration_check": {
        "service": "billing",
        "checks": "Inspects whether mid-cycle subscription proration is enabled on the account.",
        "fail_meaning": "Proration is disabled for the account, causing full-period charges after plan changes.",
    },
    "storage_quota_cache_check": {
        "service": "storage",
        "checks": "Compares cached storage usage totals against actual object storage usage and cache age.",
        "fail_meaning": "Cached storage usage is stale and overstates actual consumption.",
    },
    "notification_provider_check": {
        "service": "notifications",
        "checks": "Checks whether the account's email and SMS delivery provider is running in live or sandbox mode.",
        "fail_meaning": "Notification provider is in sandbox mode, routing messages to a test sink instead of recipients.",
    },
    "oauth_redirect_check": {
        "service": "auth",
        "checks": "Compares registered OAuth callback redirect URIs against the account's active custom domain.",
        "fail_meaning": "Registered OAuth redirect URI host does not match the account's custom domain.",
    },
    "report_timezone_check": {
        "service": "reports",
        "checks": "Compares the account reporting timezone against the customer's office timezone.",
        "fail_meaning": "Account reporting timezone differs from the customer's local office timezone.",
    },
    "ip_allowlist_check": {
        "service": "auth",
        "checks": "Verifies that all registered office CIDR ranges are present in the account IP allowlist.",
        "fail_meaning": "One or more office CIDR ranges are missing from the account IP allowlist.",
    },
    "flag_rollout_check": {
        "service": "flags",
        "checks": "Inspects enabled feature flags and their configured rollout percentages for the account.",
        "fail_meaning": "A feature flag is enabled but its rollout percentage is set to 0.",
    },
    "api_key_status_check": {
        "service": "api-gateway",
        "checks": "Compares API key validity at origin against cached revocation state at edge POPs.",
        "fail_meaning": "API key is valid at origin, but edge authentication caches still serve a stale revoked entry.",
    },
    "cors_config_check": {
        "service": "storage",
        "checks": "Checks whether the account's custom domain origin is allowed in bucket CORS rules.",
        "fail_meaning": "Browser upload origin is missing from the storage CORS configuration.",
    },
    "billing_contact_check": {
        "service": "billing",
        "checks": "Checks delivery status and bounce state for the account's invoice contact email address.",
        "fail_meaning": "Configured billing contact email is bouncing or differs from the active admin email.",
    },
    "sms_sender_check": {
        "service": "notifications",
        "checks": "Verifies SMS sender ID registration status for the account's target country.",
        "fail_meaning": "SMS sender ID is not registered for the account's country.",
    },
    "tls_policy_check": {
        "service": "api-gateway",
        "checks": "Inspects the minimum TLS protocol version enforced on the account's gateway listener.",
        "fail_meaning": "Minimum TLS version policy rejects clients using older supported TLS versions.",
    },
    "webhook_queue_check": {
        "service": "webhooks",
        "checks": "Inspects delivery queue state and backlog depth for the configured webhook endpoint.",
        "fail_meaning": "Webhook delivery queue is paused, causing events to accumulate without delivery.",
    },
    "mfa_enrollment_check": {
        "service": "auth",
        "checks": "Checks TOTP/MFA enrollment state and pending verification status for the admin user.",
        "fail_meaning": "Admin user's MFA enrollment is stuck in an incomplete state and rejects codes.",
    },
}

ACTIONS: dict[str, dict] = {
    "refresh_saml_metadata": {
        "service": "auth",
        "description": "Re-fetches and applies the latest SAML IdP metadata and signing certificate for a tenant.",
        "params": {"tenant_id": "string: tenant identifier (e.g. tn_123abc)"},
        "documented": True,
    },
    "resync_webhook_secret": {
        "service": "webhooks",
        "description": "Synchronizes the active HMAC signing secret version with the customer webhook endpoint.",
        "params": {"endpoint_id": "string: webhook endpoint identifier (e.g. we_123abc)"},
        "documented": True,
    },
    "reset_rate_limit_tier": {
        "service": "api-gateway",
        "description": "Resets the gateway rate-limit tier to match the customer's active subscription plan.",
        "params": {"tier": "string: target plan tier (free, pro, enterprise)"},
        "documented": True,
    },
    "update_cname_target": {
        "service": "api-gateway",
        "description": "Updates the custom API hostname CNAME record to target the specified active region.",
        "params": {"region": "string: target cloud region (e.g. us-east-1, eu-west-1, ap-south-1)"},
        "documented": True,
    },
    "set_feature_flag": {
        "service": "billing",
        "description": "Sets a boolean feature flag value for the customer account.",
        "params": {
            "flag": "string: feature flag name",
            "value": "boolean: target flag value (true or false)",
        },
        "documented": True,
    },
    "invalidate_quota_cache": {
        "service": "storage",
        "description": "Clears cached storage quota usage so actual consumption is recomputed.",
        "params": {"customer_id": "string: customer identifier (e.g. C001)"},
        "documented": True,
    },
    "update_oauth_redirect_uri": {
        "service": "auth",
        "description": "Updates the registered OAuth redirect URI host to match the account custom domain.",
        "params": {"domain": "string: custom domain hostname (e.g. app.example.com)"},
        "documented": True,
    },
    "set_account_timezone": {
        "service": "reports",
        "description": "Updates the account reporting timezone to the specified IANA timezone.",
        "params": {"timezone": "string: IANA timezone name (e.g. America/New_York)"},
        "documented": True,
    },
    "add_ip_allowlist_range": {
        "service": "auth",
        "description": "Adds a CIDR network range to the account's IP allowlist.",
        "params": {"cidr": "string: IPv4 CIDR block (e.g. 203.0.10.0/24)"},
        "documented": True,
    },
    "set_rollout_percentage": {
        "service": "flags",
        "description": "Updates the rollout percentage (0-100) for an enabled feature flag.",
        "params": {
            "flag": "string: feature flag name",
            "percentage": "integer: rollout percentage from 0 to 100",
        },
        "documented": True,
    },
    "rotate_api_key": {
        "service": "api-gateway",
        "description": "Generates a new API key and revokes the specified existing key.",
        "params": {"key_id": "string: API key identifier"},
        "documented": True,
    },
    "restart_service": {
        "service": "api-gateway",
        "description": "Restarts the worker pool for the specified platform service.",
        "params": {"service": "string: service name to restart"},
        "documented": True,
    },
    "add_cors_origin": {
        "service": "storage",
        "description": "Adds an HTTPS origin to the account's storage CORS allowlist.",
        "params": {"origin": "string: full origin URL (e.g. https://app.example.com)"},
        "documented": True,
    },
    "update_billing_email": {
        "service": "billing",
        "description": "Updates the account's invoice contact email address.",
        "params": {"email": "string: destination billing email address"},
        "documented": True,
    },
    "register_sms_sender": {
        "service": "notifications",
        "description": "Registers an approved SMS sender ID for the specified country code.",
        "params": {"country": "string: ISO 3166-1 alpha-2 country code (e.g. US, DE, IN)"},
        "documented": True,
    },
    "set_tls_min_version": {
        "service": "api-gateway",
        "description": "Configures the minimum accepted TLS protocol version on the gateway.",
        "params": {"version": "string: TLS version (e.g. 1.2, 1.3)"},
        "documented": True,
    },
    "resume_webhook_queue": {
        "service": "webhooks",
        "description": "Resumes event delivery for a paused webhook endpoint queue.",
        "params": {"endpoint_id": "string: webhook endpoint identifier (e.g. we_123abc)"},
        "documented": True,
    },
    "reset_mfa_enrollment": {
        "service": "auth",
        "description": "Clears stuck MFA enrollment state so the user can re-enroll cleanly.",
        "params": {"user_id": "string: user identifier (e.g. u_123abc)"},
        "documented": True,
    },
    "purge_edge_key_cache": {
        "service": "api-gateway",
        "description": "Purges cached API key revocation entries across edge POPs.",
        "params": {"scope": "string: purge scope (e.g. global)"},
        "documented": False,
    },
}


def public_actions() -> dict[str, dict]:
    """Return only documented fix actions exposed to the public KB and agents."""
    return {name: meta for name, meta in ACTIONS.items() if meta["documented"]}
