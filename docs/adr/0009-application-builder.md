# ADR 0009: The Application Builder writes code only after approval, keeps every version, and never runs it here

Status: accepted (Milestone 7)

## Context

The brief asks for an AI Application Builder: a person describes an app, the platform plans it, writes it, changes it on request, and sends the result through the same audit as a submitted app. It also says to "never silently change production applications", to use "version control, isolated workspaces, diffs, checkpoints, and user approval", and to "avoid endless autonomous modification loops" with "execution budgets, iteration limits, and human approval checkpoints".

Milestone 7's acceptance asks for "a running, tested app". Running generated code safely needs the sandbox runner: rootless containers, no host mounts, default-deny egress, gVisor or a microVM. This installation has no working container runtime (ADR 0005 and the Milestone 3 report). Running model-written code in the worker process would break the platform's own security model.

## Decision

1. **Every step is a person's action.** A step is one model call queued as a job (`builder.step`): plan, write from the plan, or change. Nothing starts another step by itself, so there is no autonomous loop to bound. The project's state machine (`planning → plan_ready → generating → ready ⇄ changing`, plus `failed`) allows one step at a time. Each transition is a conditional `UPDATE … WHERE state IN (…)`, so a second click, a second tab or a second worker gets `409 project_busy`.
2. **No code before the plan is approved.** The plan (summary, up to 15 features, up to 60 files, how to run it) is shown first. Approving it records who approved it and when, in the same conditional update that starts the step. The step itself checks the approval again before writing anything. A plan can be redone with feedback until code exists.
3. **The model's reply is checked before anything is stored.** Replies use strict JSON schemas. Then the file rules apply:
   - paths are relative POSIX paths, with no `..`, no empty parts, no drive letters, no backslashes and no control characters;
   - no `node_modules` or `.git`, and no hidden files except `.gitignore` and `.env.example`;
   - only text suffixes (`.js .mjs .cjs .ts .json .html .css .md .txt .svg .sql`) plus a few known names;
   - no NUL bytes, at most 100 KB per file, 40 files and 600 KB per project;
   - `.json` files must parse;
   - a change may delete only files that exist, and may not write one path twice.

   A reply that breaks a rule makes no version. The project returns to where it was, with the reason shown. A change that changes nothing makes no version either.
4. **Versions (checkpoints) are immutable and numbered.** Each version is a deterministic zip in object storage (fixed timestamps and modes, sorted entries), with a manifest of paths, sizes and hashes in the database. A version records its parent, the request that made it and who asked. Restoring an old version makes a new version with the same bytes, so nothing is ever overwritten or lost. A database check makes version 1 the only one without a parent. Archives are re-checked against the path rules when read back. The diff between a version and its parent is computed on request and capped at 2,000 lines.
5. **Generated code is never executed or rendered by the platform.** Files are served as `text/plain` with `nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`, and only paths in the version's manifest can be served. The archive is a download. **Running and testing the app is a separate capability, `builder.run`, marked planned** until the sandbox runner exists.
6. **"Audit this version" goes through the unchanged audit pipeline.** The first audit creates an application from the project: its description comes from the plan, its environment is `local`, and the plan's features become its requirements. Every audit copies the version's archive into the application as an archive source and removes the project's previous version from it, so an audit always examines exactly one version. Then the standard `begin()` starts the audit, with the same refusal if one is already running. If anything fails, the transaction rolls back and the copied file is deleted. With nothing deployed, the journeys cannot run and the requirements are reported as not tested. The app is not marked as passing.
7. **The model's spending has one owner.** `model_calls` now belongs to an audit **or** to a builder project (check `one_owner`). Each project has its own budget (3 USD by default), checked before each call against a worst-case cost that includes everything the project already spent. The builder's prompt treats the description as untrusted data, forbids credentials and harmful code, and asks for configuration through environment variables with an `.env.example`.
8. **Deleting a project deletes its versions** (rows and stored archives). An application made from it keeps its own copy of the audited version and all its audits.

## Consequences

- A prompt yields a reviewed plan, stored and versioned code, diffs, restores, and an audit of any version under the same rules as any other app. It does **not** yet yield a running, tested app. That half of the acceptance waits for the sandbox runner, and the Roadmap says so.
- Code quality depends on the model. Nothing claims the code works: a static audit can find structural and security problems, not prove the features behave.
- One stack is generated (Node.js 20, Express 4, plain HTML/CSS/JS). It keeps generated apps small and inside the static analysers' coverage. More stacks can come with the runner.
- A worker that dies mid-step leaves the project busy until the job's lease expires. When the job finally fails, `runner.fail_orphaned` returns the project to its resting state with a reason.
