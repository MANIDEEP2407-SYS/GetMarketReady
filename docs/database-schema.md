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
| `host_verifications` (M3) | Proof-of-control token for one host of an application | Unique (application, host); composite FK to the application; `verified_at` cleared when a check fails |
| `audit_events` | Append-only platform log | Trigger rejects changes; no FKs, so entries outlive their subjects |
| `login_attempts` | Throttling | Email stored as a hash |

## Implemented in Milestone 2

```mermaid
erDiagram
  applications ||--o{ audits : has
  audits ||--o{ agent_runs : runs
  audits ||--o{ audit_progress : logs
  audits ||--o{ evidence : holds
  audits ||--o{ components : maps
  components ||--o{ component_edges : connects
  audits ||--o{ findings : reports
  findings ||--o{ finding_evidence : cites
  evidence ||--o{ finding_evidence : supports
  audits ||--o{ model_calls : spends
```

| Table | Purpose | Notable constraints |
|---|---|---|
| `jobs` | Work queue | Claimed with `FOR UPDATE SKIP LOCKED`; lease (`locked_until`), attempts, backoff (`run_after`) |
| `audits` | One run over a snapshot of the application's sources | Composite FK (application, workspace); partial unique index allows one queued or running audit per application; budget and config version stored |
| `agent_runs` | One agent's attempt | Coverage (what was and was not checked, with reasons) and the model interpretation kept apart |
| `audit_progress` | Progress messages shown live | |
| `evidence` | What a tool read or ran | Method, tool and version, file locations with redacted excerpts, SHA-256; unique (id, audit_id) |
| `components`, `component_edges` | Architecture map | Every row has a NOT NULL `evidence_id`, with a composite FK (evidence_id, audit_id) so it can only cite evidence from its own audit; `observed` is static in M2 |
| `findings`, `finding_evidence` | Findings and the evidence behind them | Fingerprint unique per audit; severity, verification and confidence checked by the database as well as by the contract; `subject` (M3) names the file, package or URL when the finding is not about a map component |
| `model_calls` | Every language model call | Tokens, cost, status; survives the deletion of a retried run so spend keeps counting |

## Implemented in Milestone 4

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `journeys` | Scripts that check a requirement in a browser | Composite FK (application, workspace); parsed `steps` and the `writes` flag are computed by the server; `status` approved or draft, `origin` user or model; `requirement_id` set null if the requirement is removed |
| `test_results` | One journey or page-load run in an audit | Composite FK to its audit; `status` uses the contract's values; passed, failed and partially passed require `evidence_id` (check constraint), and that evidence must belong to the same audit (composite FK); steps, page errors and blocked hosts kept as JSON |
| `audits.inputs` | Requirements and approved journeys pinned when the audit starts | Later edits do not change what an audit tested |
| `evidence.files` | Trace and screenshot stored with a piece of evidence | Name to storage key, size and SHA-256; keys never leave the server |

## Implemented in Milestone 5

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `page_measurements` | One page measured by the Product agent: desktop and phone timing, layout, axe-core violations, blocked hosts | Composite FK to its audit; `status` measured or blocked; a measured page requires `evidence_id` (check constraint) from the same audit (composite FK) |
| `feature_assessments` | A language model's judgement of one stated feature, and the person's decision | Composite FK to its audit; classification uses the contract's values; certainty between 0 and 1; a negative classification below 0.8 certainty must ask the user (check `uncertain_negative_asks`); decision keep, remove or unsure, with who and when |

## Implemented in Milestone 6

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `audits.scores` | Readiness and dimension scores written by the Chief agent: rules version, value or the reason it is withheld, coverage, deductions, caps | JSON; null until the Chief agent completes. Each deduction names a confirmed finding of the same audit (enforced by the `ChiefResult` contract before saving) |
| `finding_reconciliations` | The Chief agent's decision on one finding: corroborates or contradicts, the standing before and after, a note, the evidence and the related finding | Composite FKs to its audit, finding and run; one per finding; `outcome` can never rank above `previous` (check `never_raises`, order refuted < disputed < hypothesis < verified) |

## Implemented in Milestone 7

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `builder_projects` | A description, its plan, who approved the plan and when, the step in progress (`pending`), the model budget, the application made from it, and the last step's error | State in planning, plan_ready, generating, ready, changing, failed; unique (id, workspace_id) for composite FKs; `application_id` FK to applications (the lookup also filters by workspace) |
| `builder_checkpoints` | One immutable version: number, kind (generated, change, restored), parent, request, summary, file manifest, storage key, SHA-256 and size of its archive, who asked | Composite FK (project_id, workspace_id) with cascade; unique (project_id, number); number >= 1; check `parent_unless_first`: only version 1 has no parent |
| `model_calls.builder_project_id` | Charges a model call to a builder project instead of an audit | `audit_id` is now nullable; check `one_owner`: exactly one of audit_id and builder_project_id; composite FK to builder_projects |

## Implemented in Milestone 8

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `improvement_cycles` | One round of fixing: the baseline audit, the approved fix request and the version it started from, the follow-up audit, and what else changed | Unique (application_id, number); partial unique index: one open cycle per application; the follow-up differs from the baseline; `completed_at` set only when complete; composite FKs keep both audits and the application in the workspace |
| `improvement_findings` | Each chosen finding and its outcome (resolved, not_resolved, regressed, not_checked), a note, what the decision rests on, and the follow-up's findings and evidence | Composite FKs: the finding must belong to the cycle's baseline audit; an outcome needs a note and a decision time |
| `findings` unique (id, audit_id) | Target of the foreign key above | |

## Implemented in Milestone 9

| Table or column | Purpose | Notable constraints |
|---|---|---|
| `users.email_verified_at`, `totp_secret`, `totp_enabled_at`, `totp_last_step` | Confirmed address and two-step sign-in | The secret is encrypted and bound to the user; it cannot be on without a secret (check); the last step makes each code work once |
| `sessions.ip`, `user_agent` | Shown to the owner on the Account page | |
| `account_tokens` | Emailed links: confirm an address, reset a password | Only a hash is stored; purpose checked; used by deleting the row, so a link works once |
| `recovery_codes` | One-time codes for two-step sign-in | Only a hash is stored |
| `invitations` | An address invited to a workspace with a role | Only a hash of the link's token is stored; one open invitation per address and workspace |
| `usage_days` | Audits started and model cost per workspace and day | One row per workspace and day; survives the deletion of what caused it |
| `ci_tokens` | What a build signs in with, for one application | Only a hash is stored; expiry and revocation |
| `ci_runs` | Branch, commit, base branch and baseline of one CI audit | One per audit; the archive is deleted once a later run replaces it |

## Planned

Created in the milestone that first writes to them, so there are no empty tables implying features that do not exist.

| Table | Key columns | Milestone |
|---|---|---|
| `agent_tasks` | agent_run_id, kind, input, state, depends_on | M3 (when agents run in parallel) |
| `repositories`, `commits`, `pull_requests`, `feature_files` | provider, installation_id, sha, author, changed files | G1 / M6 |
| `recommendations` | finding_id, decision (defer, dismiss), who and when; choosing a finding for a cycle is already recorded in `improvement_findings` | later |
| `reports` | audit_id, format, storage_key, signature, for frozen copies shared outside the platform | later |

`findings.fingerprint` is a hash of (rule, normalised location, component). It deduplicates within an audit and links the same issue across audits and commits, which is what makes "introduced", "existing" and "resolved" computable.
