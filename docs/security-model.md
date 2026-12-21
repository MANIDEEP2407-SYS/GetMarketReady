# Security model of the platform

## Assets and threats

| Asset | Main threat | Control | Status |
|---|---|---|---|
| Accounts | Credential stuffing, session theft | Argon2id; opaque session tokens stored only as SHA-256; HttpOnly, SameSite=Lax cookie; throttling per email and per address | M1 |
| State-changing requests | CSRF | SameSite plus Origin check on every unsafe method | M1 |
| Tenant data | Cross-tenant access | Every lookup is scoped by workspace membership; composite foreign keys stop child rows pointing across tenants; non-members get 404 | M1 |
| Roles | Privilege escalation | One permission table, enforced by a route dependency | M1 |
| Uploads | Zip bombs, path traversal, symlinks | Size caps before parsing; central directory cap; entry, ratio and total-size limits; nothing is extracted to disk anywhere. Symbolic links are accepted (many real repositories have them) but the reader skips them without reading or following them; anything that extracts archives (M3) must drop them | M1 / M2 |
| Audit log | Tampering | Database trigger rejects UPDATE, DELETE and TRUNCATE on `audit_events` | M1 |
| Outbound requests | SSRF | The platform calls only `api.github.com` (M1) and `codeload.github.com` (M2, archive download). Redirects are followed by hand and only to those HTTPS hosts (GitHub sends renamed repositories to `api.github.com/repositories/<id>`, which is allowed); downloads are size-capped while streaming. Target URLs are validated but never fetched. Fetching (M3) must resolve, check and pin the address at connection time, and recheck each redirect | M1 / M2 |
| Submitted source | Secrets reaching storage or a model; zip bombs; prompt injection | Archives are read in memory with per-file (1 MB) and total (200 MB) limits, never extracted to disk; credential files (`.env`, `.npmrc`, keys) are never read; excerpts and model payloads pass through a secret redactor; model input is wrapped as untrusted data and the model cannot add findings or components. Redaction is pattern-based and will miss unusual secret formats | M2 |
| Repository copies | One workspace reading another's code | Downloaded archives are kept for 7 days (`VIBE_REPOSITORY_CACHE_DAYS`, 0 turns it off), keyed by repository and commit and shared across workspaces. This is safe only because just public repositories can be added; private repositories (GitHub App) must be kept per workspace | M2 |
| Audit data | Cross-tenant access, or citing another audit's evidence | Every audit route filters by workspace; evidence, components and edges reference each other through composite FKs that include the audit ID | M2 |
| Model spend | Runaway cost | Per-audit budget checked before each call with a worst-case estimate; off by default | M2 |
| Third-party credentials | Disclosure | No credentials are accepted yet. From M2: envelope encryption, values write-only over the API, never included in prompts | planned |
| Submitted code | Sandbox escape, network pivot | Rootless containers, read-only root, no host mounts, dropped capabilities, seccomp, CPU/memory/time limits, default-deny egress; gVisor or microVM for shared hosting | planned M3 |

## Authorization for active testing

Recording consent is not proof of control. Two gates apply, and both are required before any active check against a target:

1. **Attestation (M1).** A named user accepts a versioned statement for one host with an expiry. It can be revoked, and it is never inferred.
2. **Proof of control (M3).** A DNS TXT record or a well-known file on that host. Without it, only passive checks run, whatever the attestation says.

Never permitted, with or without authorization: denial of service, destructive payloads, data exfiltration, or testing hosts outside the recorded scope.

## Known limits

- Uploaded files are stored unencrypted on the API host's disk. Use volume encryption until the S3 driver with server-side encryption lands in M9.
- Registration reveals whether an email is already registered. Closing that needs email verification, planned for M9.
- There is no password reset or MFA yet (M9).
- The development database created by `vibe_audit.dev` trusts local connections. It must never be used outside a developer machine.
- The worker runs submitted-source analysis in-process, without a sandbox. M2 only reads files as text and never executes them; anything that runs submitted code waits for the M3 sandbox.
