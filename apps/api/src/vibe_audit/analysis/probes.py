"""Passive checks of a live host the user authorized and proved control of.

Read-only: GET and HEAD, a fixed short list of paths, rate-limited, bodies capped and discarded
after inspection. No payloads, no form submission, no crawling, no load. Every request goes
through net.guarded, which refuses any other host and any non-public address at connect time.
"""

import re
import socket
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from vibe_audit.net.guarded import (
    BlockedAddress,
    Fetched,
    OutOfScope,
    Prober,
    RequestBudgetSpent,
    _allowed,
)

TOOL = "vibe-audit/passive-probe"
TOOL_VERSION = "1.0"
VERIFY_PATH = "/.well-known/vibe-audit.txt"
PROBE_ORIGIN = "https://cors-check.vibe-audit.invalid"
_VERSION = re.compile(r"\d+\.\d+")
_ENV_LINE = re.compile(rb"^[A-Z][A-Z0-9_]{2,}=", re.M)
SESSIONISH = re.compile(r"sess|auth|token|sid|jwt|login", re.I)


@dataclass
class Observed:
    rule: str
    url: str
    summary: str  # what was seen, with no response bodies


@dataclass
class ProbeResult:
    observed: list[Observed] = field(default_factory=list)
    performed: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    requests: int = 0
    refused: list[str] = field(default_factory=list)


def target_base(url: str, *, allow_loopback: bool) -> str:
    """The origin to test: always HTTPS, except plain-HTTP local fixtures in development."""
    parts = httpx.URL(url)
    scheme = "http" if allow_loopback and parts.scheme == "http" else "https"
    return str(parts.copy_with(scheme=scheme, path="/", query=None, fragment=None))


def token_line(token: str) -> str:
    return f"vibe-audit-verification={token}"


def check_token(prober: Prober, base: str, token: str) -> str | None:
    """None when the token is served; otherwise the reason it was not found."""
    try:
        fetched = prober.get(base.rstrip("/") + VERIFY_PATH)
    except (OutOfScope, BlockedAddress) as exc:
        return str(exc)
    except httpx.TimeoutException:
        return "the host did not answer in time"
    except httpx.ConnectError:
        return "the host could not be reached"
    except httpx.HTTPError as exc:
        return f"the request failed ({type(exc).__name__})"
    if fetched.status != 200:
        return f"{VERIFY_PATH} returned HTTP {fetched.status}"
    lines = fetched.body.decode("utf-8", "replace").splitlines()
    if token_line(token) not in (line.strip() for line in lines):
        return f"{VERIFY_PATH} does not contain the verification line"
    return None


def certificate(host: str, port: int, *, allow_loopback: bool) -> tuple[datetime | None, str]:
    """(expiry, problem). Connects only to an address that passes the same checks as Prober."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return None, "the host name could not be resolved"
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(_allowed(a, allow_loopback) for a in addresses):
        return None, "the host resolves to a non-public address"
    address = addresses[0]
    context = ssl.create_default_context()
    try:
        with (
            socket.create_connection((address, port), timeout=10) as raw,
            context.wrap_socket(raw, server_hostname=host) as tls,
        ):
            cert = tls.getpeercert()
    except ssl.SSLCertVerificationError as exc:
        return None, f"verification failed: {exc.verify_message}"
    except (OSError, ssl.SSLError) as exc:
        return None, f"no TLS connection ({type(exc).__name__})"
    expires = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=UTC)
    return expires, ""


def _missing_cookie_flags(cookie: str) -> list[str]:
    parts = [p.strip().lower() for p in cookie.split(";")]
    attributes = {p.split("=", 1)[0] for p in parts[1:]}
    missing = [flag for flag in ("secure", "httponly", "samesite") if flag not in attributes]
    name = parts[0].split("=", 1)[0]
    if "httponly" in missing and not SESSIONISH.search(name):
        missing.remove("httponly")  # script access is normal for non-session cookies
    return missing


def run(prober: Prober, url: str, *, allow_loopback: bool) -> ProbeResult:
    result = ProbeResult()
    target = httpx.URL(url)
    host = target.host
    port = target.port
    https_base = str(target.copy_with(scheme="https", path="/", query=None, fragment=None))
    http_base = str(target.copy_with(scheme="http", path="/", query=None, fragment=None))
    if allow_loopback and target.scheme == "http":
        # Local fixtures speak plain HTTP; TLS checks cannot apply to them.
        base, tls_checked = http_base, False
        for check in ("HTTPS availability", "TLS certificate", "HTTP to HTTPS redirect", "HSTS"):
            result.skipped[check] = "Local test target served over HTTP."
    else:
        base, tls_checked = https_base, True

    def fetch(address: str, **kwargs) -> Fetched | None:
        try:
            return prober.get(address, **kwargs)
        except (OutOfScope, BlockedAddress) as exc:
            result.refused.append(str(exc))
        except RequestBudgetSpent:
            result.skipped.setdefault("Remaining checks", "The request budget was used up.")
        except httpx.HTTPError:
            return None
        return None

    home = fetch(base)
    if tls_checked:
        if home is None:
            plain = fetch(http_base)
            if plain is not None:
                result.observed.append(
                    Observed(
                        "SEC-RT-NO-HTTPS",
                        https_base,
                        f"HTTPS failed; HTTP answered {plain.status}.",
                    )
                )
                home, base = plain, http_base
            result.performed.append("HTTPS availability")
        else:
            result.performed.append("HTTPS availability")
            expires, problem = certificate(host, port or 443, allow_loopback=allow_loopback)
            if problem.startswith("verification failed"):
                result.observed.append(Observed("SEC-RT-TLS-INVALID", https_base, problem))
            elif expires and (expires - datetime.now(UTC)).days < 14:
                result.observed.append(
                    Observed("SEC-RT-CERT-EXPIRING", https_base, f"Expires {expires:%Y-%m-%d}.")
                )
            result.performed.append("TLS certificate")
            plain = fetch(http_base)
            if plain is not None:
                location = plain.header("location") or ""
                if not (300 <= plain.status < 400 and location.startswith("https://")):
                    result.observed.append(
                        Observed(
                            "SEC-RT-HTTP-NO-REDIRECT",
                            http_base,
                            f"http:// answered {plain.status} without redirecting to https://.",
                        )
                    )
                result.performed.append("HTTP to HTTPS redirect")
            if not home.header("strict-transport-security"):
                result.observed.append(
                    Observed("SEC-RT-HSTS-MISSING", base, "No Strict-Transport-Security header.")
                )
            result.performed.append("HSTS")
    if home is None:
        result.skipped["Response headers, cookies and CORS"] = "The site did not answer."
        result.requests = prober.sent
        return result

    # A redirect from the home page to another host is reported, never followed.
    location = home.header("location") or ""
    if 300 <= home.status < 400 and location:
        next_host = httpx.URL(home.url).join(location).host
        if next_host.lower() != host.lower():
            result.refused.append(f"{next_host}: redirect target is out of scope; not followed")

    content_type = (home.header("content-type") or "").lower()
    csp = home.header("content-security-policy") or ""
    if "text/html" in content_type:
        if not csp:
            result.observed.append(
                Observed("SEC-RT-CSP-MISSING", base, "No Content-Security-Policy.")
            )
        if not home.header("x-frame-options") and "frame-ancestors" not in csp:
            result.observed.append(
                Observed("SEC-RT-FRAMING-ALLOWED", base, "No X-Frame-Options or frame-ancestors.")
            )
    if (home.header("x-content-type-options") or "").lower() != "nosniff":
        result.observed.append(
            Observed("SEC-RT-NOSNIFF-MISSING", base, "No X-Content-Type-Options: nosniff.")
        )
    result.performed.append("Security headers on the home page")

    for cookie in home.set_cookies():
        missing = _missing_cookie_flags(cookie)
        if not tls_checked and "secure" in missing:
            missing.remove("secure")
        if missing:
            name = cookie.split("=", 1)[0].strip()
            result.observed.append(
                Observed(
                    "SEC-RT-COOKIE-FLAGS", base, f"Cookie '{name}' lacks {', '.join(missing)}."
                )
            )
    result.performed.append("Cookie flags")

    for header in ("server", "x-powered-by"):
        value = home.header(header) or ""
        if _VERSION.search(value):
            result.observed.append(
                Observed("SEC-RT-VERSION-DISCLOSED", base, f"{header.title()}: {value[:80]}")
            )

    cors = fetch(base, headers={"Origin": PROBE_ORIGIN})
    if cors is not None:
        allowed = cors.header("access-control-allow-origin") or ""
        credentials = (cors.header("access-control-allow-credentials") or "").lower() == "true"
        if allowed == PROBE_ORIGIN and credentials:
            result.observed.append(
                Observed(
                    "SEC-RT-CORS-REFLECT",
                    base,
                    f"Origin {PROBE_ORIGIN} was echoed with credentials allowed.",
                )
            )
        result.performed.append("CORS with an unrelated origin")

    git = fetch(base.rstrip("/") + "/.git/HEAD")
    if git is not None:
        if git.status == 200 and git.body.lstrip().startswith(b"ref: refs/"):
            result.observed.append(
                Observed(
                    "SEC-RT-EXPOSED-GIT", base.rstrip("/") + "/.git/HEAD", "Returned git HEAD."
                )
            )
        result.performed.append("Exposed /.git")
    env = fetch(base.rstrip("/") + "/.env")
    if env is not None:
        # Only the number of KEY=value lines is used; the body itself is never stored.
        looks_like_env = env.status == 200 and len(_ENV_LINE.findall(env.body)) >= 2
        if looks_like_env and "text/html" not in (env.header("content-type") or ""):
            result.observed.append(
                Observed(
                    "SEC-RT-EXPOSED-ENV",
                    base.rstrip("/") + "/.env",
                    "Returned KEY=value lines (content not stored).",
                )
            )
        result.performed.append("Exposed /.env")
    result.requests = prober.sent
    return result
