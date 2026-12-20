# Milestone 1 report

Completed 2026-12-21.

## Works

| Area | Behaviour |
|---|---|
| Accounts | Register, sign in, sign out; server-side sessions; throttling |
| Tenancy and roles | Workspace per account; owner, admin, member and viewer permissions enforced on every route |
| Applications | Create, edit, delete, with features, journeys and external services |
| Sources | Public URL (validated, not fetched); public GitHub repository (checked with GitHub, pinned to a commit); ZIP up to 50 MB (inspected, not extracted); documents up to 10 MB (stored, not read) |
| Testing authorization | Per host, versioned statement, 7 to 90 days, revocable; ends when its host is removed |
| Activity log | Append-only, enforced by the database |
| Agent contracts | Schemas and their honesty rules, tested; nothing executes them |
| Web | Landing, roadmap, authentication, dashboard, applications, submission, activity |

## How it was checked

- 85 API tests against PostgreSQL 16. Every route taking an application ID is tested for outsiders, signed-out users and each role, and a test fails if a new route is not added to that list.
- Six protections were removed one at a time to confirm that the suite fails without them: tenant filter, role check, session revocation, row lock, log trigger and symlink check.
- 11 browser tests, including axe checks against WCAG 2.2 AA rules and sideways-scroll checks at 320 and 768 px on every page.
- Production build of the web app.
- A live lookup of one public GitHub repository. The automated tests use a fake GitHub.

Browser testing found one serious defect, now fixed: Next.js cut proxied uploads off at 10 MB. The suite uploads a 48 MB archive to guard against it.

## Not done

- **Roles have no interface yet.** They are enforced, but every account is the owner of its own workspace until invitations arrive (M9).
- **No password reset, email verification or MFA** (M9).
- **Uploads are not encrypted at rest** on the local disk (M9, or M2 if hosted earlier).
- **`docker-compose.yml` has not been run.** Its syntax is valid, but Docker Desktop did not start on the development machine.
- **Redis and Celery are not installed**, as explained in [ADR 0001](../adr/0001-modular-monolith.md).
- **shadcn/ui, Recharts and React Flow are not installed.** M1 needs a few small components and has nothing to chart. React Flow arrives with the M2 architecture map.
- The app is dark only.
