# Vibe Audit AI

A platform that will audit, improve and build web applications using specialised agents whose findings must be backed by evidence.

**Status: Milestone 2 of 9.** You can create an account, submit applications and authorize testing, and run an audit. An audit runs **one agent, Network**: it reads the submitted source code and draws a map of pages, endpoints, datastores and third parties, with every item linked to the lines that show it, plus a few network findings. The security, functional and product agents do not run yet, nothing is scored, and live sites are not probed. `GET /api/v1/capabilities` and the Roadmap page list what is available and what is planned.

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

**Language model (optional).** Audits work without one. To add a plain-language summary of the map, sign in to the Claude Console and set the provider before starting the API:

```powershell
ant auth login   # or set ANTHROPIC_API_KEY
$env:VIBE_MODEL_PROVIDER = "anthropic"
```

Each audit may spend up to `VIBE_AUDIT_MODEL_BUDGET_USD` (default 0.50); the budget is checked before every call. The model only describes components that the deterministic scan found; it cannot add findings or components.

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
- [Milestone plan](docs/milestones.md) and the reports for [Milestone 1](docs/milestones/m1-report.md) and [Milestone 2](docs/milestones/m2-report.md)
- [Decision records](docs/adr)
