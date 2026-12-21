# Milestone 3 report

Completed 2026-12-21, except the sandbox runner and active (payload-based) tests, which need a container runtime this installation does not have.

## Works

| Area | Behaviour |
|---|---|
| Security agent | Runs after the Network agent in every audit, with its own run, coverage and findings. Its result is validated against the agent contract before anything is saved |
| Static rules | Own per-line rules for JavaScript/TypeScript and Python ([ADR 0005](../adr/0005-own-rules-osv-and-passive-live-checks.md)). *Verified* when the line itself is the problem: provider-shaped tokens, committed credential files, disabled TLS verification, unverified JWTs, debug mode. *Hypothesis* (confidence ≤ 0.5) when data flow decides it: SQL and command injection, `eval`, raw HTML, weak password hashing, secret-looking assignments. Test code is checked for secrets only, minified bundles not at all for code patterns |
| Secrets | A line with a credential is stored as "[line withheld]" unless the redactor already masked the value. Credential files are reported by name and never read |
| Dependencies | `package-lock.json` (v1–v3), `poetry.lock`, `uv.lock`, `pdm.lock` and `==` pins in `requirements*.txt`, looked up in OSV by exact version. Ranges are counted and reported as not checked. Development-only packages are one severity lower. Advice names the lowest stable version that fixes every listed advisory. An OSV outage leaves the audit running and says the check was not performed |
| Proof of control | The application page gives the owner a token to serve at `/.well-known/vibe-audit.txt` and a "Check now" button (one check per 5 s). Every audit checks it again before contacting the host |
| Live checks | Only for hosts with an unexpired authorization **and** proven control. Passive and read-only: HTTPS and redirect, certificate validity and expiry, HSTS, CSP, framing, `nosniff`, cookie flags, CORS reflection with credentials, version disclosure, served `/.git/HEAD` or `/.env`. Findings are marked *observed at runtime* and cite the URL |
| Outbound guard | `net/guarded.py`: resolves DNS itself and refuses the connection if any address is not public, connects to the checked address with the original name for TLS, ignores proxy settings, no automatic redirects, scope enforced in both the client and the connection layer. GET and HEAD only, 40 requests per host, 0.5 s apart |
| Web | Proof-of-control panel; audit page with both agents, findings labelled by agent with their subject (file, package or URL), coverage per agent, and the new progress stages; capability list and public pages updated |

## How it was checked

- **188 API tests** on PostgreSQL 16. The acceptance tests audit a fixture with 14 planted problems (secrets, injection, `eval`, disabled TLS, unverified JWT, debug mode, raw HTML, MD5 passwords, a committed `.env`, vulnerable lodash, Django and Flask pins, an unpinned requirement, a dev-only jest) and check each one, with its file and line; a clean fixture must produce no verified high. Live checks run against a local test server in an insecure and a clean configuration, and the tests confirm that an unauthorized, unverified or token-less host receives no request other than the proof itself, that redirects to other hosts are refused, and that private addresses and DNS answers pointing at them are refused.
- **20 protections removed one at a time** in a copy of the code, to confirm a test fails without each (see below).
- **12 browser tests**, one extended to get a verification file and run axe (WCAG 2.2 AA rules) on the new panel. The planted-flaws app was also audited by hand through the UI.
- **Three public repositories** through the static rules and a real OSV lookup:
  - `gothinkster/node-express-realworld-example-app`: no rule matches; 733 pinned packages, 43 with advisories, nearly all development-only.
  - `fastapi/full-stack-fastapi-template`: two committed `.env` files reported (they are the template's sample settings, so the finding is correct but expected); 95 packages from `uv.lock`, none vulnerable; 54 unpinned `package.json` entries reported as not checked.
  - `juice-shop/juice-shop` (deliberately insecure): the injectable `sequelize.query` calls the project plants were found. Two sources of noise were fixed and are covered by tests: `innerHTML ===` comparisons, and minified vendor bundles.

Testing found seven defects, all fixed:

- Upgrade advice named a pre-release of the next major version.
- The certificate check crashed when a name did not resolve, and it checked only the first address returned.
- Advisory details were fetched one at a time: 31 s for Django 3.2's 72 advisories, now 7 s.
- The Network run showed as running while the Security agent worked.
- The progress count said "files" when it counted groups.
- The redactor did not recognise Google API keys, so one would have been stored in full if the separate withholding step ever failed.
- Two protections (whole-result validation in both agents) had no test that would notice their removal.

## Mutation checks

Each protection below was removed in a copy of the code, and the named tests were run against it. All 20 are now caught, each by a failing assertion about that protection.

| Milestone 3 protection | Result |
|---|---|
| Guard: hosts outside the scope | Caught |
| Guard: non-public addresses | Caught |
| Prober: scope check | Caught |
| Prober: read-only methods | Caught |
| Live checks need an authorization | Caught |
| Proof of control checked again at audit time | Caught |
| Credential lines withheld | Missed at first: the redactor already masked every planted token. Now caught by a test that disables the redactor |
| Google API keys redacted | Added after the miss above showed the redactor did not know that shape; caught |
| Security agent validates its whole result | Missed at first; caught by a new test |
| Only exact versions sent to OSV | Missed at first: the fixture had no `>=` or `~=` lines. Caught by a new test |

The ten Milestone 2 protections were rerun and are all caught. One line, which cleared the body of a served `/.env` after counting its lines, turned out to protect nothing (the response is never stored either way) and was removed instead of being listed as a protection.

**Correction to the Milestone 2 report.** The mutation tool copied the source but not the database migrations, so tests that need a database failed for that reason rather than because of the mutation. That made a missing check look caught. Removing the Network agent's whole-result contract validation was in fact not caught: the test broke a rule that each finding already checks by itself. A new test breaks a whole-result rule (a verified finding backed only by model inference), and the tool now copies the migrations.

## Not done

- **Sandbox runner.** Nothing submitted is executed. It needs a container runtime with gVisor or microVM isolation; Docker Desktop does not start on this machine.
- **Active tests** (injection payloads, authentication and access-control testing). They need a sandboxed copy of the application and are not part of this version. The coverage list says so on every audit.
- **External scanners** (Semgrep or Opengrep, gitleaks, Trivy, ZAP). Our rules are per-line patterns: no data flow across lines or files, no languages beyond JavaScript/TypeScript and Python.
- **Lockfiles not read**: `yarn.lock`, `pnpm-lock.yaml`, `Pipfile.lock`, `go.sum`, `Cargo.lock`, `Gemfile.lock`. Their dependencies are not checked.
- **DNS TXT proof of control.** Only the well-known file is supported.
- **Reachability.** A vulnerable dependency is reported whether or not the application calls the affected code.
- The OSV lookup sends package names and versions to Google's OSV service.
