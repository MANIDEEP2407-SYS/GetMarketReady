# Agent contracts

The contracts are code: [`apps/api/src/vibe_audit/contracts`](../apps/api/src/vibe_audit/contracts). They are validated Pydantic models with tests. The Network agent (M2) and the Security agent (M3) each build an `AgentResult` from what they found and save nothing if validation fails; tests check this. The other models wait for the agents that will use them.

## Shared shapes

| Model | Meaning |
|---|---|
| `AgentTask` | What the orchestrator asks for: objective, inputs, allowed tools, budget |
| `Evidence` | One captured fact: method, tool and version, summary, artifact hash |
| `Finding` | One issue, with severity, verification state, confidence and evidence IDs |
| `CoverageItem` | What was checked, or why it was not |
| `AgentResult` | Findings, evidence, coverage and errors from one run |
| `TestCaseResult` | One expected behaviour compared with what happened |
| `FeatureAssessment` | Value classification of a feature |
| `DimensionScore` | A score with its coverage and deductions, or no score and the reason |

## Rules the schema enforces

A result that breaks one of these is rejected at validation.

1. A `verified` finding cites at least one piece of deterministic evidence. Model inference does not count.
2. A finding marked `runtime` cites evidence captured at runtime. Static inspection cannot claim observed traffic.
3. A hypothesis has confidence of at most 0.6.
4. A CVSS score comes with its vector.
5. A test is `passed`, `failed` or `partially_passed` only if it executed and has evidence. Other statuses need a reason.
6. Classifying a feature as redundant, unnecessary or harmful requires a rationale, and needs user confirmation whenever certainty is below 0.8.
7. Every evidence ID referenced exists in the same result.
8. A score without a value needs a reason, and a score with a value needs coverage above zero.
9. A finding that cites any `model_inference` evidence cannot be `verified` (M5).

## The Chief agent's contract (M6)

`ChiefResult` holds the findings it may refer to (with their standing before reconciliation), the evidence that exists, its reconciliations, the dimension scores, readiness and the summary sentences. It is rejected when:

- a reconciliation, deduction or summary sentence refers to an unknown finding or evidence;
- a contradiction cites neither evidence nor a related finding;
- a reconciliation ranks a finding above its previous standing (verified > hypothesis > disputed > refuted); the database enforces the same rule;
- a deduction rests on a finding that is not `verified`;
- a summary sentence cites no finding, or a withheld readiness has no reason.

See [ADR 0008](adr/0008-reconciliation-scoring-and-reports.md).

## Per-agent contract

| | Network | Security | Functional | Product |
|---|---|---|---|---|
| Question | How does it communicate? | How can it be abused? | Does it do what was intended? | Is it worth using? |
| Deterministic tools | Import and route extraction, manifest parsing, HAR capture (planned) | Today: own per-line rules and token shapes, lockfile parsing with OSV, passive HTTP/TLS/header/cookie/CORS probes ([ADR 0005](adr/0005-own-rules-osv-and-passive-live-checks.md)). Planned: external scanners and payload tests in a sandbox | Playwright, pytest and project test runners, HTTP client | axe-core, Playwright journeys, Lighthouse |
| Model's role | Name components, explain consequences | Triage, rule out false positives, write remediation | Derive test cases from stated requirements | Heuristic assessment, always labelled as such |
| Needs authorization | No (it does not contact the target) | Any request to the target: attestation and proof of control | Write actions: yes, on a test environment | No |
| Specific output | `components`, `component_edges` | Findings with a `subject` (file, package or URL); CVSS and reproduction steps are planned | `TestCaseResult` matrix | `FeatureAssessment` list |
| Must not | Present static inference as observed traffic | Use destructive payloads, or leave the recorded scope | Pass a feature because its button clicks | Recommend removal from its own lack of understanding |

Each agent has its own system prompt, tool allowlist and memory scoped to `audit_id`. Memory is discarded with the audit, so nothing crosses tenants.
