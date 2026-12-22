# Milestone 5 report

Completed 2026-12-21, except journey effort measurement (see "Not done").

**Acceptance.** "Measured results and heuristics are visibly distinct; low-certainty removals ask the user." The automated test (`tests/test_product.py`) audits a local site with one poor page and one clean page. The poor page has an image without alt text, an unlabelled field, a box wider than a phone, no viewport tag and a late banner image. A stand-in language model returns a heuristic issue at 0.95 confidence and three feature judgements: one essential, one "unnecessary" at 0.95, and one "harmful" for a feature it says it did not understand.

- The measured problems are *confirmed* findings marked **Measured**.
- The heuristic issue is *unconfirmed*, capped at 60% and marked **Model opinion**. It cites the page measurement and the model's own evidence.
- The "unnecessary" judgement is stored at 60% certainty and asks "Should it stay?". The misunderstood feature becomes *optional* with "What is this feature for, and who uses it?", and no removal suggestion.
- A decision is recorded and logged without changing anything.

The run was repeated by hand through the UI.

## Works

| Area | Behaviour |
|---|---|
| Page measurement | In the journey runner's browser and egress proxy, behind the same two consent gates. Each page is loaded at 1280 px and at 375 px (phone, touch). It records time to first byte, DOM ready, load, Largest Contentful Paint, cumulative layout shift, requests and bytes, sideways overflow and the viewport tag, plus desktop and phone screenshots. axe-core 4.14.1 runs with the WCAG 2.0/2.1/2.2 A and AA tags ([ADR 0007](../adr/0007-measured-results-and-model-opinions.md)). Measured pages are the submitted page and the pages approved journeys open, at most eight per audit. Read-only, so it also runs on production |
| Error pages | A page that answers 4xx or 5xx is listed as *not measured* with its status, so a server's default 404 page does not produce accessibility findings |
| Measured findings | `PROD-A11Y` (one per axe rule, severity from axe impact: critical high, serious medium, moderate low, minor informational), `PROD-MOBILE-OVERFLOW` (medium), `PROD-NO-VIEWPORT` (low), `PROD-SLOW-LCP` and `PROD-LAYOUT-SHIFT` (low, Core Web Vitals "poor" thresholds, configurable). All are *confirmed* and *observed at runtime* |
| Heuristic review | With a model configured, page outlines (title, headings, buttons and links, field labels; aliases, no addresses) go to the model with the stated purpose and audience. Issues name one of Nielsen's ten heuristics. Each becomes an *unconfirmed* `PROD-HEURISTIC` finding: at most 60% confidence and medium severity. Issues on unknown pages are dropped |
| Contract | New rule: a finding that cites any `model_inference` evidence cannot be confirmed. Feature assessments must cite evidence that exists. Findings now carry a `basis` (measured, read from source, model opinion) derived from their evidence |
| Feature Value Analysis | With a model configured, each stated feature (with its test result) is classified essential, valuable, optional, redundant, unnecessary or harmful. Certainty is capped at 60%, so every negative judgement asks the user; the database enforces this too. A feature the model did not understand is never suggested for removal: the user is asked what it is for. Keep, Remove and Not sure decisions are stored with who and when, and logged |
| Without a model | Heuristic review and Feature Value Analysis are listed in coverage as not performed, with the reason |
| API | `GET /audits/{id}/pages`, `GET /audits/{id}/features`, `POST /audits/{id}/features/{fid}/decision` (editors and owners), and a `mobile` screenshot in evidence files. Audits now pin the application's name, description, purpose and audience |
| Web | Product agent card. Page measurements panel: timing tables for both viewports, accessibility rules with the first element, screenshots. "Feature value" panel with Keep, Remove and Not sure buttons. Measured, Read from source and dashed Model opinion badges on every finding. New "Pages" progress stage; landing, dashboard, application and capability text updated |

## How it was checked

- **214 API tests** on PostgreSQL 16, 7 of them new: two contract tests; and Product tests for the acceptance run, the no-model run, no browser without consent, the host check and the database constraint.
- **13 browser tests**, updated for the fourth agent and the empty page-measurement panel, including the axe WCAG 2.2 AA scan of the audit page.
- **By hand through the UI.** The fixture site was served at the host already attached to the M4 manual-check application, and audits were run. A feature assessment row was added by script, because no model is configured locally, and decided with Keep.
- **38 protections removed one at a time** (below).

Testing found four defects, all fixed:

- Pages opened by journeys that answered 404 were measured, so the server's default error page produced *Documents must have a title* and *lang* findings against the product. Error pages are now reported, not measured.
- Coverage said "Journey effort … Checked" although nothing computed or showed it. The line was removed, and the feature is listed under "Not done".
- On a cold first browser context, the first paint came after the load event, so Largest Contentful Paint read as empty. The measurement now waits up to 3 s for the first paint entry.
- "1 elements on 1 pages": counts are now pluralised.

## Mutation checks

| Milestone 5 protection | Result |
|---|---|
| Model opinion confidence capped at 60% | Caught (by the contract, which fails the audit) |
| Unclear purpose never becomes a removal | Caught |
| Contract refuses a confirmed finding citing a model's opinion | Caught |
| Error pages not measured | Caught |
| Measurement refuses other hosts | Caught |
| Product agent needs authorization | Missed at first: the test's browser raised an error, and the agent reports a failing browser as a coverage gap, which hid the attempt. The test now records attempts, as the Functional test does, and catches it |
| Only editors decide on features | Caught |
| Database refuses an uncertain negative that does not ask | Caught |
| Heuristic issues about unknown pages dropped | Caught |

The 28 earlier protections were rerun against this milestone's code and are all caught. The requirement-result mutant moved with the code to `audits/results.py`.

## Not done

- **Journey effort measurement** (steps, interactions and time per task, compared across journeys). Journey durations are shown with each run, but no effort score or comparison exists.
- **Keyboard and screen reader checks.** Automated rules cannot judge these, and coverage says so on every audit.
- **Real-user performance.** Timings are one load from the audit worker.
- **Visual review.** The heuristic review sees a text outline, not screenshots, so it cannot judge colour, spacing or layout.
- **Applying decisions.** Keep or Remove is recorded only. Changing the application is for the AI Application Builder (M7) and needs approval there.
- **Several hosts.** The first authorized, verified host gets the journey pages; other hosts get their submitted page only.
