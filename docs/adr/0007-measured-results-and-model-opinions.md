# ADR 0007: Product results are either measured or a model's opinion, never both

Status: accepted (Milestone 5)

## Context

The Product agent answers softer questions than the other agents: is the product usable, accessible, fast enough, and is each feature worth keeping? Some answers can be measured in a browser (an image without alt text, a page wider than a phone, a slow Largest Contentful Paint). Others are judgements that only a person or, at best, a language model can offer (does the page follow Nielsen's heuristics? is a gift-wrapping feature needed?).

The brief asks for both and sets two rules: measured results and heuristics must be visibly distinct, and a feature must never be recommended for removal just because the AI does not understand its purpose. A low-certainty removal must ask the user.

## Decision

1. **Measurement** runs in the same Playwright runner and egress proxy as journeys (ADR 0006). The same two consent gates apply. Each page is loaded once at 1280 px and once at 375 px (a phone, with touch). The agent records navigation timing, Largest Contentful Paint, layout shift, request count and bytes, horizontal overflow and the viewport tag. It then runs **axe-core 4.14.1** with the WCAG 2.0, 2.1 and 2.2 A and AA tags. axe-core is vendored in the API package (MPL-2.0, licence kept beside it; its hash matches the published SRI value) and injected into the page with `page.evaluate`. Pages that answer with an error status are reported, not measured: a server's default 404 page says nothing about the product. Loading pages is read-only, so measurement also runs on production.
2. **Measured findings are `verified` and observed at runtime.** Rules: `PROD-A11Y` (one finding per axe rule, severity from axe's impact), `PROD-MOBILE-OVERFLOW`, `PROD-NO-VIEWPORT`, `PROD-SLOW-LCP` and `PROD-LAYOUT-SHIFT`. The last two use the Core Web Vitals "poor" thresholds, and their text says they describe one load from the audit worker, not real users.
3. **Heuristic review** sends a language model an outline of each measured page (title, headings, buttons and links, field labels) under aliases `p1`, `p2`. It also sends the application's stated purpose and audience, never addresses or ids. Each issue becomes a `PROD-HEURISTIC` finding that is always a **hypothesis**, capped at 0.6 confidence and at medium severity. It cites the page measurement *and* a `model_inference` evidence record, and issues naming unknown pages are dropped.
4. **The contract enforces the split.** A finding that cites any `model_inference` evidence cannot be `verified`, even next to a real measurement (`AgentResult._grounded`). The API derives each finding's `basis` from its evidence: `measured`, `read_from_source` or `model_opinion`. The UI shows it as a badge, and a dashed "Model opinion" badge marks every model output.
5. **Feature Value Analysis** sends the stated features (aliases `f1`…), their test results and the application's purpose. The model returns a classification, a rationale, a certainty and whether it understood the feature's purpose.
   - Certainty is capped at 0.6, below the contract's 0.8 threshold, so **every negative classification needs the user's confirmation**. The database enforces the same rule with a check constraint.
   - If the model did not understand the purpose, a negative classification becomes `optional`. The rationale then says no recommendation is made, and the user is asked "What is this feature for, and who uses it?"
   - People record Keep, Remove or Not sure. The decision is logged, and **nothing in the application changes**.
6. Without a language model, the heuristic review and Feature Value Analysis are listed in coverage as not performed. Nothing is guessed in their place.

## Consequences

- An excellent heuristic opinion can never raise a result above what was measured. A model's view can never become a confirmed finding.
- Automated accessibility rules cover part of WCAG only. Coverage always lists keyboard and screen reader use as not checked.
- Timing comes from one load on the audit worker. It is useful for spotting a slow page, not for describing what users experience.
- axe-core must be updated by hand: replace the vendored file and update `AXE_VERSION`.
