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
  A -->|enqueue| Q[(jobs table)]
  K[Worker: audit pipeline] -->|claim, SKIP LOCKED| Q
  K --> P
  K --> O
  K -->|archive download| GH[codeload.github.com]
  K -->|package names and versions| OSV[api.osv.dev]
  K -->|guarded GET/HEAD, verified hosts only| T[Target application]
  K -->|optional, budgeted| L[LLM gateway]
  K -. planned .-> S[Sandbox runner]
  S -. egress allowlist .-> T
  A -. planned .-> G[GitHub App]
  G -. webhooks .-> A
```

| Container | Role | Status |
|---|---|---|
| Web (Next.js, TypeScript, Tailwind) | UI. Holds no business rules and no database access. | M1 |
| API (FastAPI) | Auth, tenancy, submissions, audit log, starting and reading audits. | M1, M2 |
| PostgreSQL | System of record. | M1 |
| Object storage | Uploaded archives, documents, evidence blobs, reports. Local disk or S3, encrypted by the application ([ADR 0011](adr/0011-production-security-and-operations.md)). | M1 (local), M9 (S3, encryption) |
| Worker (`python -m vibe_audit.jobs.worker`) | Runs audits from a PostgreSQL job queue ([ADR 0004](adr/0004-postgres-job-queue.md)). Same code base and image as the API. | M2 |
| Sandbox runner | Runs tools and submitted code in isolated containers. | planned: needs a container runtime with gVisor or microVM isolation |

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
  contracts/     agent, finding and evidence schemas; enforced when an agent's result is saved
  jobs/          PostgreSQL job queue, leases, retries, worker process        M2
  audits/        audit state machine and pipeline, evidence, map, findings   M2
  analysis/      source reader, stack profiler, static network map, rules,
                 secret redaction                                            M2
  llm/           provider-independent gateway, pricing, Anthropic provider   M2
  net/           guarded outbound HTTP client and read-only prober           M3
  analysis/      + security rules, dependency lockfiles and OSV, live probes M3
  audits/security.py  the Security agent                                     M3
  analysis/      + journey language, Playwright runner                       M4
  net/           + egress proxy for the browser                              M4
  audits/functional.py, targets.py  Functional agent; shared live-host gate  M4
  analysis/      + page measurement (axe-core vendored), product rules        M5
  audits/product.py, results.py  Product agent; requirement results          M5
  audits/chief.py, scoring.py    Chief agent: reconciliation, scores, summary M6
  audits/report.py, comparison.py  report JSON/HTML/PDF and its checker;
                                 comparison of two audits                    M6
  builder/       Application Builder: projects, plan approval, file rules,
                 immutable versions, diffs, audit of a version              M7
  improvements/  improvement cycles: chosen findings, approved fix,
                 re-audit, outcome rules                                    M8
  core/crypto.py, mail.py, storage/encrypted.py, s3.py  encryption at rest, mail, S3   M9
  identity/      + account security, two-step sign-in, members, invitations  M9
  usage/         workspace quotas                                            M9
  ci/            CI tokens, CI audits, the gate's verdict                    M9
  ops.py         backup, restore, key rotation, clean-up                     M9
  --- planned ---
  orchestration/ planning and parallel agents (they run one after another today)
  agents/        (the Security, Functional and Product agents live in audits/ for now)
  tools/         tool execution layer, sandbox client            needs a container runtime
  scm/           Git Intelligence Engine: GitHub App, webhooks   G1 not yet built; G2 PR review, M8
  builder/       running and testing generated apps                needs the sandbox runner
```

Dependency rule: `core` imports no sibling. Feature modules may import `core`, `identity`, `activity` and `storage`. Agents may not import each other; they share information only through the orchestrator.

## 4. Repository structure

```
apps/api/            FastAPI service, Alembic migrations, pytest suite
apps/web/            Next.js app
docs/                architecture, schema, contracts, milestones, ADRs
ci-gate/             GitHub Action that runs the gate
deploy/              production setup for one host (docs/operations.md)
docker-compose.yml   PostgreSQL for container-based development
.claude/launch.json  one-click dev servers
```

## 5. LLM gateway (M2)

`Gateway.complete(db, task, Output, *, workspace_id, audit_id | project_id, budget_usd) -> Output`, where a `Task` carries a purpose, instructions, data and a JSON schema. Each call is charged to exactly one audit or one builder project (M7).

- Off unless `VIBE_MODEL_PROVIDER=anthropic`. The Anthropic provider uses structured output, adaptive effort and server-side refusal fallbacks.
- The budget is checked *before* each call, against a worst-case cost for the prompt size and output limit. Spend from earlier, discarded attempts still counts.
- Replies that fail validation, refusals and provider errors are recorded (`model_calls.status`) and the audit carries on without the model's contribution. Nothing is patched by hand and there is no automatic retry.
- Submitted content is passed only as data inside an `<untrusted_data>` element, with any closing tag in it escaped, after a redactor replaces detected secrets with `[redacted]`. The system prompt says instructions inside it carry no authority. Only a SHA-256 of the prompt is stored.
- In M2 the model can only describe components the deterministic scan already found, addressed by opaque aliases. Unknown aliases are dropped and counted. Its text is labelled as model inference in the API and the UI and is never evidence.

## 6. Git Intelligence Engine (Module 10)

Git is a source of context for all agents rather than a fifth scorer. It arrives in slices, because each depends on the milestone before it:

| Slice | Contents | Milestone |
|---|---|---|
| G0 | Register a public GitHub repository, resolve default branch and commit SHA | M1 |
| G1 | GitHub App, private repositories, read-only clone, history, feature-to-file map | M2 |
| G2 | Webhooks, changed-component routing, targeted pull request review, commit comparison | M6 |
| G3 | Fix branches, diffs, verification evidence, pull request creation | needs G1 |
| G4 | GitHub Action and blocking rules (M9). The trend dashboard is not built | M9 |

Permissions start at `metadata:read` and `contents:read`. `checks:write` and `pull_requests:write` are requested when a user enables PR review, and `contents:write` only when they enable fixes. Blocking rules may reference only *verified* findings that are new relative to the base branch.

`scm/` exposes a `RepositoryProvider` interface (list, read, diff, comment, branch, commit, open PR), which is where GitLab and Bitbucket would plug in.

In production, a proxy sends `/api` straight to the API, on the same origin ([operations.md](operations.md)).

## 7. Platform security

See [security-model.md](security-model.md).
