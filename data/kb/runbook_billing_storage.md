# Runbook: Billing, Storage, Reports & Flags

## Billing & Invoice Discrepancies
- Candidate diagnostics: `billing_proration_check`, `billing_contact_check`, `rate_limit_tier_check`.
- Verify whether the concern is invoice amounts or invoice delivery.

## Storage Upload Errors
- Candidate diagnostics: `storage_quota_cache_check`, `cors_config_check`, `api_key_status_check`.
- Distinguish quota errors from browser preflight rejections.

## Reporting Shifts & Feature Visibility
- Candidate diagnostics: `report_timezone_check`, `flag_rollout_check`, `billing_proration_check`.
- Check account timezone vs office timezone and feature flag rollout percentages.
