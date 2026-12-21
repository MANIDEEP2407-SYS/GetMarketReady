"""Outbound HTTP to hosts that users submitted. Scope and address are checked at connect time.

Checking a URL's text is not enough: DNS can answer differently when the connection is made
(DNS rebinding), and a redirect can point anywhere. Here every TCP connection goes through
GuardedBackend, which refuses hosts outside the scope, resolves the name itself, refuses
non-public addresses, and connects to the address it checked. TLS still verifies the
certificate against the hostname, because httpcore passes the original host as the server name.

Callers must not follow redirects automatically; Prober follows them by hand within scope.
"""

import ipaddress
import socket
import time
from collections.abc import Iterable

import httpcore
import httpx

USER_AGENT = "VibeAuditAI/0.3 (authorized passive check)"


class OutOfScope(httpcore.ConnectError):
    """The host is not one the user authorized and proved control of."""


class BlockedAddress(httpcore.ConnectError):
    """The host resolved to a private, loopback or otherwise non-public address."""


def _allowed(address: str, allow_loopback: bool) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if allow_loopback and ip.is_loopback:
        return True
    return ip.is_global and not ip.is_multicast


class GuardedBackend(httpcore.SyncBackend):
    def __init__(self, scope: Iterable[str], *, allow_loopback: bool = False):
        self.scope = {h.lower() for h in scope}
        self.allow_loopback = allow_loopback
        self.refused: list[str] = []

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.NetworkStream:
        if host.lower() not in self.scope:
            self.refused.append(f"{host}: not in scope")
            raise OutOfScope(f"{host} is not an authorized host")
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise httpcore.ConnectError(f"{host} could not be resolved") from exc
        addresses = list(dict.fromkeys(info[4][0] for info in infos))
        if not addresses or not all(_allowed(a, self.allow_loopback) for a in addresses):
            self.refused.append(f"{host}: resolves to a non-public address")
            raise BlockedAddress(f"{host} resolves to a non-public address")
        error: Exception | None = None
        for address in addresses:
            try:
                return super().connect_tcp(address, port, timeout, local_address, socket_options)
            except httpcore.ConnectError as exc:
                error = exc
        raise error or httpcore.ConnectError(f"{host} could not be reached")


def guarded_client(
    scope: Iterable[str], *, allow_loopback: bool = False, timeout: float = 10
) -> tuple[httpx.Client, GuardedBackend]:
    backend = GuardedBackend(scope, allow_loopback=allow_loopback)
    transport = httpx.HTTPTransport(retries=0)
    # httpx does not expose the network backend; replace its pool with one that uses ours.
    transport._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        max_connections=2,
        network_backend=backend,
    )
    client = httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,  # no proxies from the environment: they would bypass the checks
        headers={"User-Agent": USER_AGENT},
    )
    return client, backend


class Prober:
    """A rate-limited, read-only client: GET and HEAD only, bounded bodies, bounded count."""

    def __init__(
        self,
        client: httpx.Client,
        backend: GuardedBackend,
        *,
        max_requests: int = 40,
        min_interval: float = 0.5,
        max_body: int = 256 * 1024,
    ):
        self.client, self.backend = client, backend
        self.max_requests, self.min_interval, self.max_body = max_requests, min_interval, max_body
        self.sent = 0
        self._last = 0.0

    def __enter__(self) -> "Prober":
        return self

    def __exit__(self, *exc) -> None:
        self.client.close()

    def get(self, url: str, *, method: str = "GET", headers: dict | None = None) -> "Fetched":
        if method not in ("GET", "HEAD"):
            raise ValueError("only read-only methods are allowed")
        if self.sent >= self.max_requests:
            raise RequestBudgetSpent
        host = (httpx.URL(url).host or "").lower()
        if host not in self.backend.scope:
            self.backend.refused.append(f"{host}: not in scope")
            raise OutOfScope(f"{host} is not an authorized host")
        wait = self._last + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.sent += 1
        self._last = time.monotonic()
        with self.client.stream(method, url, headers=headers or {}) as response:
            body = b""
            if method == "GET":
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) >= self.max_body:
                        body = body[: self.max_body]
                        break
            return Fetched(
                url=str(response.url),
                status=response.status_code,
                headers=response.headers,
                body=body,
                http_version=response.http_version,
            )


class RequestBudgetSpent(Exception):
    pass


class Fetched:
    def __init__(self, *, url: str, status: int, headers: httpx.Headers, body: bytes, http_version):
        self.url, self.status, self.headers, self.body = url, status, headers, body
        self.http_version = http_version

    def header(self, name: str) -> str | None:
        return self.headers.get(name)

    def set_cookies(self) -> list[str]:
        return self.headers.get_list("set-cookie")


def make_prober(scope: Iterable[str], settings) -> Prober:
    client, backend = guarded_client(scope, allow_loopback=settings.probe_allow_loopback)
    return Prober(
        client,
        backend,
        max_requests=settings.probe_max_requests,
        min_interval=settings.probe_min_interval_seconds,
    )
