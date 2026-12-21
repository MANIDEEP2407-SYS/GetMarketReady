# Orchestration workflow

The Chief Intelligence Agent is a deterministic state machine that calls a model at specific decision points. It is not a free-running model loop. This makes runs resumable, testable and bounded. Built in M2 (single agent) and completed in M6.

**What runs today (M6).** `audits/pipeline.py` runs the agents one after the other: *queued → profiling (read sources, profile the stack) → investigating (static network map) → interpreting (optional model summary of the map; the Network run ends here) → security (static rules and dependency advisories) → testing (passive checks of authorized, verified hosts) → functional (approved journeys) → product (page measurement, optional model review) → reconciling (the Chief agent compares findings and sends follow-ups) → scoring → reporting → complete*. Each agent runs isolated: an unexpected error rolls back that agent's work and marks its run failed, and the audit goes on without it. Each result is validated against its contract before anything is saved, and each agent has its own `agent_runs` row and coverage. Cancellation and the time limit are checked between stages. A failure stores a fixed message, never internal details. A retried attempt deletes the previous attempt's results first. The Chief agent reconciles two kinds of contradiction (static vs. live CORS, a page that would not load vs. one that was measured) with one follow-up each, then scores under rules version `s1` ([ADR 0008](adr/0008-reconciliation-scoring-and-reports.md)). Planning, parallel agents, the sharing of facts between agents and a second round of investigation are not built.

**Builder steps (M7).** The same queue runs `builder.step` jobs. Each is one model call (plan, write from the approved plan, or change) started by a person's action, never by another step, so the builder has no autonomous loop. A step that fails leaves the project where it was, with the reason; a step whose job failed for good is returned to rest by `runner.fail_orphaned` in the worker loop ([ADR 0009](adr/0009-application-builder.md)).

**Improvement cycles (M8).** A person chooses findings of a completed audit, approves a fix request (or changes the code themselves) and starts the re-audit, which is an ordinary audit. When it completes, the pipeline calls `outcomes.settle`, which compares the two audits' findings and coverage and writes each chosen finding's outcome. No model takes part and nothing starts a further cycle ([ADR 0010](adr/0010-improvement-loop.md)).

```mermaid
stateDiagram-v2
  [*] --> Queued
  Queued --> Profiling: worker claims audit
  Profiling --> Planning: stack, routes, features inventoried
  Planning --> Investigating: plan and budget fixed
  Investigating --> Reconciling: all runs finished, failed or timed out
  Reconciling --> Investigating: follow-up needed and budget remains
  Reconciling --> Scoring
  Scoring --> Reporting
  Reporting --> Complete
  Investigating --> Cancelled: user cancels
  Profiling --> Failed
  Planning --> Failed
```

## Stages

1. **Profile.** Deterministic inventory of the immutable source snapshot (commit SHA or archive hash).
2. **Plan.** Choose tasks per agent from available inputs. No source means no SAST, which is recorded as *not covered* rather than *clean*.
3. **Investigate.** Agents run in parallel with separate budgets. One failing agent does not fail the audit; its dimension is reported as incomplete.
4. **Share.** Agents publish typed facts (for example, "endpoint `/api/orders` found"). The orchestrator routes relevant ones to others as new tasks.
5. **Reconcile.** Merge by fingerprint. For contradictions, runtime evidence outranks static, and static outranks inference. Unsettled conflicts trigger one targeted follow-up, then remain visible as *disputed*.
6. **Score and prioritise.**
7. **Report.** Every statement links to finding and evidence IDs.

## Limits

| Limit | Default |
|---|---|
| Wall clock per audit | 45 min (`VIBE_AUDIT_MAX_SECONDS`) |
| Follow-up rounds | 2 (M6) |
| Job attempts | 3, retrying only errors marked retryable, with backoff of 30 s, 60 s |
| Model spend per audit | `VIBE_AUDIT_MODEL_BUDGET_USD`, default $0.50, checked before each call; zero when no model is configured |
| Source read per audit | 1 MB per file, 200 MB in all; credential files are never read |
| Improvement cycles (M8) | 20 per application, one open at a time, up to 25 findings each; every step is started by a person |

## Scoring (M6)

Rules are versioned configuration, and each score stores the version it used.

- A dimension starts at 100. Each verified finding deducts by severity: critical 40, high 20, medium 8, low 2, with diminishing returns for repeats of the same rule.
- Hypotheses deduct nothing. They are listed as unverified.
- Below 40% coverage, a dimension has no score.
- Overall readiness is a weighted mean (security 35, functional 30, network 15, product 20) and then gated:
  - any verified critical caps it at 39;
  - any verified high security finding caps it at 69;
  - any missing dimension makes it *provisional*.

So a strong UX score cannot hide a critical vulnerability.

**Priority** = Impact (1-5) x Likelihood (0-1) x Confidence (0-1) / effort factor (small 1, medium 1.5, large 2.5). The report shows each factor. Verified criticals always sort first.

**Version comparison (Module 10E).** Two audits are compared on the intersection of their coverage and under one rules version. Differences outside that intersection, including those that a file one audit could not read might explain, are shown separately as coverage changes, not code changes.
