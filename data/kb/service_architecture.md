# Service Architecture

Acme Cloud runs six core platform services plus two supporting subsystems:

1. **auth** — SAML SSO, OAuth callbacks, IP allowlists, and MFA enrollment.
2. **api-gateway** — Custom hostname routing, TLS termination, rate-limit tiers, and edge API key authentication.
3. **billing** — Subscription plans, mid-cycle proration, invoicing, and contact delivery.
4. **storage** — Object uploads, quota caching, and browser CORS policies.
5. **notifications** — Outbound email and SMS delivery providers and sender registrations.
6. **webhooks** — Signed event delivery, endpoint queues, and retry workers.

Supporting subsystems:
- **reports** — Daily usage rollups anchored to the account's reporting timezone.
- **flags** — Per-account feature flags and gradual rollout percentages.
