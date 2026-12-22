# Milestone 7 report

Completed 2026-12-21, except running and testing the generated app (see "Not done").

**Acceptance.** "A prompt yields a running, tested app that goes through the same audit." Half of this is met. A prompt yields a plan and, once a person approves it, stored and versioned code that goes through the **same audit**, unchanged, as any submitted archive. It does **not** yield a *running, tested* app: running model-written code safely needs the sandbox runner, which needs a container runtime this installation does not have. The Roadmap lists that part as `builder.run`, planned. Nothing in the API or the UI says a generated app runs or works.

The automated acceptance test (`tests/test_builder.py::test_a_version_goes_through_the_same_audit`) uses a stand-in language model that "writes" a small Express notes board.

- Auditing version 1 creates an application from the project. The plan's two features become its requirements, and its environment is `local`.
- The standard audit pipeline maps `GET /api/notes` and `POST /api/notes` and flags the generated `cors({ origin: true, credentials: true })` (NET-CORS-REFLECT). With nothing deployed, both requirements are *not tested*.
- After a change, auditing version 2 replaces version 1 in the application, so the audit sees one version.
- While that audit runs, a third audit is refused. The application's sources and the stored files are unchanged afterwards.

## Works

| Area | Behaviour |
|---|---|
| Projects | `POST /builder/projects` with a name and a description queues a planning step. A project is in one of six states, and only one step runs at a time: every transition is a conditional update, and a second request gets `409 project_busy` |
| Plan approval | The plan (summary, features, files, how to run it) is shown before any code exists. Approving records who and when, and the writing step checks the approval again. Until code exists, the plan can be redone with feedback |
| File rules | Strict JSON reply schemas, then relative POSIX paths only (no `..`, `node_modules`, `.git` or hidden files except `.gitignore` and `.env.example`), text suffixes only, no NUL bytes, 100 KB per file, 40 files and 600 KB per project, `.json` must parse, deletes only of files that exist, no path written twice. A reply that breaks a rule makes no version and the reason is shown |
| Versions | Immutable, numbered, each with its parent, the request and who asked. Deterministic zip in object storage plus a manifest in the database. Restore makes a new version with the same bytes. Diff against the parent, capped at 2,000 lines. At most 30 versions per project. A change that changes nothing is not a version |
| Serving files | `text/plain`, `nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, `no-store`, only paths in the manifest. Each version downloads as a zip |
| Audit a version | Creates the application on first use, swaps in the version's archive as its one builder source, and starts the audit with the standard `begin()`. Rolls back and deletes the copy if anything fails |
| Model use | Calls are charged to the project (`model_calls.builder_project_id`; exactly one owner, enforced by the database). Per-project budget of 3 USD, checked before each call against everything the project already spent. The description is sent as untrusted data |
| Without a model | Each step stops with "No language model is configured…" and nothing is invented. The Builder pages say so up front |
| Worker | `builder.step` jobs run in the same worker. A step whose job failed for good returns the project to rest with a reason |
| Access | Every builder route is scoped to the workspace (outsiders get 404) and needs `edit` to change anything. Activity log entries for create, replan, approve, change, restore, audit and delete |
| Web | Builder in the navigation; project list; "Describe an app" form; project page with the plan and its approval, the version list, the selected version's diff and files, "Audit version N", "Restore version N", downloads, the change form, and delete. The page refreshes itself while a step runs |
| Capabilities | `builder` available (M7); `builder.run` "Run and test generated apps" planned |

## How it was checked

- **255 API tests** on PostgreSQL 16, 25 of them new:
  - 21 in `tests/test_builder.py`: the acceptance audit; plan approval, including a writing step forced to run without approval; versions, diffs and restore; nine file-rule violations; file, size and version limits; no model and an exhausted budget, including spending by another project; a change that changes nothing; one step at a time; a dead step; deletion; database checks on version parents and model-call owners; archive determinism and read-back checks; deletes and duplicate writes.
  - 4 in `tests/test_access.py`: every builder route is listed, outsiders get 404 and signed-out callers 401, and viewers and members get exactly their permissions.
- **14 browser tests**, one of them new. It describes an app with no model configured, watches the worker stop the step with the reason, and checks that no plan or version appears. It runs the axe WCAG 2.2 AA scan and the 320 px and 768 px overflow checks.
- **By hand through the UI**, with a stand-in model in the worker (the server had no real model). Created a project, approved the plan, asked for a change, read the diff, restored version 1, opened a served file (plain text, sandbox CSP), and audited version 2. The audit mapped both endpoints, reported the CORS finding and left both requirements not tested. Readiness was 80, provisional, "covers Network only". The project page was checked at 320 px. A temporary browser test then ran axe on a project page with two versions and a diff open: no violations.
- **26 protections removed one at a time** (below), and the earlier protections rerun.

Testing found three problems, all fixed:

- **A duplicate check that could never matter.** "Audit this version" refused a second running audit before copying anything, but `begin()` already refuses it and the request then rolls back. Removing the first check changed no outcome, so it was deleted. The test now also checks that a refused audit leaves the sources and stored files unchanged.
- **Untested limits.** The project-wide size limit had no test, and the budget test could not tell whether earlier spending counted. Both now have tests, and each also catches its mutant.
- **Roadmap text collision.** The new capability's description named "the sandbox runner", so a browser test looking for that capability found two. The description was reworded.

## Mutation checks

| Milestone 7 protection | Result |
|---|---|
| Code is written only after the plan is approved | Caught |
| Path rules: `..`, `node_modules`, file types | Caught, all three (`..` is also refused as a hidden part; the test catches it by the reason) |
| File size, NUL bytes, invalid JSON | Caught, all three |
| File count and project size limits | Caught, both |
| Archives are re-checked when read back | Caught |
| A change may delete only what exists, and write each path once | Caught, both |
| A change that changes nothing is not a version | Caught |
| The budget counts the project's earlier spending, and only the project's | Caught, both |
| Project lookups and the project list are scoped to the workspace | Caught, both |
| Viewers cannot ask for changes | Caught |
| One step at a time | Caught |
| Only files in the manifest are served, as plain text, with the sandbox CSP | Caught, all three |
| Version limit | Caught |
| An audit sees one version; a refused audit leaves no copy behind | Caught, both |
| Deleting a project deletes its archives | Caught |

The 56 earlier protections were rerun against this milestone's code, including the changed model gateway and audit routes. All are caught.

The worker loop's call to `runner.fail_orphaned` has no test, and neither has the audits' equivalent. The function itself is tested directly.

## Not done

- **Running and testing the generated app (`builder.run`).** Needs the sandbox runner: rootless, isolated containers with default-deny egress. Then a version could be started, its journeys drafted from the plan's features and run by the Functional agent, and the result fed into the same audit.
- **More than one stack.** The builder writes Node.js 20 with Express 4 and plain HTML/CSS/JS.
- **Git export.** Versions download as zip files. Pushing them to a repository needs the GitHub App (G1).
- **Streaming progress.** A step shows only its state until it ends. The model call is not streamed to the page.
