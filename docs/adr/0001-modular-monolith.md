# ADR 0001: Modular monolith, with the queue deferred to Milestone 2

**Status:** accepted, 2026-12-21. The queue decision is replaced by [ADR 0004](0004-postgres-job-queue.md).

**Context.** The brief asks for FastAPI, PostgreSQL, Redis and Celery in a modular monolith. Milestone 1 has no work that outlives a request.

**Decision.** Ship one API process with strict module boundaries. Add Redis and Celery in Milestone 2, when the first agent needs them. Login throttling uses PostgreSQL, so it is correct across processes without Redis.

**Consequences.** Fewer moving parts now. Milestone 2 must add the worker, its deployment and its failure handling together.
