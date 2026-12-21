"""A site on 127.0.0.1 with one page full of known product problems and one clean page."""

import contextlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

# No viewport tag, an image without alt text, an unlabelled field, a box wider than a phone,
# and a large image that arrives late (so its Largest Contentful Paint is slow).
POOR = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Deals</title></head>
<body><h1>Deals</h1>
<div style="width:1200px">Today's offers, laid out for a wide screen only.</div>
<img src="/logo.png" width="40" height="40">
<form><input name="q"><button type="submit">Search</button></form>
<img src="/slow.svg" alt="A big banner" width="900" height="500">
</body></html>"""

CLEAN = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Help</title></head>
<body><main><h1>Help</h1><p>Answers to common questions.</p>
<form><label>Question <input name="q"></label><button type="submit">Ask</button></form>
</main></body></html>"""

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478"
    "da63f8cfc0f01f0005000201a2fe5ea20000000049454e44ae426082"
)
SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="500">
<rect width="900" height="500" fill="#456"/></svg>"""


@contextlib.contextmanager
def product_site(*, token: str = "t0ken", slow_ms: int = 600):
    """Yields (server, base_url). server.requests lists (method, path) in order."""
    requests: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(("GET", path))
            if path == "/.well-known/vibe-audit.txt":
                self._send(200, f"vibe-audit-verification={token}\n".encode(), "text/plain")
            elif path == "/":
                self._send(200, POOR.encode(), "text/html; charset=utf-8")
            elif path == "/help":
                self._send(200, CLEAN.encode(), "text/html; charset=utf-8")
            elif path == "/logo.png":
                self._send(200, PNG, "image/png")
            elif path == "/slow.svg":
                time.sleep(slow_ms / 1000)
                self._send(200, SVG, "image/svg+xml")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            requests.append(("POST", urlsplit(self.path).path))
            self._send(405, b"", "text/plain")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests = requests
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
