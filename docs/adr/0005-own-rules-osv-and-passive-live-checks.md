# ADR 0005: Own security rules, OSV for dependencies, passive live checks only

**Status:** accepted, 2026-12-21.

**Context.** Milestone 3 asks for SAST, dependency (SCA) and secret scanning, proof of host control, scoped dynamic testing and a sandbox runner. Three constraints shape what can be built now:

- The usual scanners (Semgrep, gitleaks, Trivy, ZAP) are separate programs. Running them safely means pinned, mirrored images in containers, and Docker does not start on the development machine (ADR 0003).
- Semgrep's maintained rule packs are licensed in a way that restricts use in a competing service (see the risk table in `milestones.md`).
- The brief forbids unauthorized, destructive or denial-of-service testing, and the platform must not become a way to attack third parties.

**Decision.**

1. **Static rules are our own** (`analysis/sast.py`, `analysis/security_rules.py`): per-line patterns for JavaScript/TypeScript and Python covering SQL and command injection, `eval`, disabled TLS verification, unverified JWTs, debug mode, raw HTML and weak password hashing, plus token shapes for well-known providers and committed credential files. A rule is *verified* only when the line itself is the problem (a token with a provider's exact shape, `verify=False`); anything that depends on data flow stays a *hypothesis* with confidence of at most 0.5. Test code is checked for secrets only; minified bundles are not checked for code patterns.
2. **Dependencies are checked against OSV** (`api.osv.dev`), for exact versions only: lockfiles (`package-lock.json` v1–v3, `poetry.lock`, `uv.lock`, `pdm.lock`) and `==` pins. Ranges are counted and reported as not checked, never guessed. Only ecosystem, package name and version are sent; no code leaves the platform. Development-only packages are one severity level lower.
3. **Live checks are passive and need two gates**: an active testing authorization for the host and proof of control (a token served at `/.well-known/vibe-audit.txt`, checked again at the start of every audit). They use GET and HEAD only, at most 40 requests per host, at least 0.5 s apart, through a client that resolves DNS itself, refuses non-public addresses at connect time, never follows redirects automatically and refuses any host outside the scope. Checks: HTTPS and redirects, certificate validity and expiry, HSTS, CSP, framing, `nosniff`, cookie flags, CORS reflection with credentials, version disclosure, and whether `/.git/HEAD` or `/.env` are served (for `/.env`, only the number of `KEY=value` lines is used; the body is never stored).
4. **No sandbox and no active tests in this version.** Nothing submitted is executed. Payload-based testing waits for a sandboxed copy of the application, which needs a container runtime with gVisor or microVM isolation.

**Consequences.**

- No external binaries or rule packs to license, pin or mirror; everything is tested in this repository.
- Pattern rules miss anything that needs data flow across lines or files, and they will produce false positives on unusual code. Rules were run on three public repositories: on `juice-shop/juice-shop` they found the injectable queries the project plants on purpose, and two sources of noise (equality comparisons and minified bundles) were fixed.
- Dependency results depend on OSV being reachable. When it is not, the audit continues and says the check was not performed.
- The OSV lookup sends dependency names and versions to a third party. Private repositories (GitHub App, later) may need an opt-out or a local mirror.
- Swapping in Semgrep, Opengrep or gitleaks later changes only the `analysis` modules: findings already carry the tool name and version as evidence.
