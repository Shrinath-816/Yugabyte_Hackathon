# Fix Actions Catalog

Documented remediation actions and their required parameter schemas.

| Action | Service | Description | Parameters |
| --- | --- | --- | --- |
| `refresh_saml_metadata` | `auth` | Re-fetches and applies the latest SAML IdP metadata and signing certificate for a tenant. | `tenant_id` (string: tenant identifier (e.g. tn_123abc)) |
| `resync_webhook_secret` | `webhooks` | Synchronizes the active HMAC signing secret version with the customer webhook endpoint. | `endpoint_id` (string: webhook endpoint identifier (e.g. we_123abc)) |
| `reset_rate_limit_tier` | `api-gateway` | Resets the gateway rate-limit tier to match the customer's active subscription plan. | `tier` (string: target plan tier (free, pro, enterprise)) |
| `update_cname_target` | `api-gateway` | Updates the custom API hostname CNAME record to target the specified active region. | `region` (string: target cloud region (e.g. us-east-1, eu-west-1, ap-south-1)) |
| `set_feature_flag` | `billing` | Sets a boolean feature flag value for the customer account. | `flag` (string: feature flag name), `value` (boolean: target flag value (true or false)) |
| `invalidate_quota_cache` | `storage` | Clears cached storage quota usage so actual consumption is recomputed. | `customer_id` (string: customer identifier (e.g. C001)) |
| `update_oauth_redirect_uri` | `auth` | Updates the registered OAuth redirect URI host to match the account custom domain. | `domain` (string: custom domain hostname (e.g. app.example.com)) |
| `set_account_timezone` | `reports` | Updates the account reporting timezone to the specified IANA timezone. | `timezone` (string: IANA timezone name (e.g. America/New_York)) |
| `add_ip_allowlist_range` | `auth` | Adds a CIDR network range to the account's IP allowlist. | `cidr` (string: IPv4 CIDR block (e.g. 203.0.10.0/24)) |
| `set_rollout_percentage` | `flags` | Updates the rollout percentage (0-100) for an enabled feature flag. | `flag` (string: feature flag name), `percentage` (integer: rollout percentage from 0 to 100) |
| `rotate_api_key` | `api-gateway` | Generates a new API key and revokes the specified existing key. | `key_id` (string: API key identifier) |
| `restart_service` | `api-gateway` | Restarts the worker pool for the specified platform service. | `service` (string: service name to restart) |
| `add_cors_origin` | `storage` | Adds an HTTPS origin to the account's storage CORS allowlist. | `origin` (string: full origin URL (e.g. https://app.example.com)) |
| `update_billing_email` | `billing` | Updates the account's invoice contact email address. | `email` (string: destination billing email address) |
| `register_sms_sender` | `notifications` | Registers an approved SMS sender ID for the specified country code. | `country` (string: ISO 3166-1 alpha-2 country code (e.g. US, DE, IN)) |
| `set_tls_min_version` | `api-gateway` | Configures the minimum accepted TLS protocol version on the gateway. | `version` (string: TLS version (e.g. 1.2, 1.3)) |
| `resume_webhook_queue` | `webhooks` | Resumes event delivery for a paused webhook endpoint queue. | `endpoint_id` (string: webhook endpoint identifier (e.g. we_123abc)) |
| `reset_mfa_enrollment` | `auth` | Clears stuck MFA enrollment state so the user can re-enroll cleanly. | `user_id` (string: user identifier (e.g. u_123abc)) |
