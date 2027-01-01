# Diagnostics Catalog

Use `run_diagnostic(name)` to execute any check listed below.

| Diagnostic | Service | Checks | Fail Meaning |
| --- | --- | --- | --- |
| `saml_cert_check` | `auth` | Compares the tenant's stored SAML IdP signing certificate fingerprint against current IdP metadata. | Stored IdP signing certificate fingerprint does not match the identity provider metadata. |
| `webhook_signature_check` | `webhooks` | Verifies that the endpoint's webhook signing secret version matches Acme's active secret. | Signing secret version mismatch between the customer endpoint and Acme delivery configuration. |
| `rate_limit_tier_check` | `api-gateway` | Checks whether the rate-limit tier configured on the gateway matches the account's active plan. | Gateway rate-limit tier does not match the customer's current subscription plan. |
| `dns_cname_check` | `api-gateway` | Resolves the account's custom API hostname CNAME target and compares it to the active region. | Custom hostname CNAME points to a previous or incorrect region. |
| `billing_proration_check` | `billing` | Inspects whether mid-cycle subscription proration is enabled on the account. | Proration is disabled for the account, causing full-period charges after plan changes. |
| `storage_quota_cache_check` | `storage` | Compares cached storage usage totals against actual object storage usage and cache age. | Cached storage usage is stale and overstates actual consumption. |
| `notification_provider_check` | `notifications` | Checks whether the account's email and SMS delivery provider is running in live or sandbox mode. | Notification provider is in sandbox mode, routing messages to a test sink instead of recipients. |
| `oauth_redirect_check` | `auth` | Compares registered OAuth callback redirect URIs against the account's active custom domain. | Registered OAuth redirect URI host does not match the account's custom domain. |
| `report_timezone_check` | `reports` | Compares the account reporting timezone against the customer's office timezone. | Account reporting timezone differs from the customer's local office timezone. |
| `ip_allowlist_check` | `auth` | Verifies that all registered office CIDR ranges are present in the account IP allowlist. | One or more office CIDR ranges are missing from the account IP allowlist. |
| `flag_rollout_check` | `flags` | Inspects enabled feature flags and their configured rollout percentages for the account. | A feature flag is enabled but its rollout percentage is set to 0. |
| `api_key_status_check` | `api-gateway` | Compares API key validity at origin against cached revocation state at edge POPs. | API key is valid at origin, but edge authentication caches still serve a stale revoked entry. |
| `cors_config_check` | `storage` | Checks whether the account's custom domain origin is allowed in bucket CORS rules. | Browser upload origin is missing from the storage CORS configuration. |
| `billing_contact_check` | `billing` | Checks delivery status and bounce state for the account's invoice contact email address. | Configured billing contact email is bouncing or differs from the active admin email. |
| `sms_sender_check` | `notifications` | Verifies SMS sender ID registration status for the account's target country. | SMS sender ID is not registered for the account's country. |
| `tls_policy_check` | `api-gateway` | Inspects the minimum TLS protocol version enforced on the account's gateway listener. | Minimum TLS version policy rejects clients using older supported TLS versions. |
| `webhook_queue_check` | `webhooks` | Inspects delivery queue state and backlog depth for the configured webhook endpoint. | Webhook delivery queue is paused, causing events to accumulate without delivery. |
| `mfa_enrollment_check` | `auth` | Checks TOTP/MFA enrollment state and pending verification status for the admin user. | Admin user's MFA enrollment is stuck in an incomplete state and rejects codes. |
