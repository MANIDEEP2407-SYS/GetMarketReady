# Milestone 6 report

Completed 2026-12-21, except pull request review (G2, see "Not done").

**Acceptance.** "Contradictions are resolved or shown as disputed; every report claim resolves to evidence." The automated test (`tests/test_chief.py`) audits source code whose CORS setup accepts any origin with credentials, against a live site that does not.

- The Network agent's static finding is first *confirmed* from the source. The Security agent's live check sees nothing.
- The Chief agent sends one follow-up: plain GET requests with an unrelated `Origin` to the home page and to endpoints from the map. It stores them as runtime evidence, still observes nothing, and marks the finding **disputed**, with a note on what was and was not seen. The finding stays in the report and no longer lowers the score.
- A stand-in language model writes three summary sentences: one cites a real finding, one cites an unknown finding, one cites nothing. Only the first survives, linked to the finding.
- `report.check` finds no unresolved reference in the report: every finding cites evidence in the report's index, every summary sentence cites findings, and every deduction rests on a confirmed finding.

The reverse case (the live site does reflect the origin) corroborates the static finding, links it to the live one, and caps readiness at 69 for a confirmed high security finding. A page that failed once in the Functional run and then loaded is shown as disputed, "may be intermittent". The run was repeated by hand through the UI.

## Works

| Area | Behaviour |
|---|---|
| Reconciliation | Static CORS findings vs. the live CORS check, and pages the Functional agent could not load vs. pages the Product agent measured. Each disagreement gets at most one follow-up through the existing consent gate, prober, scope check and rate limit. A finding can be *corroborated* (linked to the other finding or evidence) or *contradicted* (disputed, or left standing with a note). Its standing can be lowered, never raised: the contract and a database constraint both enforce it ([ADR 0008](../adr/0008-reconciliation-scoring-and-reports.md)) |
| Scores | Rules version `s1`. Each dimension starts at 100. Confirmed findings deduct 40, 20, 8 or 2 points by severity, and repeats of one rule count half each time. Each failed journey deducts its share of the journeys that ran. A dimension is not scored when its agent did not run, did not complete or performed under 40% of its checks; the reason is shown instead of a number. Readiness is the weighted mean of the scored dimensions (security 35, functional 30, product 20, network 15). It is *provisional* when a dimension is missing, and says which ones it covers |
| Gates | A confirmed critical finding caps readiness at 39, and a confirmed high security finding at 69. Every gate that applies is listed beside the number |
| Priority | Impact × likelihood × confidence ÷ effort, with each factor shown. Confirmed findings come first, confirmed criticals at the top. An unconfirmed finding never outranks a confirmed one |
| Summary | With a model configured, up to five sentences about findings under aliases. A sentence that cites no known finding is dropped. The summary is labelled as a model's opinion. Without a model there is none, and coverage says so |
| Report | `GET /audits/{id}/report` (JSON `vibe-audit-report/1`, `?download=true` for a file) and `GET /audits/{id}/report.pdf`. Both are built from stored results on request. The PDF is the HTML version, with every value escaped, printed by Chromium offline with JavaScript off and every request aborted. It answers 503 when no browser is available |
| Comparison | `GET /audits/{id}/compare/{other}` for two completed audits of one application. Findings are matched by fingerprint. For each agent, they count as *new* or *resolved* only if that agent ran the same checks in both audits. Otherwise they are listed as a coverage change, with the checks that ran only once. Score changes are shown only under the same rules version |
| Isolation | One failing agent no longer fails the audit. Its work is rolled back, its run is marked failed with a coverage line, and its dimension is not scored |
| Findings API | Each finding carries its reconciliation (relation, previous standing, note, evidence, related finding) |
| Web | Readiness panel on the audit page (score, Provisional and Capped badges, gates, per-dimension score or reason, coverage meter, deductions). Chief agent card. Disputed badge and reconciliation note on findings. New report page: readiness, summary with links to findings, prioritised findings with their factors and evidence, requirements, JSON and PDF downloads, and comparison with any other completed audit. New "Reconciling" and "Scoring" progress stages |

## How it was checked

- **230 API tests** on PostgreSQL 16, 16 of them new in `tests/test_chief.py`:
  - both reconciliation cases against live loopback sites, plus the intermittent page;
  - unit tests for repeats, journey shares, withheld scores, gates and ordering;
  - contract and database refusals of a raised standing;
  - the report checker finding each kind of broken reference;
  - printing that reaches nothing, escapes values and reports UTC times;
  - comparison of unchanged, fixed and differently-covered audits, and of two applications (refused);
  - a 409 for unfinished audits.

  The access tests cover the three new routes for every role and for outsiders.
- **13 browser tests.** The audit test now checks the readiness panel, opens the report, checks a finding's priority factors and downloads the PDF. It runs the axe WCAG 2.2 AA scan and the 320 px and 768 px overflow checks on both pages.
- **By hand through the UI** on the Milestone 4 check application, against the product fixture site served locally: two audits, the report page, a comparison between them, and the JSON and PDF downloads. The PDF's HTML was also rendered and inspected.
- **56 protections removed one at a time** (below).

Testing found four defects, all fixed:

- **Misleading readiness.** Two journeys out of two failed, the third requirement was untested, and readiness read 88. Failed journeys were scored as medium findings with repeats discounted. Each failed journey now deducts its share of the journeys that ran, so that audit scores 0, provisional, "covers Functional only".
- **Wrong time zone.** The report said an audit started at 19:46 UTC when it started at 14:16 UTC. The database returns times in the machine's offset (+05:30 here), and the offset was dropped instead of converted. All report and comparison times are now converted to UTC, and a test checks it.
- **Cold-start accessibility failure in the browser tests.** The development server streams `<title>` into the page, so on a cold first render axe saw a page without one. All axe scans now go through one helper that waits for the title first.
- **Weak ordering test.** The "confirmed first" ordering test passed even with the rule removed, because the confirmed finding also had the higher priority. The test now has an unconfirmed finding with a higher priority than a confirmed one.

## Mutation checks

| Milestone 6 protection | Result |
|---|---|
| An unsettled contradiction becomes disputed (CORS, page loads) | Caught, both |
| Disputed findings deduct nothing | Caught |
| Low coverage means no score | Caught |
| Critical and security-high caps | Caught, both |
| A confirmed finding always outranks an unconfirmed one | Missed at first (above), then caught |
| Failed journeys deduct their share, not a discounted repeat | Caught |
| Summary sentences citing unknown findings are dropped | Caught |
| Contract and database refuse a raised standing | Caught, both |
| Report index includes follow-up evidence | Caught |
| Report checker detects missing references | Caught |
| Comparison respects coverage; refuses other applications | Caught, both |
| PDF printing reaches no network; values are escaped | Caught, both |
| Report times are UTC | Caught |
| A failing agent does not fail the audit | Caught |

The 37 earlier protections were rerun against this milestone's code and are all caught. (The Milestone 5 report's total of 38 counted one of them twice.)

## Not done

- **Pull request review (G2).** It needs the GitHub App (G1), which is not built. Comparison works between any two completed audits of one application.
- **More kinds of reconciliation.** Only static vs. live CORS and failed vs. measured pages are reconciled. Other disagreements are shown side by side without a decision.
- **Planning, parallel agents and a second investigation round.** Agents still run one after another, and the Chief agent makes one follow-up per disagreement.
- **Report dashboard charts.** Scores are shown as numbers, meters and tables. There are no trend charts across audits yet.
- **Frozen reports.** Reports are built from stored results on request. A signed, stored copy for sharing outside the platform is left for later.
- **Scores for source-only or URL-only audits** are often withheld, because too few checks can run. That is intended (ADR 0008).
