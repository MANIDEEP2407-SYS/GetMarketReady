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
| Outbound requests | SSRF | The platform calls only `api.github.com` (M1) and `codeload.github.com` (M2, archive download). Redirects are followed by hand and only to those HTTPS hosts (GitHub sends renamed repositories to `api.github.com/repositories/<id>`, which is allowed); downloads are size-capped while streaming. From M3 the platform also calls `api.osv.dev` (package names and versions only) and, for live checks, the submitted hosts themselves, through a guarded client: it resolves DNS itself, refuses the connection if any address is not public (loopback, private, link-local, multicast, reserved), connects to the checked address while keeping the original name for TLS, ignores proxy settings, never follows redirects automatically and refuses hosts outside the audit's scope. GET and HEAD only, 40 requests per host at most, 0.5 s apart | M1 / M2 / M3 |
| Submitted source | Secrets reaching storage or a model; zip bombs; prompt injection | Archives are read in memory with per-file (1 MB) and total (200 MB) limits, never extracted to disk; credential files (`.env`, `.npmrc`, keys) are never read; excerpts and model payloads pass through a secret redactor; model input is wrapped as untrusted data and the model cannot add findings or components. Redaction is pattern-based and will miss unusual secret formats | M2 |
| Repository copies | One workspace reading another's code | Downloaded archives are kept for 7 days (`VIBE_REPOSITORY_CACHE_DAYS`, 0 turns it off), keyed by repository and commit and shared across workspaces. This is safe only because just public repositories can be added; private repositories (GitHub App) must be kept per workspace | M2 |
| Audit data | Cross-tenant access, or citing another audit's evidence | Every audit route filters by workspace; evidence, components and edges reference each other through composite FKs that include the audit ID | M2 |
| Model spend | Runaway cost | Per-audit budget checked before each call with a worst-case estimate; off by default | M2 |
| Live targets | The platform used to scan or attack someone else's site | Live checks need an unexpired testing authorization **and** a proof-of-control token served by the host, checked again at the start of every audit; they are passive (see above). The verification and check routes need the `authorize_testing` permission and are rate-limited to one check per 5 s. Loopback probing exists only for tests and is refused in production settings | M3 |
| Findings | Secrets copied into the audit record | Lines with a credential are stored as "[line withheld]" unless the redactor already masked the value; credential files are reported by name and never read; a served `/.env` is only counted for `KEY=value` lines and never stored | M3 |
| Generated code (M7) | Model-written code harming the platform or its users; endless autonomous changes; runaway spend | Written only after a person approves the plan; one step per action and one step at a time; strict reply schemas and file rules (relative paths only, no `..`, `node_modules`, `.git` or hidden files, text suffixes, size and count limits); immutable versions, restore makes a new one; never executed; files served as `text/plain` with `nosniff` and a `sandbox` CSP, and only paths in the version's manifest; per-project model budget that counts all earlier spending. Audited through the unchanged pipeline (ADR 0009) | M7 |
| Improvement loop (M8) | Unapproved or endless changes; a false "resolved" that hides an open vulnerability | Every step needs a person with `edit`; one open cycle per application and a cycle limit; only apps the Builder made are changed, as new versions; outcomes come from fixed rules, and a finding that was not really checked again is never called resolved | M8 |
| Stored files and secrets (M9) | Stolen disk, bucket or backup; planted or swapped files | AES-256-GCM with a key per file, bound to its place; production refuses files that were never encrypted; keys come from the configuration and are never in a backup; key rotation | M9 |
| Account recovery (M9) | Takeover through a mailbox; guessing codes; reused links | Links work once and expire; a reset ends every session but leaves two-step sign-in on; each code works once; 20 wrong codes a day; the password is asked again before a change to how the account is protected | M9 |
| Members (M9) | Escalation through invitations or role changes | Nobody acts on or invites above their own role; checked under a lock; the last owner cannot leave; an invitation works only for the invited address; removing someone revokes the CI tokens they made | M9 |
| Resources (M9) | One workspace using up the service | Quotas for members, applications, projects, audits a day, storage and model cost, taken under a lock | M9 |
| CI tokens (M9) | A leaked token | Works for one application and only to start a CI audit or read its verdict; hashed, expires, can be revoked | M9 |
| Visitor addresses (M9) | A made-up `X-Forwarded-For` to get past sign-in limits | Believed only from the proxy's own address | M9 |
| Third-party credentials | Disclosure | No credentials for other services are accepted. When they are (GitHub App): encrypted as above, write-only over the API, never in prompts | planned |
| Submitted code | Sandbox escape, network pivot | Not executed anywhere. When it is: rootless containers, read-only root, no host mounts, dropped capabilities, seccomp, CPU/memory/time limits, default-deny egress; gVisor or microVM for shared hosting | planned (needs a container runtime) |

## Authorization for active testing

Recording consent is not proof of control. Two gates apply, and in this version both are required before the platform sends **any** request to a submitted host, even a passive one:

1. **Attestation (M1).** A named user accepts a versioned statement for one host with an expiry. It can be revoked, and it is never inferred.
2. **Proof of control (M3).** The host serves `vibe-audit-verification=<token>` at `/.well-known/vibe-audit.txt`. The token is checked when the user asks and again at the start of every audit; if it is gone, the host is skipped and the coverage list says why. A DNS TXT record is not supported yet.

Active (payload-based) tests are not part of this version at all; they need a sandboxed copy of the application.

**Browser journeys (M4)** pass the same two gates, decided once per audit for every agent. In addition:

- The browser reaches the network only through an egress proxy that forwards to the tested host alone and refuses private addresses (ADR 0006). Requests the page makes to other hosts are blocked and listed in the result.
- Journeys that type, select, tick, press keys or click buttons are skipped when the application is marked production.
- Journeys drafted by a language model are never run until a person approves them.
- Each run uses a fresh browser context with service workers blocked and downloads refused.

**Page measurement (M5)** uses the same gates, runner and proxy. It only loads pages, so it also runs on production. It measures the submitted page and the pages approved journeys open, at most eight per audit. The language model sees page outlines and stated features under aliases, never addresses, ids or credentials. Its opinions are stored as `model_inference` evidence and can never make a finding confirmed (ADR 0007). Feature decisions are recorded and logged. They never change the application.

**Chief agent follow-ups (M6)** are at most a handful of plain GET requests per audit (the home page and up to three mapped endpoints for CORS, one per unreachable page), sent through the same gate, prober, scope check and rate limit as the Security agent's checks, and only to hosts that are authorized and verified. They are stored as evidence. Reconciliation can only lower a finding's standing, never raise it (contract and database constraint). The report PDF is printed by a browser context that is offline, has JavaScript off and aborts every request, from HTML in which every value is escaped, so a submitted name or finding text cannot load anything or run. Report and comparison routes need view permission in the audit's workspace, and only audits of one application can be compared.

Never permitted, with or without authorization: denial of service, destructive payloads, data exfiltration, or testing hosts outside the recorded scope.

## Known limits

- Generated apps are stored but cannot be run or tested here: that needs the sandbox runner. Downloading and running one is the user's own decision, on their own machine.
- Nobody outside the project has reviewed its security. Do that before opening it to the public.
- Registration still reveals whether an email address is registered. Password reset does not.
- The database itself is not encrypted by the application, apart from two-step secrets. It holds names, addresses, findings and code excerpts. Use an encrypted disk.
- Someone who loses their phone and their recovery codes needs the operator, and there is no tool for that yet.
- The CI gate trusts the branch names a build sends: someone who can edit the workflow can avoid it. It compares at most ten lines per rule and file. A new advisory for an unchanged dependency looks new until the base branch is audited again.
- New Builder versions count towards the storage quota but are not stopped by it. The limit on versions per project bounds them.
- The development database created by `vibe_audit.dev` trusts local connections. It must never be used outside a developer machine.
- The worker runs submitted-source analysis in-process, without a sandbox. It only reads files as text and never executes them; anything that runs submitted code waits for the sandbox runner, which needs a container runtime this installation does not have.
- Journey scripts store their test data (such as a test account's password) in plain text, visible to everyone in the workspace. The UI says to use test data only. They are encrypted in backups, but not in the database.
- The Functional agent's browser runs the tested site's JavaScript inside the worker process, contained by Chromium's sandbox and the egress proxy. A shared deployment should run it in a separate container.
- Page outlines sent to the language model include visible text such as headings and button labels. A page that shows personal data in those places would send it to the model provider; audit test environments with test data.
- The certificate check opens its own TLS connection (outside the guarded HTTP client) but applies the same address rules to every resolved address.
