# Vibe Audit AI

A platform that will audit, improve and build web applications using specialised agents whose findings must be backed by evidence.

**Status: Milestone 1 of 9.** You can create an account, submit applications, authorize testing and review activity. **No audit agent runs yet**, so there are no findings, scores or reports. `GET /api/v1/capabilities` and the Roadmap page list what is available and what is planned.

## Run it

Needs Python 3.12 and Node 24. Docker is not needed.

```powershell
cd apps/api
python -m venv .venv
.venv\Scripts\pip install -r requirements.lock
.venv\Scripts\pip install --no-deps -e .
.venv\Scripts\python -m vibe_audit.dev
```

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
| Browser, accessibility, responsive layout | `apps/web` | `npm run test:e2e` (uses installed Chrome) |

## Documentation

- [Architecture and repository structure](docs/architecture.md)
- [Database schema](docs/database-schema.md)
- [Agent contracts](docs/agent-contracts.md)
- [Orchestration, scoring and prioritisation](docs/orchestration.md)
- [Security model](docs/security-model.md)
- [Milestone plan](docs/milestones.md) and the [Milestone 1 report](docs/milestones/m1-report.md)
- [Decision records](docs/adr)
