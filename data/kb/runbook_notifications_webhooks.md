# Runbook: Notifications & Webhooks

## Missing Emails or SMS Messages
- Candidate diagnostics: `notification_provider_check`, `sms_sender_check`, `billing_contact_check`.
- Check whether messages report sent while landing in a sink or failing in one region.

## Webhook Delivery Failures or Delays
- Candidate diagnostics: `webhook_signature_check`, `webhook_queue_check`, `tls_policy_check`, `dns_cname_check`.
- Distinguish 401 signature mismatches from paused queues with growing backlogs.
