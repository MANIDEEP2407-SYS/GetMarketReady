"""Product findings and their fixed wording.

Measured findings (accessibility rules, layout, timing) are VERIFIED: the browser observed them.
Heuristic findings come from a language model's review of what the pages show. They are
opinions: always HYPOTHESIS, at most 0.6 confidence, and labelled as such wherever they appear.
"""

from vibe_audit.analysis.rules import Rule
from vibe_audit.contracts import Severity, Verification

V, H = Verification.VERIFIED, Verification.HYPOTHESIS

# axe-core impact -> severity. Automated accessibility failures block some users outright.
A11Y_SEVERITY = {
    "critical": Severity.HIGH,
    "serious": Severity.MEDIUM,
    "moderate": Severity.LOW,
    "minor": Severity.INFORMATIONAL,
}

PRODUCT_RULES = {
    r.id: r
    for r in [
        Rule(
            "PROD-A11Y",
            "Accessibility rule failed",
            Severity.MEDIUM,
            V,
            0.9,
            "An automated accessibility rule (axe-core) failed on the measured pages. Automated "
            "rules cover only part of WCAG: passing them is not a conformance claim, and keyboard "
            "and screen reader use still need a person to check.",
            "Some people cannot perceive or operate this part of the page.",
            "Fix each listed element; the rule's help page explains how.",
        ),
        Rule(
            "PROD-MOBILE-OVERFLOW",
            "Page scrolls sideways on a phone",
            Severity.MEDIUM,
            V,
            0.9,
            "At a 375 px wide phone viewport the page was wider than the screen.",
            "People on phones have to scroll sideways to read or reach parts of the page.",
            "Find the element wider than the screen (often a fixed width, a table or a long "
            "word) and let it shrink or wrap.",
        ),
        Rule(
            "PROD-NO-VIEWPORT",
            "No mobile viewport setting",
            Severity.LOW,
            V,
            0.95,
            'The page has no <meta name="viewport"> tag, so phones render it at desktop width '
            "and shrink it.",
            "Text is tiny on phones until people zoom in.",
            'Add <meta name="viewport" content="width=device-width, initial-scale=1">.',
        ),
        Rule(
            "PROD-SLOW-LCP",
            "Main content appears slowly",
            Severity.LOW,
            V,
            0.7,
            "The largest element took longer than the 'poor' threshold of Core Web Vitals to "
            "appear. This is one load measured from the audit worker, not data from real users.",
            "People wait, and some leave, before the page shows its main content.",
            "Check the slowest requests in the trace: large images, slow server responses and "
            "render-blocking scripts are the usual causes.",
        ),
        Rule(
            "PROD-LAYOUT-SHIFT",
            "Content moves while the page loads",
            Severity.LOW,
            V,
            0.7,
            "Cumulative layout shift was above the 'poor' threshold of Core Web Vitals in one "
            "measured load.",
            "People click the wrong thing when content jumps under the pointer.",
            "Reserve space for images, embeds and late content (width and height, or a fixed "
            "container).",
        ),
        Rule(
            "PROD-HEURISTIC",
            "Usability concern (heuristic review)",
            Severity.LOW,
            H,
            0.5,
            "A language model reviewed what the measured pages show (headings, buttons, fields) "
            "against a usability heuristic. This is an opinion, not a measurement.",
            "It may make the product harder to use; check it with real users before acting.",
            "Review the page yourself and decide whether the concern holds.",
        ),
    ]
}
