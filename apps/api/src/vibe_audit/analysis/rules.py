"""Network findings the static map can support, with their fixed wording and confidence."""

from dataclasses import dataclass

from vibe_audit.contracts import Severity, Verification


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: Severity
    verification: Verification
    confidence: float
    description: str
    impact: str
    recommendation: str


RULES = {
    r.id: r
    for r in [
        Rule(
            "NET-CORS-REFLECT",
            "CORS accepts any origin with credentials",
            Severity.HIGH,
            Verification.VERIFIED,
            0.7,
            "The source configures CORS to accept requests from any origin while allowing "
            "credentials. This was found in the code; it was not observed on a running server.",
            "If the API authenticates with cookies, any website a signed-in user visits can read "
            "that user's data from the API.",
            "List the exact origins that may call the API, or turn off credentials for public "
            "endpoints.",
        ),
        Rule(
            "NET-CORS-WILDCARD",
            "CORS allows every origin",
            Severity.LOW,
            Verification.VERIFIED,
            0.8,
            "The source configures CORS with a wildcard origin. This was found in the code; it was "
            "not observed on a running server.",
            "Any website can call these endpoints from a browser. That is fine for public data "
            "and a risk for anything else.",
            "Confirm these endpoints serve only public data, or list the allowed origins.",
        ),
        Rule(
            "NET-PLAINTEXT-HTTP",
            "Outbound call over unencrypted HTTP",
            Severity.MEDIUM,
            Verification.VERIFIED,
            0.9,
            "The code calls an external host with an http:// URL.",
            "Data sent to or received from this service can be read or changed in transit.",
            "Use https:// for this host. If the service does not support HTTPS, treat what it "
            "returns as untrusted.",
        ),
        Rule(
            "NET-UNMATCHED-CALL",
            "Client calls an endpoint that was not found",
            Severity.LOW,
            Verification.HYPOTHESIS,
            0.4,
            "The client calls a relative path, but no route in the submitted source serves it "
            "with that method. It may be served by a backend that was not submitted, by a router "
            "prefix the extractor does not resolve, or not at all.",
            "If nothing serves this path, the feature that depends on it fails.",
            "Check that a route serves this path and method, or submit the backend's source.",
        ),
    ]
}
