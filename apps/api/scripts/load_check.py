"""How much one API host answers, and how fast: python scripts/load_check.py

Starts its own temporary database and a production-mode API, fills one workspace, then sends
requests for about a minute. The clients run on the same machine, so the numbers describe that
machine under both loads, not what another one will do.
"""

import asyncio
import base64
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import httpx
import pixeltable_pgserver

from vibe_audit.dev import migrate

SECONDS = 6
PER_CLIENT = 16
# On Windows, processes that share a port leave some connections unanswered, whatever the
# application (a bare one does it too). Production runs two on Linux.
WORKERS = 1 if sys.platform == "win32" else 2
ORIGIN = "https://load.example.com"
PASSWORD = "correct horse battery"  # noqa: S105 (exists only in the temporary database)


async def visit(base, headers, users, method, path, body, start_at):
    """Requests from this process: how long each took, and how many failed."""
    times, failed = [], 0
    await asyncio.sleep(max(0, start_at - time.time()))
    end = time.perf_counter() + SECONDS

    async def visitor(client):
        nonlocal failed
        while time.perf_counter() < end:
            start = time.perf_counter()
            try:
                reply = await client.request(method, path, json=body, headers=headers)
                ok = reply.status_code < 400
            except httpx.HTTPError:
                ok = False
            times.append(time.perf_counter() - start)
            failed += not ok

    async with httpx.AsyncClient(base_url=base, timeout=30) as client:
        await asyncio.gather(*(visitor(client) for _ in range(users)))
    return times, failed


def visit_in_process(*arguments):
    return asyncio.run(visit(*arguments))


def measure(pool, name, base, headers, users, method, path, body=None):
    # One Python client tires at around 16 users, long before the server does.
    groups = max(1, users // PER_CLIENT)
    start_at = time.time() + 0.5
    arguments = (base, headers, users // groups, method, path, body, start_at)
    waiting = [pool.submit(visit_in_process, *arguments) for _ in range(groups)]
    results = [w.result() for w in waiting]
    times = [t for found, _ in results for t in found]
    failed = sum(n for _, n in results)
    cuts = statistics.quantiles(times, n=100)
    print(
        f"{name:28} {users:4} users  {len(times) / SECONDS:7.0f} requests/s  "
        f"p50 {cuts[49] * 1000:6.0f} ms  p95 {cuts[94] * 1000:6.0f} ms  "
        f"p99 {cuts[98] * 1000:6.0f} ms  {failed} failed",
        flush=True,
    )
    return failed


async def fill(base):
    headers = {"Origin": ORIGIN}
    async with httpx.AsyncClient(base_url=base, headers=headers, timeout=30) as client:
        account = {"email": "load@example.com", "display_name": "Load", "password": PASSWORD}
        made = await client.post("/auth/register", json=account)
        made.raise_for_status()
        # The cookie is Secure, and this test speaks plain HTTP to the API, as the proxy does.
        headers["Cookie"] = made.headers["set-cookie"].split(";")[0]
        for i in range(50):
            body = {"name": f"Application {i}", "description": "Load check"}
            reply = await client.post("/applications", json=body, headers=headers)
            reply.raise_for_status()
    return headers


def run(base):
    print(f"{WORKERS} API process(es), {os.cpu_count()} processor threads", flush=True)
    headers = asyncio.run(fill(base))
    login = {"email": "load@example.com", "password": PASSWORD}
    failed = 0
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(abs, range(4)))  # started before anything is timed
        for name, users, method, path, body in (
            ("Session check", 16, "GET", "/auth/me", None),
            ("Session check", 64, "GET", "/auth/me", None),
            ("List of 50 applications", 16, "GET", "/applications", None),
            ("List of 50 applications", 64, "GET", "/applications", None),
            ("Workspace with usage", 16, "GET", "/workspace", None),
            ("Sign-in (password hashing)", 8, "POST", "/auth/login", login),
        ):
            failed += measure(pool, name, base, headers, users, method, path, body)
    return failed


def main():
    folder = Path(tempfile.mkdtemp(prefix="vibe-load-"))
    server = pixeltable_pgserver.get_server(folder / "postgres", cleanup_mode="stop")
    migrate(server.get_uri())
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    environment = os.environ | {
        "VIBE_ENVIRONMENT": "production",
        "VIBE_DATABASE_URL": server.get_uri(),
        "VIBE_STORAGE_ROOT": str(folder / "objects"),
        "VIBE_ALLOWED_ORIGINS": f'["{ORIGIN}"]',
        "VIBE_ENCRYPTION_KEYS": "load:" + base64.b64encode(os.urandom(32)).decode(),
        "VIBE_MAIL_DRIVER": "none",
    }
    command = [sys.executable, "-m", "uvicorn", "--factory", "vibe_audit.main:create_app"]
    api = subprocess.Popen(  # noqa: S603
        [*command, "--port", str(port), "--workers", str(WORKERS), "--log-level", "warning"],
        env=environment,
    )
    base = f"http://127.0.0.1:{port}/api/v1"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{base}/health").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            print("The API did not start.", file=sys.stderr)
            return 1
        return 1 if run(base) else 0
    finally:
        if sys.platform == "win32":  # stopping only the parent would leave its workers running
            stop = ["taskkill", "/PID", str(api.pid), "/T", "/F"]
            subprocess.run(stop, capture_output=True)  # noqa: S603
        else:
            api.terminate()
        api.wait(timeout=15)
        server.cleanup()


if __name__ == "__main__":
    sys.exit(main())
