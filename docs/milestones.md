# Milestone plan

A milestone is finished when its acceptance checks pass against real behaviour, its tests pass, and it is committed.

| # | Delivers | Accepted when |
|---|---|---|
| **1** (done) | Accounts, workspaces and roles, applications with requirements, URL/GitHub/ZIP/document submission, testing authorization, dashboard, activity log | A new user can register, submit an application, authorize testing and see it all recorded; another tenant cannot see any of it |
| **2** (done, except G1) | Worker and queue, evidence store, LLM gateway, source profiler, GitHub App (G1), Network agent with architecture map, live progress | A repository with known APIs yields a map in which every node and edge links to file evidence |
| **3** | Sandbox runner, SAST/SCA/secret scanning, host proof of control, scoped DAST, Security agent | Planted vulnerabilities in a fixture app are found; a clean fixture has no verified highs; out-of-scope hosts are refused |
| **4** | Feature discovery, requirement-to-test generation, Playwright and API execution, Functional agent | A fixture with one deliberately broken flow reports exactly that flow as failed, with a trace |
| **5** | Accessibility and journey measurement, heuristic review, Feature Value Analysis, Product agent | Measured results and heuristics are visibly distinct; low-certainty removals ask the user |
| **6** | Complete Chief agent, scoring, prioritisation, report dashboard, PDF and JSON, PR review and version comparison (G2) | Contradictions are resolved or shown as disputed; every report claim resolves to evidence |
| **7** | Application Builder in isolated workspaces with checkpoints | A prompt yields a running, tested app that goes through the same audit |
| **8** | Approved fixes, re-audit, before/after, fix pull requests (G3) | Each selected finding ends as resolved, not resolved or regressed, with evidence |
| **9** | Email verification, MFA, invitations, S3, encryption, quotas, CI action and blocking rules (G4), deployment | Load, restore and external security review completed |

## Risks to settle early

| Risk | Milestone | Approach |
|---|---|---|
| Running untrusted code on shared hosts | 3 | Plain Docker is not a sufficient boundary for multi-tenant use. Budget for gVisor or microVMs before public launch |
| Scanner rule licensing | 3 | Semgrep's engine and its maintained rule packs carry different licences, and the packs restrict use in competing services. Review before choosing; Opengrep and self-written rules are the fallback |
| Scanner supply chain | 3 | Pin tools by digest, mirror them, run without network where possible |
| Model cost per audit | 2 | Budget enforcement ships with the first agent, not later |
| Prompt injection from submitted code | 2 | Fixed tool allowlists per task, untrusted-data wrapping, fixtures containing injections in the test suite |
| Being used to attack third parties | 3 | Proof of control, scope enforced at the network layer as well as in prompts |
