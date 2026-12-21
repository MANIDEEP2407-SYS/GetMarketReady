# Milestone 2 report

Completed 2026-12-21, except the GitHub App (G1).

## Works

| Area | Behaviour |
|---|---|
| Worker and queue | Jobs in PostgreSQL, claimed with `SKIP LOCKED`, renewable leases, retries only for retryable errors with backoff, dead jobs fail their audit ([ADR 0004](../adr/0004-postgres-job-queue.md)). The dev runner keeps a worker running and restarts it on code changes |
| Audits | Start (one at a time per application), list, cancel, follow live; a 45-minute limit; a source snapshot pinned per audit; failures show a fixed message, never internals |
| Source reading | ZIP uploads and public GitHub repositories, downloaded at the pinned commit from `codeload.github.com` only, size-capped while streaming. Read in memory with per-file and total limits; dependency folders, binaries and credential files are skipped and counted |
| Stack profile | Services from `package.json`, `pyproject.toml` and `requirements*.txt`, their frameworks, and the Prisma database provider |
| Network agent | A static map of pages, services, endpoints, datastores and third parties, built by pattern matching: Express-style routers (including paths on the line after the call), Next.js app and pages routes, FastAPI, Flask and Django routes, known datastore and SDK imports, `fetch`/`axios`/`requests`/`httpx` calls with literal URLs, CORS settings. Test code is left out and counted |
| Evidence | Every component and connection has evidence: file, line and a redacted excerpt. The database makes evidence mandatory and keeps it within one audit |
| Findings | Four rules: CORS reflecting any origin with credentials (high), CORS wildcard (low), outbound plain HTTP (medium), client call with no matching route (low, hypothesis). Each states that it was found in code, not observed |
| Contract enforcement | The agent's result is validated against `AgentResult` before anything is saved; a result that breaks the evidence rules saves nothing |
| LLM gateway | Off by default. With `VIBE_MODEL_PROVIDER=anthropic`, it writes a summary of the map and short component descriptions, labelled as model inference. Budget checked before every call; untrusted-data wrapping; secret redaction; structured output; refusals and invalid output recorded |
| Web | Audits on the application page and dashboard; an audit page with live progress, the agents that did and did not run, the map (React Flow) with an evidence panel, the same data as accessible tables, findings with evidence, and coverage |

## How it was checked

- **162 API tests** on PostgreSQL 16, including an acceptance test that audits a fixture shop (Next.js, Express and FastAPI services) and checks the exact map: 15 components, 8 connections and 4 findings, each excerpt identical to the redacted fixture line. The fixture includes a prompt injection, a fake token and a `.env` file.
- Every audit route is tested for outsiders and each role, and a test fails if a new audit route is not added to that list.
- **Seven protections were removed one at a time** in a copy of the code to confirm that a test fails without each: the audit tenant filter, the recent-audits tenant filter, contract validation, the budget check before calling, redaction of model input, redaction of evidence excerpts, and the credential-file skip list.
  - *Correction (Milestone 3):* the copy lacked the database migrations, so database tests failed for that reason and one result was wrong. Removing contract validation was in fact **not** caught: the test broke a rule that each finding already checks on its own. A test that breaks a whole-result rule now covers it. The other protections were rerun and are caught by assertions about them. See the [Milestone 3 report](m3-report.md#mutation-checks).
- **12 browser tests.** The new one uploads a ZIP, runs an audit through the real worker, selects a map node, opens a finding's evidence, and runs axe (WCAG 2.2 AA rules) and sideways-scroll checks at 320 and 768 px on the audit page.
- Production build, type check and lint of the web app.
- **Two real public repositories**, downloaded from GitHub:
  - `pallets/click`, a CLI library: 157 of 179 files read and nothing mapped, which is correct for code with no network surface.
  - `gothinkster/node-express-realworld-example-app`, an Express API. The first run found 8 of its 20 routes and an edge taken from a test file. Both defects are fixed and covered by tests; a rerun of the extractor on the same commit finds all 20 routes, checked by hand against the source.

- **Speed and three more repositories** (after the first push): timing each step showed the download takes 96% of an audit of `excalidraw/excalidraw` (33 s of 34 s; reading and mapping 12.6 MB of code took 1.3 s). Repository copies are now kept by commit, so a second audit of the same commit took 2.1 s instead of 35.9 s through the running app. The same testing found that `fastapi/full-stack-fastapi-template` was refused for containing symbolic links, and that a renamed repository (`calcom/cal.com`, now `calcom/cal.diy`) could be neither added nor downloaded. Both are fixed: the template now maps 18 endpoints with 4 links skipped, and the old name is pinned under the new one. Three more protections were removed one at a time to confirm a test catches each: the redirect host check, the symbolic-link skip, and the commit in the copy's key.

Browser and real-repository testing found four defects, all fixed: the worker was stopped by the API reloader on Windows, the map grid overflowed small screens, a link was distinguished by colour alone, and the two extractor gaps above.

## Not done

- **GitHub App (G1).** It needs registering an app under your GitHub account, which I cannot do. Private repositories, history and the feature-to-file map wait for it.
- **The language model has never been called for real.** The gateway and the Anthropic provider are tested against a fake provider only. The first real run needs `ant auth login` (or `ANTHROPIC_API_KEY`) and `VIBE_MODEL_PROVIDER=anthropic`.
- **Nothing runtime.** Traffic capture, and TLS, header and CORS probes of live sites, need the sandbox and egress controls from Milestone 3. Submitted URLs are still not fetched. Every map edge is marked *static*.
- **Pattern matching, not parsing.** Router mount prefixes are not resolved (paths are shown as declared), URLs built at runtime are missed, and frameworks outside the list above are not recognised. The coverage list says so on every audit.
- **Polling instead of WebSockets** for live progress, every 1.5 s.
- **Redis and Celery are not used** ([ADR 0004](../adr/0004-postgres-job-queue.md)).
- **No sandbox.** The worker reads submitted code as text in its own process and never runs it.
- Secret redaction is pattern-based and will miss unusual formats.
- **Very large monorepos** (for example `twentyhq/twenty`) are refused: the archive's file list is larger than the 8 MB limit on its central directory.
