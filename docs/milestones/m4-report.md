# Milestone 4 report

Completed 2026-12-21, except automatic feature discovery and API-level tests (see "Not done").

**Acceptance.** "A fixture with one deliberately broken flow reports exactly that flow as failed, with a trace." A local shop with four journeys (sign in, add to cart, check out, browse) and a checkout whose order API returns 500 is audited end to end. Exactly *Check out* fails, at line 3 (`expect text "Order confirmed"`), with a stored Playwright trace and screenshot. With the order API fixed, every journey passes and the Functional agent records no findings. Both runs are automated tests (`tests/test_functional.py`), and the broken run was also repeated by hand through the UI.

## Works

| Area | Behaviour |
|---|---|
| Journeys | Written on the application page in a small step language ([ADR 0006](../adr/0006-browser-journeys-behind-an-egress-proxy.md)): `go to`, `click`, `fill … with`, `select … in`, `check`, `press`, `expect text`, `expect no text`, `expect url contains`, `expect title contains`. Checked when saved; errors name the line. Each journey can be linked to a stated requirement. The server marks journeys that type, select, tick, press keys or click buttons as *types or submits* |
| Functional agent | Runs after the Security agent. For each authorized, verified host it checks that the submitted page loads, then runs the approved journeys in a headless browser, one fresh browser context per journey. A pass means every step ran and every expectation held. Results are validated against the agent contract; `passed` and `failed` results must cite evidence, and the database enforces this as well |
| Evidence | Every run stores a Playwright trace (DOM snapshots, screenshots, network) and a final screenshot with its evidence record. The audit page shows the screenshot and links the trace; downloads go through a tenant-scoped route that accepts only those two names |
| Requirements | Computed from results: passed only if every linked journey passed, failed if all failed, partly passed otherwise, not tested if no journey is linked or none ran, with the reason |
| Findings | `FUNC-JOURNEY-FAILED` (medium) and `FUNC-PAGE-UNAVAILABLE` (high) for failures, and `FUNC-SCRIPT-ERROR` (low) for uncaught JavaScript errors. All are *verified* and *observed at runtime* |
| Safety | The same two gates as live security checks, now decided once per audit for both agents (`audits/targets.py`). The browser can reach only the tested host, through an egress proxy that also refuses private addresses. The runner refuses `go to` another host. Journeys that may change data are skipped when the application is marked production. Requests the page made to other hosts are blocked and listed with the result |
| Pinned inputs | Requirements and approved journeys are copied into the audit when it starts, so later edits do not change what an audit tested |
| Model drafts | When a language model is configured, the agent asks it to draft journeys for requirements that have none. Drafts are saved as *Draft, not run* and run only after someone approves them. Invalid scripts and unknown requirement references are dropped. Without a model, the coverage list says how many requirements have no journey |
| Web | Journeys panel (write, edit, delete, approve drafts, step reference, production warning); audit page with the Functional agent, a requirements table, each journey's steps, failing line, screenshot and trace link, and a new "Journeys" progress stage; capability list, landing and dashboard text updated |

## How it was checked

- **207 API tests** on PostgreSQL 16, 19 of them new for this milestone. They cover the step language, the proxy (scope and private addresses), the runner's host check, the acceptance fixture broken and fixed, production skipping of writing journeys, no browser without authorization, proof or a valid token, model drafts that are saved but never run, and the journey API. The browser tests use real Chromium (installed Chrome locally).
- **13 browser tests**, one new: write a journey linked to a requirement, see the line error from the server on the field, save, delete, and run axe (WCAG 2.2 AA rules) on the page.
- **By hand through the UI**: a local copy of the broken shop attached as an authorized, verified host, two journeys written in the new panel, and two audits run. The screenshot shows the shop's "Something went wrong" state, and the trace downloads as a ZIP.
- **28 protections removed one at a time** (see below).

Testing found five defects, all fixed:

- The egress proxy connected only to the first address a name resolved to. On Windows `localhost` resolves to `::1` first, so a server listening on IPv4 looked unreachable. It now tries each address, all of which have been checked. This defect was found because it made one mutation check pass for the wrong reason.
- Chrome's own background requests (`www.gstatic.com`, `www.google.com`) were listed as if the tested site had made them. Blocked hosts now come only from requests the page made. A host blocked in two journeys is now listed for both; the proxy's log de-duplicated across the whole run.
- The progress message counted the page-load check as a journey.
- Network agent coverage text from Milestone 2 still said live probes would arrive in Milestone 3. They have been done by the Security agent since Milestone 3; the text now says so.
- Trace files could not be stored: the storage key format allows no dots, so they are stored as `trace` and `screenshot`.

## Mutation checks

| Milestone 4 protection | Result |
|---|---|
| Proxy forwards only to hosts in scope | Missed at first: the test used `localhost`, which was refused for an unrelated reason (the IPv6 defect above). Now caught by a test where only the scope can refuse |
| Proxy refuses private addresses | Caught |
| Runner refuses `go to` another host | Caught (the proxy would also block it; the test checks the runner's own reason) |
| Writing journeys skipped on production | Caught |
| Drafts not pinned into audits | Caught |
| Functional agent needs an authorization | Caught |
| Proof of control checked again at audit time | Caught |
| Requirement without a journey reported as not tested | Caught |

The 20 earlier protections were rerun and are all caught. The two Milestone 3 live-check protections moved into the shared gate, and their mutants now target it and are caught by the Security tests as well as the new Functional ones.

## Not done

- **Feature discovery.** Nothing crawls the site to find flows. Journeys come from people, or from model drafts that people approve.
- **API-level tests** (requests without a browser) are not built.
- **Test credentials** are written in journey scripts in plain text and are visible to the workspace. The UI says to use test data only. Encrypted test credentials wait for M9's secret storage.
- **Several hosts.** Every authorized, verified host gets a page-load check, but journeys run against the first one only.
- **Isolation.** The browser runs the tested site's JavaScript inside the worker process, contained by Chromium's sandbox and the egress proxy. A shared deployment should run it in its own container, which is planned with the sandbox runner.
- **Local runs** use an installed Google Chrome when Playwright's own Chromium is not downloaded. CI installs Playwright's Chromium.
