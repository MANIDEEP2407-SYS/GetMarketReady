# ADR 0006: Functional tests are written journeys, run in a browser behind an egress proxy

**Status:** accepted, 2026-12-21.

**Context.** Milestone 4 asks for feature discovery, requirement-to-test generation, Playwright and API execution, and a Functional agent whose failures come with a trace. The brief adds hard limits: a feature must not pass because its button is clickable, tests use test accounts and non-destructive checks, the platform must not become a way to reach other hosts, and a language model must not fabricate test results.

**Decision.**

1. **Journeys are short scripts in a fixed language** (`analysis/journeys.py`), not generated code: `go to`, `click`, `fill … with`, `select … in`, `check`, `press`, and four kinds of `expect`. A script is parsed and validated when it is saved, so errors name the line. The parsed steps run through a fixed interpreter, never through `eval`. Each step has one meaning, so a pass means every written expectation held, not that the page responded.
2. **Only approved journeys run.** A journey written by a person is approved when it is saved. A language model may draft journeys for requirements that have none, but drafts are saved with status `draft` and are never pinned into an audit until someone approves them. Drafts that fail to parse are dropped. The model sees requirement text and submitted page addresses only, never earlier results.
3. **Journeys that may change data do not run against production.** A journey "writes" if it fills, selects, checks, presses a key, or clicks anything other than a link. When the application is marked production, such journeys are reported as not tested, with the reason.
4. **The browser can only reach the tested host.** Playwright launches Chromium with a proxy (`net/egress_proxy.py`) that accepts `CONNECT` and plain HTTP, forwards only to hosts in scope, resolves names itself, and refuses the host if any address is private (loopback only in tests). The browser's implicit loopback bypass is removed (`<-loopback>`), service workers are blocked, downloads are refused, and Chrome's own background services are switched off. The runner also refuses a `go to` to any other host before the request is made.
5. **The same two gates as live security checks.** A host gets a browser only when testing it is authorized and its proof-of-control token is served at audit time. Both agents use one decision per audit (`audits/targets.py`), so they cannot disagree.
6. **Every run keeps its evidence.** A run stores a Playwright trace (DOM snapshots, screenshots, network) and a final screenshot through the object store, linked from evidence of method `test_execution`. Results use the contract's test statuses; `passed`, `failed` and `partially_passed` need evidence, which the database also enforces.
7. **Requirements are only as tested as their journeys.** The requirement table is computed from results: passed only if every linked journey passed; not tested if no journey is linked or none ran.

**Not built in this milestone.** Automatic feature discovery (crawling the site to find flows), API-level tests without a browser, and storage of test-account secrets. Journey scripts hold their test data in plain text, so the UI tells people to use test data only.

**Consequences.**

- Results are reproducible: the same script, host and pinned inputs give the same steps, and the trace shows exactly what happened.
- People must write journeys. Without them, the Functional agent only checks that submitted pages load, and every requirement is reported as not tested.
- The browser runs submitted sites' JavaScript inside the worker process. Chromium's sandbox and the egress proxy contain it, but a shared deployment should run the browser in its own container (planned with the sandbox runner).
- Python Playwright needs a browser binary: CI installs Chromium; local development falls back to installed Chrome.
