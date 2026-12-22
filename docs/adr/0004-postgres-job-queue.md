# ADR 0004: A PostgreSQL job queue instead of Redis and Celery, for now

**Status:** accepted, 2026-12-21. Replaces the queue part of [ADR 0001](0001-modular-monolith.md).

**Context.** Milestone 2 needs work that outlives a request: an audit downloads a repository, reads up to 200 MB of source and may call a model. The brief names Redis and Celery. Docker Desktop does not start on the development machine (ADR 0003), so Redis would be one more service to install by hand, and Celery's at-least-once delivery would still need idempotent tasks and a database record of each audit's state.

**Decision.** Jobs are rows in a `jobs` table. A worker claims one with `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED)`, holds a lease that a background thread renews, and retries only errors marked retryable (a GitHub outage, say), with exponential backoff. All times come from the database clock. A job whose lease lapses is claimed again; one that runs out of attempts is marked failed and its audit with it. The audit row, not the queue, is the source of truth for progress, cancellation and the time limit.

**Consequences.**
- One less service, and jobs commit or roll back with the data they change.
- Throughput is bounded by PostgreSQL. That is far beyond what audits that take minutes each will need for a long time.
- No fan-out or scheduled tasks. When Milestone 3 runs agents in parallel, or the event volume grows, revisit this; the `jobs.queue` module is the only code that would change.
- Live progress is polled (every 1.5 s) instead of pushed over WebSockets, since nothing publishes events yet.
