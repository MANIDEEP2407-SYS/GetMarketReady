"""A tiny shop served on 127.0.0.1, with one deliberately broken flow (checkout)."""

import contextlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title></head>
<body><nav><a href="/">Home</a> <a href="/login">Sign in</a> <a href="/products">Products</a>
<a href="/checkout">Checkout</a></nav><main>{body}</main></body></html>"""

HOME = """<h1>Corner Shop</h1><p>Fresh tea, delivered.</p>
<img alt="" src="http://localhost:{port}/beacon" width="1" height="1">"""

LOGIN = """<h1>Sign in</h1>
<form method="post" action="/session">
  <label>Email <input name="email" type="email"></label>
  <label>Password <input name="password" type="password"></label>
  <button type="submit">Sign in</button>
</form>"""

PRODUCTS = """<h1>Products</h1><p id="cart">Cart (0)</p>
<button type="button" onclick="add()">Add Tea to cart</button>
<script>
let count = 0;
function add() { count += 1; document.getElementById('cart').textContent = `Cart (${count})`; }
</script>"""

CHECKOUT = """<h1>Checkout</h1><p id="status"></p>
<button type="button" onclick="placeOrder()">Place order</button>
<script>
async function placeOrder() {
  const response = await fetch('/api/orders', {method: 'POST'});
  document.getElementById('status').textContent =
    response.ok ? 'Order confirmed' : 'Something went wrong';
}
</script>"""

SIGN_IN = """# Sign in with the test account
go to /login
fill "Email" with "tester@example.com"
fill "Password" with "not-a-real-password"
click "Sign in"
expect text "Welcome back"
expect url contains "/account"
"""
ADD_TO_CART = """go to /products
click "Add Tea to cart"
expect text "Cart (1)"
"""
CHECKOUT_FLOW = """go to /checkout
click "Place order"
expect text "Order confirmed"
"""
READ_ONLY = """go to /
expect title contains "Corner Shop"
click link "Products"
expect text "Add Tea to cart"
"""


@contextlib.contextmanager
def shop(*, checkout_works: bool = False, token: str | None = "t0ken"):
    """Yields (server, base_url). server.requests lists (method, path) in order."""
    requests: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "shop", ""

        def log_message(self, *args):
            pass

        def _send(self, status, body=b"", headers=None):
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _page(self, title, body):
            html = PAGE.format(title=title, body=body).encode()
            self._send(200, html, {"Content-Type": "text/html; charset=utf-8"})

        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(("GET", path))
            port = self.server.server_address[1]
            if path == "/.well-known/vibe-audit.txt" and token:
                body = f"vibe-audit-verification={token}\n".encode()
                self._send(200, body, {"Content-Type": "text/plain"})
            elif path == "/":
                self._page("Corner Shop", HOME.format(port=port))
            elif path == "/login":
                self._page("Sign in", LOGIN)
            elif path == "/account":
                if "session=tester" in (self.headers.get("Cookie") or ""):
                    self._page("Account", "<h1>Welcome back, tester</h1>")
                else:
                    self._send(303, headers={"Location": "/login"})
            elif path == "/products":
                self._page("Products", PRODUCTS)
            elif path == "/checkout":
                self._page("Checkout", CHECKOUT)
            elif path == "/favicon.ico":
                self._send(204)
            else:
                self._send(404, b"not found", {"Content-Type": "text/plain"})

        def do_POST(self):
            path = urlsplit(self.path).path
            requests.append(("POST", path))
            length = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(length).decode())
            if path == "/session" and form.get("email"):
                self._send(303, headers={"Location": "/account", "Set-Cookie": "session=tester"})
            elif path == "/api/orders":
                status = 201 if checkout_works else 500
                self._send(status, b"{}", {"Content-Type": "application/json"})
            else:
                self._send(400)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests = requests
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
