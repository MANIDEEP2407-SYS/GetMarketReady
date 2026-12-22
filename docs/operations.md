# Operations

How to run Vibe Audit AI in production, on one host, with the files in [`deploy/`](../deploy).

**What has been tried.** No real host has run this yet. The machine this was written on has no working Docker, so only the CI job "Production images" builds the images and starts the compose file; look there for its latest result. What was tried without containers is listed in the [Milestone 9 report](milestones/m9-report.md). Do a trial run before you rely on this.

## First start

Needs a Linux host with Docker Compose, a domain name that points to it, ports 80 and 443 open, and an account at a mail service.

1. Copy `deploy/production.env.example` to `deploy/production.env` and fill it in. The file says how to make each value.
2. Store a copy of `VIBE_ENCRYPTION_KEYS` somewhere other than this host and other than your backups. **Without it, stored files, two-step sign-in and every backup are lost for good.**
3. Start it:

   ```bash
   docker compose --env-file deploy/production.env -f deploy/docker-compose.yml up -d --build
   ```

4. Open `https://<your domain>/sign-up`. Registration is open to anyone who can reach the site. To run it privately, limit who can reach it (firewall or VPN).

In the commands below, `$COMPOSE` stands for `docker compose --env-file deploy/production.env -f deploy/docker-compose.yml`.

| Part | Reachable from | Notes |
|---|---|---|
| `proxy` (Caddy) | Internet | TLS certificate, and `/api` straight to the API |
| `web` | `proxy` | Has no access to the database |
| `api` | `proxy` | Believes the visitor's address only from the proxy |
| `worker` | nobody | Runs audits, with memory, processor and process limits |
| `postgres` | `api`, `worker`, `migrate`, `ops` | On a network with no route to the internet |

The worker fetches repositories and visits sites that people have authorized. Submitted code is read, never run. Its browser does run the JavaScript of the sites it tests.

## Backups

A backup is a folder with an encrypted dump of the database, the stored files (still encrypted) and a manifest with checksums. It does not contain the encryption keys.

```bash
sudo install -d -o 10001 deploy/backups          # once: the container's user must be able to write
$COMPOSE run --rm ops backup /backups/2027-01-01
$COMPOSE run --rm ops check-backup /backups/2027-01-01
```

Run it daily from cron, and copy the folder to another place. `backup` never overwrites a folder. A folder without `manifest.json` is an unfinished backup. `check-backup` reads and decrypts everything without changing anything.

`backup` and `restore` stop if `pg_dump` or `pg_restore` is not the server's major version, because such a backup can look intact and still fail to load. The image has the right version. If you move to a newer PostgreSQL, change the client version in `apps/api/Dockerfile` with it.

The database is dumped first and the files are copied after. A file deleted in between is in the dump but not in the backup, and `restore` lists it.

## Restore

Restoring works only into an empty database and an empty file store, so it cannot overwrite a running installation.

1. On a new host, put the **same** encryption keys in `deploy/production.env`.
2. Start only the database: `$COMPOSE up -d --build --wait postgres`
3. `$COMPOSE run --rm --no-deps ops restore /backups/2027-01-01`
4. `$COMPOSE up -d`

The backup is checked before anything is loaded. If loading the database fails, the database stays empty. If copying the files fails after that, delete the new volumes and start again. An older backup is brought up to the current schema. While it loads, the decrypted dump is in a temporary file without a name. The container keeps that file in memory, so the host needs more free memory than the size of the dump.

Practise this before you need it.

## Changing the encryption key

1. Make a key: `$COMPOSE run --rm ops new-key`
2. Put it **first**, with a new id: `VIBE_ENCRYPTION_KEYS=k2:<new>,k1:<old>`
3. `$COMPOSE up -d`, so that every process knows both.
4. `$COMPOSE run --rm ops rotate-keys`. It can be stopped and run again. If it reports anything it could not rotate, keep the old key until that is settled.
5. Remove the old key and run `$COMPOSE up -d`.

Old backups still need the old key. Keep it for as long as you keep them.

## Upgrades

1. Back up.
2. Get the new version and run `$COMPOSE up -d --build`. The `migrate` service updates the schema before the API and worker start.

There is no tested way back other than restoring the backup.

## Routine

| When | What |
|---|---|
| Daily | Backup, and a copy elsewhere |
| Weekly | `$COMPOSE run --rm ops prune` deletes expired links, and sign-in attempts and ended sessions older than 30 days |
| Monthly | `check-backup` on the newest copy; `$COMPOSE build --pull`, then `$COMPOSE up -d`, for security updates of the base images |
| Twice a year | A practice restore on another host |

`GET /api/v1/health` answers 200 when the API can reach its database. Nothing here sends alerts: point an uptime monitor at it. Logs: `$COMPOSE logs api worker`.

## Capacity

`apps/api/scripts/load_check.py` measures the API on the machine it runs on. The figures from the development machine are in the [Milestone 9 report](milestones/m9-report.md).

- Each process works on at most `VIBE_DATABASE_POOL_SIZE` (15) requests at once and uses that many connections. Others wait their turn. All API and worker processes together must stay below PostgreSQL's `max_connections` (100).
- One worker runs one audit at a time. For more, run `$COMPOSE up -d --scale worker=3`.
- To run on more than one host, use S3 storage instead of the local volume.

## When something is wrong

| Sign | Look at |
|---|---|
| The API does not start | `$COMPOSE logs migrate api`. It refuses to start without an encryption key or with addresses that are not https |
| Audits stay queued | `$COMPOSE ps worker` and its logs. An audit whose worker stopped is picked up again after two minutes |
| No mail arrives | `$COMPOSE logs api`. A failed delivery is logged, not retried |
| "Encrypted under a key that is not configured" | A key was removed before `rotate-keys` finished. Put it back |
| Someone lost their phone and their recovery codes | There is no command for this yet. It needs a careful change in the database by the operator, after making sure who is asking |
