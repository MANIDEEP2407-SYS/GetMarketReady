# Vibe Audit AI

A platform that will audit, improve and build web applications using specialised agents whose findings must be backed by evidence.

**Status: Milestone 8 of 9.** You can create an account, submit applications, authorize testing and prove you control a host, write journeys, and run an audit. An audit runs **four agents**. **Network** reads the submitted source code and draws a map of pages, endpoints, datastores and third parties, with every item linked to the lines that show it. **Security** checks the code with its own rules, looks up pinned dependencies in the OSV vulnerability database, and makes passive, read-only checks (headers, TLS, cookies, CORS, exposed files) of live hosts that you have both authorized and proven control of. **Functional** opens those same hosts in a headless browser that can reach nothing else, runs the journeys you write (or approve from drafts) and reports each requirement as passed, failed or not tested, with a Playwright trace and screenshot for every run. Journeys that type or submit never run against production. **Product** measures the same hosts' pages at desktop and phone width: axe-core accessibility rules, load timing, layout shift and sideways scrolling. With a language model configured, it adds a heuristic usability review and a judgement of each stated feature. Both are labelled as a model's opinion, never confirmed, and every suggestion that a feature may not be needed waits for your decision. Then the **Chief** agent compares the four agents' findings. Where they disagree it sends one read-only follow-up, and a finding the follow-up does not settle is shown as *disputed* instead of being dropped. It scores each dimension under published rules: only confirmed findings lower a score, a dimension with too little coverage gets no score, and a confirmed critical or high security finding caps readiness. The report lists findings by priority with the factors shown, links every summary sentence to findings and every finding to evidence, downloads as JSON or PDF, and compares two audits of one application only where both looked. The **Builder** turns a description into a plan, writes the code once you approve the plan, and changes it when you ask. Every version is kept, compared with the one it came from, restorable, and can be sent through the same audit. Generated code is stored, never run here. The **improvement loop** closes the circle: choose findings from an audit, approve a fix for an app the Builder made (or fix your own code), and run a re-audit. Each finding then ends as resolved, not resolved or regressed, with what that rests on. If the re-audit did not really check it again, it says so. Nothing submitted is executed: there is no sandbox yet, so active security tests are not run. Pull request review and fix pull requests need the GitHub App, which is not built. `GET /api/v1/capabilities` and the Roadmap page list what is available and what is planned.

## Run it

Needs Python 3.12 and Node 24. Docker is not needed.

```powershell
cd apps/api
python -m venv .venv
.venv\Scripts\pip install -r requirements.lock
.venv\Scripts\pip install --no-deps -e .
.venv\Scripts\python -m vibe_audit.dev
```

This starts PostgreSQL, the API and the audit worker. Both restart when you save a file under `src`. To run more workers, start `python -m vibe_audit.jobs.worker` in more terminals.

**Browser for the Functional agent.** Journeys run in Chromium through Playwright. Run `.venv\Scripts\python -m playwright install chromium` once; without it, the worker uses an installed Google Chrome. `VIBE_BROWSER_CHANNEL` picks another channel, and `VIBE_JOURNEY_STEP_TIMEOUT_MS`, `VIBE_JOURNEY_MAX_SECONDS` and `VIBE_MAX_JOURNEYS_PER_AUDIT` set the limits (10 s, 90 s and 20).

**Language model (optional).** Audits work without one. To add a plain-language summary of the map, sign in to the Claude Console and set the provider before starting the API:

```powershell
ant auth login   # or set ANTHROPIC_API_KEY
$env:VIBE_MODEL_PROVIDER = "anthropic"
```

Each audit may spend up to `VIBE_AUDIT_MODEL_BUDGET_USD` (default 0.50), and each Builder project up to `VIBE_BUILDER_MODEL_BUDGET_USD` (default 3.00); the budget is checked before every call. Without a model the Builder cannot write code, and each step says so. The model only describes components that the deterministic scan found; it cannot add findings or components.

**Security checks.** Dependency lookups call `https://api.osv.dev` (only package names and versions are sent; set `VIBE_OSV_API_URL` to use a mirror). A live site is checked only after you authorize testing of its host on the application page and serve the verification line shown there at `https://<host>/.well-known/vibe-audit.txt`. Each audit sends at most `VIBE_PROBE_MAX_REQUESTS` (default 40) GET or HEAD requests per host, `VIBE_PROBE_MIN_INTERVAL_SECONDS` (default 0.5) apart.

In a second terminal:

```powershell
cd apps/web
npm install
npm run dev
```

Open http://localhost:3000. The API documentation is at http://localhost:3000/api/docs. Development data is kept in `apps/api/.data`; delete that folder to start again.

## Test it

| What | Where | Command |
|---|---|---|
| API, on real PostgreSQL | `apps/api` | `.venv\Scripts\pytest -n 4` |
| API lint | `apps/api` | `.venv\Scripts\ruff check src tests` |
| Types and lint | `apps/web` | `npm run typecheck` and `npm run lint` |
| Browser, accessibility, responsive layout | `apps/web` | `npm run test:e2e` (uses installed Chrome; starts the API and worker if they are not running) |

GitHub Actions runs all four on every pull request and on pushes to `main` ([.github/workflows/ci.yml](.github/workflows/ci.yml)), against PostgreSQL 16 in a service container and Playwright's Chromium instead of installed Chrome.

## Documentation

- [Architecture and repository structure](docs/architecture.md)
- [Database schema](docs/database-schema.md)
- [Agent contracts](docs/agent-contracts.md)
- [Orchestration, scoring and prioritisation](docs/orchestration.md)
- [Security model](docs/security-model.md)
- [Milestone plan](docs/milestones.md) and the reports for [Milestone 1](docs/milestones/m1-report.md), [Milestone 2](docs/milestones/m2-report.md), [Milestone 3](docs/milestones/m3-report.md), [Milestone 4](docs/milestones/m4-report.md), [Milestone 5](docs/milestones/m5-report.md), [Milestone 6](docs/milestones/m6-report.md), [Milestone 7](docs/milestones/m7-report.md) and [Milestone 8](docs/milestones/m8-report.md)
- [Decision records](docs/adr)
