# ADR 0011: Encryption, accounts, a CI gate that needs proof, and operations

Status: accepted (Milestone 9)

## Decisions

1. **Encrypt in the application, not only on the disk.** Stored files and two-step secrets use AES-256-GCM. Each file has its own key, wrapped by a key from the server's configuration. Every value is bound to what it is and where it belongs, so one copied to another place does not decrypt. Production does not start without a key and refuses stored files that were never encrypted. *Cost:* whoever loses the key loses the data, and files are decrypted in memory.
2. **Two-step sign-in is not removed by a password reset.** Access to someone's mailbox alone must not be enough. Recovery codes are the way back. *Cost:* someone who loses both needs the operator.
3. **Roles are checked again under a lock.** Changes to members lock the workspace and read the caller's own role again. Nobody can act on someone above them, and a workspace always keeps an owner.
4. **The CI gate blocks only on verified findings that are new or worse.** Hypotheses and a model's opinions are listed and never block, as the brief demands. If two audits cannot be compared, the verdict is *inconclusive*, never *pass*. A finding's identity is its rule and file, so the gate also compares severity, standing and the text of the lines. Otherwise a second problem in a file that already had one would go unnoticed.
5. **CI audits look only at the submitted code.** They leave out the application's live sites, because those do not show the change. A CI token can start an audit of one application and read its verdict, and nothing else.
6. **A request holds a database connection only while it does its work.** Each process admits as many requests as it has connections. The rest wait without taking a thread, and the connection is given back before the response is sent. The load check showed why: with the usual setup, 64 visitors at once took every thread while waiting for connections, and requests that had one could not finish.
7. **Backups are made by our own command around `pg_dump`.** It keeps the database and the files together, encrypts the dump, and verifies everything before a restore. Restoring needs an empty target.
8. **One host with Docker Compose.** It matches the modular monolith (ADR 0001). S3 storage and a scalable worker leave the way to more hosts open.

## Consequences

- The gate trusts the branch name that the build sends. Someone who can edit the workflow can avoid the gate or record a misleading baseline. Protect the workflow file with code owners and required checks.
- Findings store at most ten lines per rule and file, so the gate cannot see a further case beyond the tenth.
- A newly published advisory for an unchanged dependency looks new until the base branch is audited again.
