# Security model of the platform

## Assets and threats

| Asset | Main threat | Control | Status |
|---|---|---|---|
| Accounts | Credential stuffing, session theft | Argon2id; opaque session tokens stored only as SHA-256; HttpOnly, SameSite=Lax cookie; throttling per email and per address | M1 |
| State-changing requests | CSRF | SameSite plus Origin check on every unsafe method | M1 |
| Tenant data | Cross-tenant access | Every lookup is scoped by workspace membership; composite foreign keys stop child rows pointing across tenants; non-members get 404 | M1 |
| Roles | Privilege escalation | One permission table, enforced by a route dependency | M1 |
| Uploads | Zip bombs, path traversal, symlinks | Size caps before parsing; central directory cap; entry, ratio and total-size limits; nothing is extracted in the API process | M1 |
| Audit log | Tampering | Database trigger rejects UPDATE, DELETE and TRUNCATE on `audit_events` | M1 |
| Outbound requests | SSRF | M1 makes outbound calls only to `api.github.com`. Target URLs are validated but never fetched. Fetching (M2) must resolve, check and pin the address at connection time, and recheck each redirect | M1 / M2 |
| Third-party credentials | Disclosure | No credentials are accepted yet. From M2: envelope encryption, values write-only over the API, never included in prompts | planned |
| Submitted code | Sandbox escape, network pivot | Rootless containers, read-only root, no host mounts, dropped capabilities, seccomp, CPU/memory/time limits, default-deny egress; gVisor or microVM for shared hosting | planned M3 |

## Authorization for active testing

Recording consent is not proof of control. Two gates apply, and both are required before any active check against a target:

1. **Attestation (M1).** A named user accepts a versioned statement for one host with an expiry. It can be revoked, and it is never inferred.
2. **Proof of control (M3).** A DNS TXT record or a well-known file on that host. Without it, only passive checks run, whatever the attestation says.

Never permitted, with or without authorization: denial of service, destructive payloads, data exfiltration, or testing hosts outside the recorded scope.

## Known limits in M1

- Uploaded files are stored unencrypted on the API host's disk. Use volume encryption until the S3 driver with server-side encryption lands in M9.
- Registration reveals whether an email is already registered. Closing that needs email verification, planned for M9.
- There is no password reset or MFA yet (M9).
- The development database created by `vibe_audit.dev` trusts local connections. It must never be used outside a developer machine.
