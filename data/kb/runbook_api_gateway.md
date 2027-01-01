# Runbook: API Gateway

Symptom categories and candidate diagnostic checks:

## Throttling / HTTP 429 Errors
- Candidate diagnostics: `rate_limit_tier_check`, `dns_cname_check`, `api_key_status_check`.
- Inspect account plan history and recent sync jobs.

## Custom Hostname Timeouts or Connection Hangs
- Candidate diagnostics: `dns_cname_check`, `tls_policy_check`, `oauth_redirect_check`.
- Compare default hostname reachability against custom hostname behavior.

## TLS Handshake Failures
- Candidate diagnostics: `tls_policy_check`, `dns_cname_check`, `saml_cert_check`.

## API Key 401 / Revoked Errors
- Candidate diagnostics: `api_key_status_check`, `rate_limit_tier_check`, `ip_allowlist_check`, `tls_policy_check`.
- Compare origin authentication status against regional edge cache observations.
