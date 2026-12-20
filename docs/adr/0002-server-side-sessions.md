# ADR 0002: Server-side sessions instead of JWTs

**Status:** accepted, 2026-12-21

**Context.** The platform stores customers' source code. Logout and compromise response must take effect immediately.

**Decision.** Random 256-bit tokens in an HttpOnly cookie, with only their SHA-256 hash in PostgreSQL. The web app proxies the API, so the cookie is first-party.

**Consequences.** One indexed lookup per request. Revocation is immediate, and a database leak does not expose usable tokens. CI tokens for Module 10 will be a separate, scoped credential type.
