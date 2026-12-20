# System architecture

Status: accepted for Milestone 1. Anything marked **planned** has no code yet. `GET /api/v1/capabilities` is the runtime source of truth for what exists.

## 1. Principles

1. **Evidence before opinion.** A finding is *verified* only when a deterministic tool or an observed run supports it. Model reasoning alone yields a *hypothesis*, and the two are never displayed or scored alike.
2. **Unknown is a valid result.** A dimension with too little coverage has no score. It does not get 0, 100 or an estimate.
3. **Submitted code is hostile.** It is parsed as data in the API process and executed only in disposable sandboxes.
4. **Modular monolith.** One deployable API and one worker image. Modules talk through typed interfaces, so a later split changes transport and not design.
5. **Humans approve consequences.** Active testing, code changes, pull requests and deploys each need their own explicit approval.

## 2. Containers

```mermaid
flowchart LR
  B[Browser] -->|same origin| W[Next.js web]
  W -->|/api rewrite| A[FastAPI monolith]
  A --> P[(PostgreSQL)]
  A --> O[(Object storage)]
  A -. planned M2 .-> R[(Redis)]
  R -. planned .-> K[Workers: orchestrator + agents]
  K -. planned .-> P
  K -. planned .-> O
  K -. planned .-> S[Sandbox runner]
  S -. egress allowlist .-> T[Target application]
  K -. planned .-> L[LLM provider gateway]
  A -. planned .-> G[GitHub App]
  G -. webhooks .-> A
```

| Container | Role | Status |
|---|---|---|
| Web (Next.js, TypeScript, Tailwind) | UI. Holds no business rules and no database access. | M1 |
| API (FastAPI) | Auth, tenancy, submissions, audit log. Later: audit control and WebSocket progress. | M1 |
| PostgreSQL | System of record. | M1 |
| Object storage | Uploaded archives, documents, evidence blobs, reports. Local disk driver in M1, S3 driver in M9. | M1 (local) |
| Redis + Celery workers | Long-running agent work, event fan-out. | M2 |
| Sandbox runner | Runs tools and submitted code in isolated containers. | M3 |

The browser only ever talks to the web origin. Next.js rewrites `/api/*` to the API, so the session cookie stays first-party and the API needs no CORS allowance.

## 3. API modules

```
vibe_audit/
  core/          settings, database, errors, HTTP middleware
  identity/      users, sessions, workspaces, roles
  applications/  applications, requirements, sources, testing authorizations
  activity/      append-only audit log
  storage/       object storage interface + local driver
  capabilities/  registry of what is available and what is planned
  contracts/     agent, finding and evidence schemas (no execution)
  --- planned ---
  orchestration/ Chief Intelligence Agent, plans, budgets        M2 skeleton, M6 complete
  agents/        network M2, security M3, functional M4, product M5
  tools/         tool execution layer, sandbox client            M2-M3
  evidence/      evidence repository                             M2
  llm/           provider-independent gateway, redaction         M2
  scm/           Git Intelligence Engine: GitHub App, webhooks   M2, M6, M8
  scoring/ reports/                                              M6
  builder/                                                       M7
```

Dependency rule: `core` imports no sibling. Feature modules may import `core`, `identity`, `activity` and `storage`. Agents may not import each other; they share information only through the orchestrator.

## 4. Repository structure

```
apps/api/            FastAPI service, Alembic migrations, pytest suite
apps/web/            Next.js app
docs/                architecture, schema, contracts, milestones, ADRs
docker-compose.yml   PostgreSQL for container-based development
.claude/launch.json  one-click dev servers
```

## 5. LLM gateway (planned, M2)

`LLMProvider.complete(request: StructuredRequest[T]) -> StructuredResponse[T]`

- Callers pass an output schema. Replies that fail validation are retried once and then recorded as an agent error, never patched by hand.
- Every prompt passes through a redactor that replaces detected secrets with stable placeholders.
- Submitted content (source files, web pages, READMEs) is wrapped as untrusted data. Instructions found inside it carry no authority, and tools available to an agent are fixed by its task, not by what it reads.
- Token and cost usage is recorded per call and charged against the audit's budget.

## 6. Git Intelligence Engine (Module 10)

Git is a source of context for all agents rather than a fifth scorer. It arrives in slices, because each depends on the milestone before it:

| Slice | Contents | Milestone |
|---|---|---|
| G0 | Register a public GitHub repository, resolve default branch and commit SHA | M1 |
| G1 | GitHub App, private repositories, read-only clone, history, feature-to-file map | M2 |
| G2 | Webhooks, changed-component routing, targeted pull request review, commit comparison | M6 |
| G3 | Fix branches, diffs, verification evidence, pull request creation | M8 |
| G4 | GitHub Action, blocking rules, trend dashboard | M9 |

Permissions start at `metadata:read` and `contents:read`. `checks:write` and `pull_requests:write` are requested when a user enables PR review, and `contents:write` only when they enable fixes. Blocking rules may reference only *verified* findings that are new relative to the base branch.

`scm/` exposes a `RepositoryProvider` interface (list, read, diff, comment, branch, commit, open PR), which is where GitLab and Bitbucket would plug in.

## 7. Platform security

See [security-model.md](security-model.md).
