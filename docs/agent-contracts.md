# Agent contracts

The contracts are code: [`apps/api/src/vibe_audit/contracts`](../apps/api/src/vibe_audit/contracts). They are validated Pydantic models with tests. The Network agent (M2) builds an `AgentResult` from what it found and saves nothing if validation fails; a test checks this. The other models wait for the agents that will use them.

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

## Per-agent contract

| | Network | Security | Functional | Product |
|---|---|---|---|---|
| Question | How does it communicate? | How can it be abused? | Does it do what was intended? | Is it worth using? |
| Deterministic tools | Import and route extraction, manifest parsing, HAR capture, CORS and TLS probes | Semgrep-compatible SAST, Trivy, Gitleaks, dependency audit, ZAP | Playwright, pytest and project test runners, HTTP client | axe-core, Playwright journeys, Lighthouse |
| Model's role | Name components, explain consequences | Triage, rule out false positives, write remediation | Derive test cases from stated requirements | Heuristic assessment, always labelled as such |
| Needs authorization | Passive probes: no | Active checks: attestation and proof of control | Write actions: yes, on a test environment | No |
| Specific output | `components`, `component_edges` | CVSS, reproduction steps | `TestCaseResult` matrix | `FeatureAssessment` list |
| Must not | Present static inference as observed traffic | Use destructive payloads, or leave the recorded scope | Pass a feature because its button clicks | Recommend removal from its own lack of understanding |

Each agent has its own system prompt, tool allowlist and memory scoped to `audit_id`. Memory is discarded with the audit, so nothing crosses tenants.
