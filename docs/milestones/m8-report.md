# Milestone 8 report

Completed 2026-12-22, except fix pull requests (see "Not done").

**Acceptance.** "Each selected finding ends as resolved, not resolved or regressed, with evidence." Met, with one honest addition: a finding the re-audit did not really check ends as **not checked again**, because calling it resolved would be a guess.

The automated acceptance test (`tests/test_improvements.py::test_each_chosen_finding_ends_with_an_outcome_and_its_evidence`) uses an app the Builder made, with a stand-in language model.

- Version 1 has three planted problems: CORS that accepts any origin with credentials, `eval` of a query parameter, and a SQL query built from input.
- All three are chosen and a fix is approved. The re-audit of version 2 marks CORS and `eval` *resolved*. The SQL query only moved to another file, so it is *not resolved*, and the outcome links to the re-audit's finding and evidence.
- A second cycle fixes the query but brings the CORS problem back. The query is *resolved*, and the CORS finding is listed as having come back after an earlier cycle resolved it.

## Works

| Area | Behaviour |
|---|---|
| Choosing findings | From a completed audit, up to 25 per cycle. Findings that are only a model's opinion, or already ruled out, cannot be chosen. One open cycle per application, 20 in all |
| Fix by the Builder | For apps it made: a request drafted from the chosen findings (title, recommendation, file and line), edited and sent by a person. It becomes a new version under the Builder's existing file rules and budget |
| Fix by the owner | For any other app: change the code, replace the source, start the re-audit |
| Re-audit | The ordinary audit. A Builder app needs a version newer than the one the fix started from |
| Outcomes | Written when the re-audit completes, by fixed rules with no model involved ([ADR 0010](../adr/0010-improvement-loop.md)). Each shows the checks, the source hash, and any finding and evidence behind it |
| Other changes | New findings, only where the first audit would have found them; findings that came back after an earlier cycle resolved them |
| Audit comparison (M6) | Now also treats unreadable source as a coverage change instead of a fix |
| Access | Every route is scoped to the workspace; viewers can read, only roles with `edit` can act. Activity log entries for each step |
| Web | "Choose findings to fix" on a completed audit, the cycle page, and the list of cycles on the application page. The cycle page refreshes itself while the Builder or the re-audit runs |
| Capabilities | `loop` available (M8); `git.fix` still planned |

## How it was checked

- **275 API tests** on PostgreSQL 16, 20 of them new: 16 in `tests/test_improvements.py` and 4 access tests that cover every cycle route.
- **15 browser tests**, one of them new. It uploads an app, audits it, chooses the `eval` finding, replaces the source, re-audits, and sees *Resolved* with what that rests on. It includes the axe WCAG 2.2 AA scan and the 320 px and 768 px overflow checks.
- **The Builder path in a real browser**, with a temporary test and a stand-in model in the worker: describe, approve, audit version 1, choose the CORS finding, send the drafted fix, re-audit version 2, *Resolved*. No accessibility violations and no sideways scrolling at 320 px. No real language model has been used to write a fix.
- **31 protections removed one at a time** (below), and the 82 earlier ones rerun.

Checking found four problems, all fixed:

- **A false "resolved".** If the re-audit skipped a file as too large or not plain text, could not open a source, or stopped at the size limit, the checks still counted as made, so a finding in that file was called resolved. The Milestone 6 comparison had the same flaw. The audit now records which files it could not read, and both treat such an absence as unproven.
- **"New" findings that may be old.** The rule asked whether the re-audit repeated the first audit's checks. It has to ask the reverse: whether the first audit made the checks that found them.
- **A test that passed for the wrong reason.** Starting a re-audit twice was refused, but by the rule against two running audits. The test now requires the cycle's own reason.
- **A lost request.** Once a cycle was complete, its page no longer showed the fix request that had been sent. It does now.

## Mutation checks

| Milestone 8 protection | Result |
|---|---|
| Not resolved when: a check was skipped, the agent did not complete, the problem moved | Caught, all three |
| Not resolved when source was unreadable: too large, not plain text, size limit, unopened source | Caught, all five (the rule and each cause) |
| Files neither audit could read do not block an outcome | Caught |
| The comparison treats unreadable source as a coverage change, in either audit | Caught, both |
| Worse is regressed; outcomes carry evidence; counts in check names are ignored | Caught, all three |
| New findings only where the first audit made the checks and read the files; returned findings are listed | Caught, all three |
| Outcomes are written on completion, and never for a cancelled cycle | Caught, both |
| Opinions, ruled-out findings, another audit's findings and unfinished audits cannot be chosen | Caught, all four |
| Limits on findings and cycles | Caught, both |
| No re-audit before the fix exists, and no second one | Caught, both |
| Cycles and applications are scoped to the workspace; viewers cannot ask for a fix or cancel | Caught, all four |

The 82 earlier protections were rerun against this milestone's code. All are caught.

## Not done

- **Fix pull requests (G3, `git.fix`).** They need the GitHub App (G1), which is not built. Fixes to apps the Builder did not make are the owner's own work.
- **Proof that a fix works at runtime.** Builder apps are not run here (`builder.run`), so their outcomes rest on reading the source.
- **Code moved into folders the audit skips** (`node_modules`, `dist`, `build`) reads as gone, so a finding there would be called resolved.
- **Retrying outcomes.** If the worker stops between saving the audit and writing the outcomes, the cycle stays open. It can be cancelled and started again.
- **Deferring or dismissing a finding** with a recorded reason.
