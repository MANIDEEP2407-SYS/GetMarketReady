"""A local forward proxy that is the browser's only way out.

The journey runner starts Chromium with this proxy for every scheme, loopback included, so
the browser cannot reach anything the proxy refuses. For each connection the proxy checks
that the host is in scope, resolves the name itself, refuses it if any address is not public
(the same rule as the guarded HTTP client), and connects to the address it checked. HTTPS
goes through CONNECT tunnels, so certificates are still verified by the browser against the
hostname. Plain-HTTP requests are forwarded one per connection, so a kept-alive proxy
connection can never carry a request for a second host.
"""

import contextlib
import socket
import socketserver
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from vibe_audit.net.guarded import _allowed

MAX_HEAD = 64 * 1024
IDLE_SECONDS = 30


@dataclass
class EgressLog:
    allowed: int = 0
    refused: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def refuse(self, entry: str) -> None:
        with self.lock:
            if entry not in self.refused and len(self.refused) < 50:
                self.refused.append(entry)

    def allow(self) -> None:
        with self.lock:
            self.allowed += 1


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, scope: set[str], allow_loopback: bool, log: EgressLog):
        self.scope, self.allow_loopback, self.log = scope, allow_loopback, log
        super().__init__(("127.0.0.1", 0), _Handler)


class _Handler(socketserver.BaseRequestHandler):
    server: _Server

    def handle(self) -> None:
        client = self.request
        client.settimeout(IDLE_SECONDS)
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(8192)
            if not chunk:
                return
            head += chunk
            if len(head) > MAX_HEAD:
                return self._reply(client, 431, "request head too large")
        head, _, rest = head.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ", 2)
        except ValueError:
            return self._reply(client, 400, "bad request line")

        if method.upper() == "CONNECT":
            host, _, port_text = target.rpartition(":")
            port = int(port_text) if port_text.isdigit() else 443
        else:
            url = urlsplit(target)
            if url.scheme not in ("http", "ws") or not url.hostname:
                return self._reply(client, 400, "absolute http URL expected")
            host, port = url.hostname, url.port or 80
        host = host.strip("[]").lower()

        upstream = self._connect(host, port)
        if upstream is None:
            return self._reply(client, 403, f"{host} is outside the tested scope")
        with upstream:
            if method.upper() == "CONNECT":
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                if rest:
                    upstream.sendall(rest)
            else:
                path = url.path or "/"
                if url.query:
                    path += "?" + url.query
                headers = [
                    line
                    for line in lines[1:]
                    if line.split(":", 1)[0].strip().lower()
                    not in ("proxy-connection", "connection", "keep-alive", "proxy-authorization")
                ]
                request_line = f"{method} {path} {version}"
                outgoing = "\r\n".join([request_line, *headers, "Connection: close"])
                upstream.sendall(outgoing.encode("latin-1") + b"\r\n\r\n" + rest)
            _pipe(client, upstream)

    def _connect(self, host: str, port: int) -> socket.socket | None:
        log, scope = self.server.log, self.server.scope
        if host not in scope:
            log.refuse(f"{host}: not in scope")
            return None
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            log.refuse(f"{host}: name not resolved")
            return None
        addresses = [info[4][0] for info in infos]
        if not addresses or not all(_allowed(a, self.server.allow_loopback) for a in addresses):
            log.refuse(f"{host}: resolves to a non-public address")
            return None
        # Every address was checked above, so any of them may be tried (IPv6 first, often).
        for family, _, _, _, address in infos:
            upstream = socket.socket(family, socket.SOCK_STREAM)
            upstream.settimeout(IDLE_SECONDS)
            try:
                upstream.connect(address)
            except OSError:
                upstream.close()
                continue
            log.allow()
            return upstream
        log.refuse(f"{host}: connection failed")
        return None

    @staticmethod
    def _reply(client: socket.socket, status: int, reason: str) -> None:
        body = reason.encode()
        client.sendall(
            f"HTTP/1.1 {status} Refused\r\nContent-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )


def _pipe(a: socket.socket, b: socket.socket) -> None:
    def copy(source: socket.socket, target: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                target.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (target, source):
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

    other = threading.Thread(target=copy, args=(b, a), daemon=True)
    other.start()
    copy(a, b)
    other.join(IDLE_SECONDS)


class EgressProxy:
    """with EgressProxy({'shop.example.com'}) as proxy: launch(proxy={'server': proxy.url})"""

    def __init__(self, scope: Iterable[str], *, allow_loopback: bool = False):
        self.log = EgressLog()
        self._server = _Server({h.lower() for h in scope}, allow_loopback, self.log)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> "EgressProxy":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()
