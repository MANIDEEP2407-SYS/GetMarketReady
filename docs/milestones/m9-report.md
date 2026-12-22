# Milestone 9 report

Completed 2026-12-22, except the external review and a real deployment (see "Not done").

**Acceptance.** "Load, restore and external security review completed." **Partly met.**

| Part | Result |
|---|---|
| Load | Measured, on a development machine (below). It found a serious stall, now fixed |
| Restore | Met by an automated test: a backup made with the real `pg_dump` is restored into an empty installation, and the data, schema, files and two-step secrets match |
| External security review | **Not done.** It needs someone outside the project |

## Works

| Area | Behaviour |
|---|---|
| Encryption | Stored files and two-step secrets, with key rotation. Production does not start without a key |
| Storage | Local disk or S3 |
| Accounts | Email confirmation, password reset and change, list of sessions, two-step sign-in with recovery codes |
| Workspaces | Several per person, four roles, invitations by link, renaming |
| Quotas | Members, applications, Builder projects, audits a day, storage, model cost over 30 days |
| CI gate (G4) | A GitHub Action submits the tracked files and waits for a verdict: pass, fail, inconclusive or recorded. Only verified findings that are new or worse block |
| Operations | `python -m vibe_audit.ops`: backup, check-backup, restore, rotate-keys, prune, migrate, new-key ([guide](../operations.md)) |
| Deployment files | Images for the API and web, a compose file for one host, a CI job that builds and starts them |

Decisions are in [ADR 0011](../adr/0011-production-security-and-operations.md).

## How it was checked

- **420 API tests** on PostgreSQL 16 and **19 browser tests**, all passing. The browser tests include the axe WCAG 2.2 AA scan and the 320 px and 768 px overflow checks on the new pages.
- **A run with production settings, without containers.** The production web build, the API and the worker ran behind an HTTPS proxy with the same routes as the Caddy file, used by a real browser. Sign-up gave a `Secure`, `HttpOnly`, `__Host-` cookie. A request from another origin was refused. An uploaded app was stored encrypted and audited, and the planted `eval` was found. There were no browser errors.
- **54 protections removed one at a time** (below), and the 113 earlier ones rerun.

## Load

`scripts/load_check.py` on the development machine: Windows, 24 processor threads, **one** API process, clients on the same machine, 6 seconds each, no failed requests.

| Request | Visitors at once | Requests/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| Session check | 16 | 612 | 24 ms | 32 ms | 65 ms |
| Session check | 64 | 585 | 102 ms | 144 ms | 154 ms |
| List of 50 applications | 16 | 344 | 42 ms | 82 ms | 89 ms |
| List of 50 applications | 64 | 336 | 176 ms | 219 ms | 225 ms |
| Workspace with usage | 16 | 248 | 61 ms | 88 ms | 106 ms |
| Sign-in | 8 | 73 | 109 ms | 127 ms | 132 ms |

These show that the API stays steady when more visitors arrive than it can serve at once. They are not a forecast for another machine, and they do not cover uploads or many audits at a time.

## Problems found by checking, all fixed

- **The API could stall under load.** With 64 visitors at once, requests waiting for a database connection took every thread, and those that had a connection could not finish. Requests failed after 30 seconds. This was there since Milestone 1. Requests now wait without taking a thread.
- **Slow mail could have blocked everyone.** The first version of that fix kept a connection reserved until the mail after a response was sent. It is now given back before the response.
- **A restore that failed.** `pg_restore` misreads a pipe on Windows. It now reads a temporary file.
- **Mistakes in the deployment files**, found by tests and by the production-like run: a wrong start command, a proxy address another container could have taken, and a page address in the CI job that does not exist.
- **A backup that could not be restored**, found by the first CI run. The tools there were newer than the server: the backup was made and checked as intact, and loading it failed. `backup` and `restore` now stop when the versions differ.
- **The API image did not build**, also found by the first CI run: Playwright's Node.js needs `libatomic1`, which the base image lacks.
- **A second problem in the same file** was hidden from the CI gate, because a finding is identified by its rule and file. The gate now also compares severity, standing and lines.

One stall was not ours: on Windows, two server processes that share a port leave some connections unanswered. A bare server without any of this project's code does the same (1 of 46 rounds with two processes, 0 of 48 with one). So the load check uses one process on Windows. Production is meant to use two on Linux, which has not been measured.

## Mutation checks

| Milestone 9 protection | Result |
|---|---|
| Encryption: values bound to their place, unencrypted files refused, a cut-off file noticed | Caught, all three |
| Emailed links: one purpose, expiry, same address, earlier links stop working | Caught, all four |
| A password reset or change ends other sessions; only one's own sessions can be ended | Caught, all three |
| Two-step sign-in: asked for, each code and recovery code works once, daily limit, needed to turn it off | Caught, all five |
| Limits on guessing the password inside a session, and on mail per address | Caught, both |
| Members: no invitation, promotion or removal above one's own role; only managers remove; an owner stays | Caught, all five |
| Invitations: only the invited address, not when withdrawn or expired; workspaces open only to members | Caught, all four |
| Removing a member revokes the CI tokens they made | Caught |
| Quotas for members, applications, storage and audits, also when requests arrive together | Caught, all five |
| Gate: only verified findings at the threshold block; worse findings and second cases are seen | Caught, all four |
| Gate: never *pass* without a finished, comparable audit; a pull request is never a baseline | Caught, all four |
| CI tokens: one application, expiry, revocation | Caught, all three |
| Restore: empty database, empty store, checked backup | Caught, all three |
| Backup: encrypted dump, a failed dump is not accepted | Caught, both |
| Key rotation reports failures and covers two-step secrets; clean-up keeps live links and sessions | Caught, all four |
| Connections: no waiting inside a thread, none held after the response | Caught, both |

The first run missed two. Nothing tested an invitation by someone demoted at that moment, and the test for restoring over an existing database was passing because of a different check. A third was caught for the wrong reason. All three now have a proper check. The 113 earlier protections were rerun against this milestone's code, and all are caught.

## Not done

- **External security review.**
- **A real deployment.** Only the CI job "Production images" builds the images and starts the compose file; no real host has run them.
- **Real services.** S3 was tested against a simulator (moto) and mail against a stand-in SMTP server. The GitHub Action ran against a real server, but never on GitHub.
- **The sandbox and the GitHub App**, and what depends on them: running submitted or generated code, active security tests, private repositories, pull request review, fix pull requests.
- **Smaller gaps:** the CI trend dashboard, alerts, a tool for someone who lost all their two-step codes, and a tested way back from an upgrade other than restoring.
