"""Functional findings and their fixed wording. Every one comes from a journey that ran."""

from vibe_audit.analysis.rules import Rule
from vibe_audit.contracts import Severity, Verification

V = Verification.VERIFIED

FUNCTIONAL_RULES = {
    r.id: r
    for r in [
        Rule(
            "FUNC-JOURNEY-FAILED",
            "Journey failed",
            Severity.MEDIUM,
            V,
            0.95,
            "A journey was run in a browser against the live application and one of its steps "
            "did not behave as written. The trace shows every step, the page and the network "
            "requests at the moment it failed.",
            "Users following this path cannot complete it.",
            "Open the trace, reproduce the failing step, fix it, and run the audit again. If the "
            "journey itself is wrong (the page changed on purpose), edit the journey instead.",
        ),
        Rule(
            "FUNC-PAGE-UNAVAILABLE",
            "Submitted page does not load",
            Severity.HIGH,
            V,
            0.95,
            "The submitted URL was opened in a browser and returned an error status.",
            "Anyone arriving at this address sees an error instead of the application.",
            "Check the deployment and the route for this address.",
        ),
        Rule(
            "FUNC-SCRIPT-ERROR",
            "Uncaught JavaScript errors",
            Severity.LOW,
            V,
            0.9,
            "The browser reported uncaught exceptions while journeys ran on this host.",
            "Parts of the page may silently stop working after an error.",
            "Reproduce with the trace, fix the error, and add error reporting so new ones are "
            "noticed.",
        ),
    ]
}
