# Database schema

PostgreSQL 16. UUID primary keys, `timestamptz` everywhere. Migrations live in `apps/api/migrations`.

## Implemented in Milestone 1

```mermaid
erDiagram
  users ||--o{ sessions : has
  users ||--o{ memberships : holds
  workspaces ||--o{ memberships : grants
  workspaces ||--o{ applications : owns
  applications ||--o{ requirements : declares
  applications ||--o{ sources : submits
  applications ||--o{ test_authorizations : permits
```

| Table | Purpose | Notable constraints |
|---|---|---|
| `users` | Account | Unique lower-cased email |
| `sessions` | Login sessions | Unique token hash; expiry and revocation timestamps |
| `workspaces` | Tenant boundary | |
| `memberships` | User role in a workspace | PK (workspace, user); role is owner, admin, member or viewer |
| `applications` | Application under evaluation and its context | Unique (id, workspace_id), the target of composite FKs |
| `requirements` | Expected features, user journeys, external services | Stable IDs, so M4 can map each stated intent to test cases |
| `sources` | URL, GitHub repository, ZIP or document | SHA-256 and size for stored files; composite FK to application |
| `test_authorizations` | Consent for active testing of one host | Statement version, grantor, expiry, revocation |
| `audit_events` | Append-only platform log | Trigger rejects changes; no FKs, so entries outlive their subjects |
| `login_attempts` | Throttling | Email stored as a hash |

## Planned

Created in the milestone that first writes to them, so there are no empty tables implying features that do not exist.

| Table | Key columns | Milestone |
|---|---|---|
| `audits` | application_id, source_snapshot, trigger, state, budget, config_version | M2 |
| `agent_runs` | audit_id, agent, state, attempt, started_at, finished_at, usage, error | M2 |
| `agent_tasks` | agent_run_id, kind, input, state, depends_on | M2 |
| `evidence` | audit_id, method, tool, tool_version, command, storage_key, sha256, captured_at | M2 |
| `components`, `component_edges` | audit_id, kind, name, file refs, observed (static or runtime) | M2 |
| `findings` | audit_id, agent, fingerprint, severity, verification, confidence, component_id | M2 |
| `finding_evidence` | finding_id, evidence_id, relation (supports or contradicts) | M2 |
| `repositories`, `commits`, `pull_requests`, `feature_files` | provider, installation_id, sha, author, changed files | M2 / M6 |
| `test_cases`, `test_executions` | requirement_id, expected, status, evidence_id | M4 |
| `feature_assessments` | requirement_id, classification, rationale, certainty | M5 |
| `scores` | audit_id, dimension, value (nullable), coverage, rules_version, breakdown | M6 |
| `recommendations` | finding_id, impact, likelihood, confidence, effort, priority, decision | M6 |
| `reports` | audit_id, format, storage_key | M6 |
| `builder_projects`, `builder_runs`, `checkpoints` | prompt, plan, diff, approval | M7 |
| `improvement_cycles` | baseline_audit_id, followup_audit_id, finding outcomes | M8 |

`findings.fingerprint` is a hash of (rule, normalised location, component). It deduplicates within an audit and links the same issue across audits and commits, which is what makes "introduced", "existing" and "resolved" computable.
