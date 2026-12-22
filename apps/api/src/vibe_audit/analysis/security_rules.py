"""Security findings and their fixed wording.

Severity and verification are set here, not by a model.

Verification follows the contract: VERIFIED only where the evidence itself establishes the problem
(a credential is in the repository, a header is missing in a captured response, a lockfile pins a
version with a published advisory). Code patterns that may or may not be exploitable stay
HYPOTHESIS, at 0.6 confidence or less, and must never block anything on their own.
"""

from vibe_audit.analysis.rules import Rule
from vibe_audit.contracts import Severity, Verification

V, H = Verification.VERIFIED, Verification.HYPOTHESIS

_STATIC = "Found by reading the source; the running application was not tested for it."

SECURITY_RULES = {
    r.id: r
    for r in [
        # --- source code -----------------------------------------------------------------------
        Rule(
            "SEC-SECRET-TOKEN",
            "Credential committed in source code",
            Severity.HIGH,
            V,
            0.9,
            "A value with the exact shape of a real access key or token is written in the "
            "source. The value itself is not stored by this audit.",
            "Anyone who can read the repository, or any copy of it, can use this credential.",
            "Revoke the credential with its provider now, then load it from an environment "
            "variable or a secret manager. Removing it from the code does not remove it from git "
            "history.",
        ),
        Rule(
            "SEC-SECRET-ASSIGNMENT",
            "Possible hard-coded password or key",
            Severity.MEDIUM,
            H,
            0.5,
            "A variable whose name suggests a secret is assigned a literal value. It may be a "
            "placeholder or test value. " + _STATIC,
            "If it is a real secret, anyone with the source can use it.",
            "If the value is real, revoke it and load it from the environment instead.",
        ),
        Rule(
            "SEC-CREDENTIAL-FILE",
            "Credential file committed to the repository",
            Severity.HIGH,
            V,
            0.95,
            "A file that normally holds credentials (such as .env or a private key) is part of "
            "the submitted source. Its contents were not read.",
            "Whatever it contains is available to anyone with access to the repository.",
            "Remove the file, add it to .gitignore, and rotate every credential it held.",
        ),
        Rule(
            "SEC-SQL-INJECTION",
            "SQL built from variables",
            Severity.HIGH,
            H,
            0.5,
            "A database query is assembled with string formatting or concatenation instead of "
            "parameters. Whether user input reaches it was not traced. " + _STATIC,
            "If user input reaches this query, an attacker may read or change any data the "
            "database account can reach.",
            "Pass values as query parameters (placeholders) instead of building the SQL text.",
        ),
        Rule(
            "SEC-COMMAND-INJECTION",
            "Shell command built from variables",
            Severity.HIGH,
            H,
            0.5,
            "A shell command is run with text built from variables. Whether user input reaches "
            "it was not traced. " + _STATIC,
            "If user input reaches this command, an attacker may run any program on the server.",
            "Call the program with an argument list and no shell, and validate every argument.",
        ),
        Rule(
            "SEC-CODE-EVAL",
            "Dynamic code evaluation",
            Severity.HIGH,
            H,
            0.45,
            "eval, exec or new Function runs text that is not a fixed string. " + _STATIC,
            "If user input reaches it, an attacker can run arbitrary code in the application.",
            "Replace dynamic evaluation with explicit parsing (for example JSON.parse) or a "
            "lookup table.",
        ),
        Rule(
            "SEC-TLS-VERIFY-OFF",
            "TLS certificate checks turned off",
            Severity.MEDIUM,
            V,
            0.8,
            "The code turns off certificate verification for outgoing connections. " + _STATIC,
            "Anyone on the network path can impersonate the service and read or change the data.",
            "Remove the setting. If a private certificate authority is used, configure it "
            "explicitly instead.",
        ),
        Rule(
            "SEC-JWT-UNVERIFIED",
            "Token signatures not verified",
            Severity.HIGH,
            V,
            0.75,
            "JSON Web Tokens are decoded with signature verification turned off, or the 'none' "
            "algorithm is accepted. " + _STATIC,
            "Anyone can forge a token and act as any user.",
            "Always verify signatures and list the exact algorithms you accept.",
        ),
        Rule(
            "SEC-DEBUG-MODE",
            "Debug mode enabled in code",
            Severity.MEDIUM,
            V,
            0.7,
            "The framework's debug mode is switched on in the source. " + _STATIC,
            "Debug pages can reveal source code and settings, and some allow running code.",
            "Turn debug mode off for any deployed environment, for example from an environment "
            "variable.",
        ),
        Rule(
            "SEC-RAW-HTML",
            "HTML inserted without escaping",
            Severity.MEDIUM,
            H,
            0.4,
            "Markup from a variable is inserted into the page without escaping. " + _STATIC,
            "If the value contains user input, an attacker can run script in other users' "
            "browsers (cross-site scripting).",
            "Render text instead of HTML, or sanitise the HTML with a maintained library first.",
        ),
        Rule(
            "SEC-WEAK-PASSWORD-HASH",
            "Passwords hashed with a fast hash",
            Severity.HIGH,
            H,
            0.5,
            "MD5 or SHA-1 appears to be used on a password. " + _STATIC,
            "Leaked hashes made this way can be cracked quickly.",
            "Use a password hashing function such as Argon2id, scrypt or bcrypt.",
        ),
        # --- dependencies ----------------------------------------------------------------------
        Rule(
            "SEC-VULNERABLE-DEPENDENCY",
            "Dependency with a published vulnerability",
            Severity.MEDIUM,  # replaced by the advisory's own severity
            V,
            0.9,
            "A lockfile or exact pin names a version that a published advisory lists as affected. "
            "Whether the application calls the vulnerable code was not checked.",
            "Depends on the advisory; see the linked identifiers.",
            "Upgrade to a fixed version.",
        ),
        # --- live host (passive) ---------------------------------------------------------------
        Rule(
            "SEC-RT-NO-HTTPS",
            "Site is not available over HTTPS",
            Severity.HIGH,
            V,
            0.95,
            "An HTTPS request to the host failed while plain HTTP answered.",
            "Everything users send, including passwords and session cookies, can be read and "
            "changed in transit.",
            "Serve the site over HTTPS with a valid certificate.",
        ),
        Rule(
            "SEC-RT-TLS-INVALID",
            "TLS certificate is not valid",
            Severity.HIGH,
            V,
            0.95,
            "The certificate presented by the host failed verification.",
            "Browsers warn users away, and users who click through can be intercepted.",
            "Install a valid certificate for this hostname from a trusted authority.",
        ),
        Rule(
            "SEC-RT-CERT-EXPIRING",
            "TLS certificate expires soon",
            Severity.MEDIUM,
            V,
            0.95,
            "The certificate is valid but expires within 14 days.",
            "When it expires, browsers block the site.",
            "Renew the certificate, and automate renewal.",
        ),
        Rule(
            "SEC-RT-HTTP-NO-REDIRECT",
            "Plain HTTP does not redirect to HTTPS",
            Severity.MEDIUM,
            V,
            0.9,
            "A request to http:// was answered without a redirect to https://.",
            "Users who type the address or follow old links use an unencrypted connection.",
            "Redirect every http:// request to the same path on https://.",
        ),
        Rule(
            "SEC-RT-HSTS-MISSING",
            "No HSTS header",
            Severity.LOW,
            V,
            0.9,
            "HTTPS responses do not include Strict-Transport-Security.",
            "A network attacker can downgrade a user's first visit to plain HTTP.",
            "Send Strict-Transport-Security with a max-age of at least six months.",
        ),
        Rule(
            "SEC-RT-CSP-MISSING",
            "No Content Security Policy",
            Severity.LOW,
            V,
            0.85,
            "The HTML page is served without a Content-Security-Policy header.",
            "If a cross-site scripting flaw exists, nothing limits what injected script can do.",
            "Add a Content-Security-Policy, starting with a report-only policy if needed.",
        ),
        Rule(
            "SEC-RT-NOSNIFF-MISSING",
            "No X-Content-Type-Options header",
            Severity.LOW,
            V,
            0.9,
            "Responses do not include X-Content-Type-Options: nosniff.",
            "Browsers may treat uploaded or user-supplied files as script or HTML.",
            "Send X-Content-Type-Options: nosniff on every response.",
        ),
        Rule(
            "SEC-RT-FRAMING-ALLOWED",
            "Page can be framed by other sites",
            Severity.LOW,
            V,
            0.85,
            "The HTML page sends neither X-Frame-Options nor a CSP frame-ancestors directive.",
            "Another site can load the page invisibly and trick users into clicking it "
            "(clickjacking).",
            "Send Content-Security-Policy: frame-ancestors 'self' (or 'none').",
        ),
        Rule(
            "SEC-RT-COOKIE-FLAGS",
            "Cookie set without protective flags",
            Severity.MEDIUM,
            V,
            0.85,
            "A cookie is set without Secure, HttpOnly or SameSite.",
            "Without Secure the cookie can leak over HTTP; without HttpOnly script can read it; "
            "without SameSite it is sent on cross-site requests.",
            "Set Secure, HttpOnly and SameSite=Lax (or Strict) on session cookies.",
        ),
        Rule(
            "SEC-RT-CORS-REFLECT",
            "Live CORS policy trusts any origin with credentials",
            Severity.HIGH,
            V,
            0.9,
            "A request with an unrelated Origin header was answered with that origin in "
            "Access-Control-Allow-Origin and Access-Control-Allow-Credentials: true.",
            "Any website a signed-in user visits can read that user's data from this host.",
            "Allow only the exact origins that need access.",
        ),
        Rule(
            "SEC-RT-EXPOSED-GIT",
            "Git repository data is publicly readable",
            Severity.HIGH,
            V,
            0.95,
            "GET /.git/HEAD returned git metadata. Nothing else was downloaded.",
            "An attacker can usually rebuild the full source code, including its history and any "
            "secrets ever committed.",
            "Block access to /.git on the web server and check that the deploy does not copy it.",
        ),
        Rule(
            "SEC-RT-EXPOSED-ENV",
            "Environment file is publicly readable",
            Severity.CRITICAL,
            V,
            0.95,
            "GET /.env returned what looks like KEY=value settings. Only those lines were "
            "counted; the response was not stored.",
            "Database passwords, API keys and signing secrets in that file are available to "
            "anyone.",
            "Block the file now, then rotate every credential it contains.",
        ),
        Rule(
            "SEC-RT-VERSION-DISCLOSED",
            "Server software version disclosed",
            Severity.INFORMATIONAL,
            V,
            0.9,
            "A response header names server software with its version.",
            "It makes it easier to look up known flaws in that version.",
            "Remove version numbers from Server and X-Powered-By headers.",
        ),
    ]
}
