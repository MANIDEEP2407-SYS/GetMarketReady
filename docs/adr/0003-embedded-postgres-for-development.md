# ADR 0003: Embedded PostgreSQL for development and tests

**Status:** accepted, 2026-12-21

**Context.** The schema uses PostgreSQL features (JSONB, triggers, composite foreign keys), so SQLite tests would prove little. Requiring Docker makes first-run setup fragile, especially on Windows.

**Decision.** `python -m vibe_audit.dev` and the test suite start real PostgreSQL 16 binaries from the `pixeltable-pgserver` package. Setting `VIBE_DATABASE_URL` or `VIBE_TEST_DATABASE_URL` uses any other server, including the one in `docker-compose.yml`.

**Consequences.** Tests run against the real engine without containers. The package is a development dependency only. Docker is still required from Milestone 3 for sandboxes.
