# Runbook: Auth & Access

Symptom categories and candidate diagnostic checks (always inspect results before acting):

## SSO / SAML / OAuth Login Errors
- Candidate diagnostics: `saml_cert_check`, `oauth_redirect_check`, `ip_allowlist_check`, `mfa_enrollment_check`.
- Review recent certificate changes, custom domain updates, and browser error messages.

## Access Denied (403) or Locked-Out Users
- Candidate diagnostics: `ip_allowlist_check`, `api_key_status_check`, `saml_cert_check`.
- Check whether failures affect a specific office network or all users.

## MFA Enrollment Failures
- Candidate diagnostics: `mfa_enrollment_check`, `oauth_redirect_check`, `saml_cert_check`.
