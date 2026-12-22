# ADR 0008: The Chief agent reconciles with evidence, scores with published rules, and reports only what resolves

Status: accepted (Milestone 6)

## Context

Four agents now look at one application from different sides, so they sometimes disagree. The Network agent may read in the source that CORS accepts any origin with credentials, while the Security agent's live check sees nothing of the kind. The Functional agent may fail to open a page that the Product agent then measures without trouble.

The brief asks the Chief Intelligence Agent to resolve these contradictions or show them as disputed, to score each dimension and an overall readiness, to prioritise fixes, and to produce a report in which every claim resolves to evidence. It adds three rules: an excellent UX score must never hide a critical security vulnerability, the AI must not fabricate scores or results, and unverified AI hypotheses must not block anything.

## Decision

1. **Reconciliation compares findings, never opinions.** The Chief agent works only on stored findings and evidence. For each known pairing it decides with deterministic evidence:
   - *Static CORS finding vs. the live check.* If the live check found the same problem, the static finding is **corroborated** and linked to it. If the live check ran and found nothing, the Chief sends **one follow-up**: plain GET requests with an unrelated `Origin` to the home page and up to three endpoints from the map, through the same consent gate, scope check and rate limit as the Security agent. If the response reflects the origin, the finding is corroborated. Otherwise it is **contradicted and becomes `disputed`**, with a note saying what was and was not observed.
   - *Page that would not load vs. page that was measured.* One follow-up GET. If the page loads, the finding becomes `disputed` ("may be intermittent"). If it fails again, the finding stands, with the contradiction recorded.
   - Every follow-up is stored as `runtime_observation` evidence from `vibe-audit/chief` and listed in coverage. A follow-up that could not be sent says why.
2. **Reconciliation can lower a finding's standing, never raise it.** The order is verified > hypothesis > disputed > refuted. The `ChiefResult` contract and a database check constraint (`finding_reconciliations.never_raises`) both enforce it, so nothing the Chief does can turn a guess into a confirmed result. A contradiction must cite the evidence or the finding that contradicts. Disputed findings stay in the report with their notes; they are not deleted.
3. **Scores follow versioned rules (`s1`), and only confirmed findings lower them.**
   - Each dimension starts at 100. Each confirmed finding deducts by severity: critical 40, high 20, medium 8, low 2. Repeats of one rule count half as much each time, so one misconfiguration found on ten routes does not drown out everything else. Hypotheses and disputed findings deduct nothing.
   - **A failed journey is a broken feature, not a repeat.** Each one deducts its share of the journeys that ran (one of four failed: −25), so a Functional dimension where every journey failed scores 0. A first draft scored failed journeys as medium findings with repeats discounted: two failed journeys out of two scored 88. That is the kind of misleading number this ADR exists to prevent.
   - **A dimension is not scored** if its agent did not run, did not complete, or performed less than 40% of its checks. The reason is shown in place of a number, so "not checked" never reads as "clean".
   - **Readiness** is the weighted mean of the scored dimensions (security 35, functional 30, product 20, network 15). It is marked *provisional* when any dimension is missing, and absent when none is scored.
   - **Gates.** A confirmed critical finding caps readiness at 39, and a confirmed high security finding caps it at 69. Every gate that applies is listed beside the number, so a perfect UX score cannot hide a serious security problem.
4. **Priority shows its factors:** impact (from severity) × likelihood (1 confirmed, 0.5 hypothesis, 0.25 disputed) × confidence ÷ effort (small, medium or large, a property of each rule's fix). Confirmed findings always come first, confirmed criticals at the top. An unconfirmed finding never outranks a confirmed one.
5. **The summary is written by a language model, and each sentence must cite findings.** The model sees findings under aliases (`F1`…), never addresses or ids. A sentence that cites no known finding is dropped. Without a model there is no summary, and coverage says so. The summary is labelled as a model's opinion.
6. **The report is built from the database on request, then checked.** `report.build` produces one JSON document (`vibe-audit-report/1`): audit metadata, rules version, readiness and dimensions with their deductions, the summary, prioritised findings with reconciliation notes, an evidence index containing every cited record, requirements and coverage. `report.check` lists every reference that does not resolve: a finding without evidence, missing evidence, a claim about an unknown finding, or a deduction resting on an unconfirmed finding. The PDF is the same document rendered as HTML (every value escaped) and printed by Chromium **offline, with JavaScript off and every request aborted**.
7. **Comparing two audits separates changes in the application from changes in coverage.** Findings are matched by fingerprint. For each agent, appeared and disappeared findings count as *new* or *resolved* only when that agent completed and performed the same checks in both audits. Otherwise they are listed as a *coverage change*, with the checks that ran only once. Scores are compared only under the same rules version. Both audits must belong to the same application, so to the same workspace.
8. **One failing agent no longer fails the audit.** Each agent runs isolated. An unexpected error rolls back that agent's work, marks its run failed with a coverage line, and the audit continues. Its dimension is then not scored.

## Consequences

- A disputed finding costs nothing in the score but stays visible, so a static guess cannot block anything, and a real problem the live check missed is not silently dropped.
- Scores can be withheld often, especially for source-only audits. That is intended: no number is better than a misleading one.
- Rules version `s1` is stored with every score. Changing a weight or threshold needs a new version, and audits under different versions are not compared.
- Only two kinds of contradiction are reconciled so far. Others between agents are shown side by side without a decision.
- The PDF needs a browser. Without one the endpoint answers 503, and the JSON report is still available.

## Not decided here

- **Pull request review (G2)** needs the GitHub App (G1), which is not built. Version comparison works between any two completed audits of one application.
- **Stored reports.** Reports are built on request from stored results. Freezing a signed copy is left for when reports are shared outside the platform.
