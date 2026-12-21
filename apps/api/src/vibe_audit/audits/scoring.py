"""Scores and priorities. Pure functions over findings and coverage; the rules are versioned.

The rules (docs/orchestration.md, "Scoring"):
- A dimension starts at 100. Each verified finding deducts by severity, with diminishing
  returns for repeats of the same rule. Hypotheses, disputed and refuted findings deduct nothing.
- A dimension's coverage is the share of its agent's listed checks that ran. Below 40%, or when
  the agent did not complete, the dimension has no score and says why.
- Readiness is the weighted mean of the scored dimensions, then capped: any verified critical
  caps it at 39, any verified high security finding at 69. A missing dimension makes it
  provisional. So a strong score in one dimension cannot hide a critical problem in another.
"""

from dataclasses import dataclass
from typing import Any

from vibe_audit.contracts import (
    AgentId,
    Deduction,
    DimensionScore,
    Readiness,
    Severity,
    Verification,
)

RULES_VERSION = "s1"
MIN_COVERAGE = 0.4
POINTS = {Severity.CRITICAL: 40, Severity.HIGH: 20, Severity.MEDIUM: 8, Severity.LOW: 2}
REPEAT_FACTOR = 0.5  # the second finding of a rule counts half, the third a quarter...
WEIGHTS = {AgentId.SECURITY: 35, AgentId.FUNCTIONAL: 30, AgentId.PRODUCT: 20, AgentId.NETWORK: 15}
CRITICAL_CAP, SECURITY_HIGH_CAP = 39, 69
JOURNEY_FAILED = "FUNC-JOURNEY-FAILED"
NAMES = {
    AgentId.NETWORK: "Network",
    AgentId.SECURITY: "Security",
    AgentId.FUNCTIONAL: "Functional",
    AgentId.PRODUCT: "Product",
}

# Priority = impact x likelihood x confidence / effort. Effort is a property of the fix.
IMPACT = {
    Severity.CRITICAL: 5,
    Severity.HIGH: 4,
    Severity.MEDIUM: 3,
    Severity.LOW: 2,
    Severity.INFORMATIONAL: 1,
}
LIKELIHOOD = {
    Verification.VERIFIED: 1.0,
    Verification.HYPOTHESIS: 0.5,
    Verification.DISPUTED: 0.25,
    Verification.REFUTED: 0.0,
}
EFFORT = {"small": 1.0, "medium": 1.5, "large": 2.5}
SMALL_FIXES = {
    "SEC-RT-CSP-MISSING",
    "SEC-RT-NOSNIFF-MISSING",
    "SEC-RT-FRAMING-ALLOWED",
    "SEC-RT-HSTS-MISSING",
    "SEC-RT-VERSION-DISCLOSED",
    "SEC-RT-COOKIE-FLAGS",
    "SEC-RT-EXPOSED-ENV",
    "SEC-RT-EXPOSED-GIT",
    "SEC-RT-HTTP-NO-REDIRECT",
    "SEC-DEBUG-MODE",
    "SEC-TLS-VERIFY-OFF",
    "SEC-VULNERABLE-DEPENDENCY",
    "SEC-CREDENTIAL-FILE",
    "NET-CORS-WILDCARD",
    "NET-CORS-REFLECT",
    "PROD-NO-VIEWPORT",
}
LARGE_FIXES = {"PROD-SLOW-LCP", "SEC-RT-NO-HTTPS", "NET-UNMATCHED-CALL"}


@dataclass(frozen=True)
class Scored:
    """What scoring needs from a finding."""

    id: Any
    agent: str
    rule: str
    severity: str
    verification: str
    confidence: float


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def coverage_of(items: list[dict]) -> float:
    return round(sum(1 for c in items if c["performed"]) / len(items), 2) if items else 0.0


def dimension(
    agent: AgentId, run: dict | None, findings: list[Scored], journeys_run: int = 0
) -> DimensionScore:
    """run: {'state': ..., 'coverage': [...]} or None when the agent did not run.

    A failed journey is a broken feature, not one misconfiguration seen again: each one deducts
    its share of the journeys that ran, so a dimension where every journey failed scores 0."""
    if run is None or run["state"] != "complete":
        state = "did not run" if run is None else f"ended as {run['state']}"
        return DimensionScore(
            dimension=agent,
            rules_version=RULES_VERSION,
            coverage=0,
            value=None,
            withheld_reason=f"The {NAMES[agent]} agent {state}.",
        )
    coverage = coverage_of(run["coverage"])
    if coverage < MIN_COVERAGE:
        return DimensionScore(
            dimension=agent,
            rules_version=RULES_VERSION,
            coverage=coverage,
            value=None,
            withheld_reason=f"Only {round(coverage * 100)}% of the {NAMES[agent]} agent's checks "
            f"ran; a score needs at least {round(MIN_COVERAGE * 100)}%.",
        )
    counted = sorted(
        (
            f
            for f in findings
            if f.agent == agent
            and f.verification == Verification.VERIFIED
            and Severity(f.severity) in POINTS
        ),
        key=lambda f: (list(Severity).index(Severity(f.severity)), str(f.id)),
    )
    seen: dict[str, int] = {}
    deductions = []
    failed_journeys = sum(1 for f in counted if f.rule == JOURNEY_FAILED)
    for f in counted:
        if f.rule == JOURNEY_FAILED:
            share = max(journeys_run, failed_journeys)
            points = round(100 / share, 2)
            reason = f"failed journey, one of {share} that ran"
            deductions.append(Deduction(finding_id=f.id, points=points, reason=reason))
            continue
        repeat = seen.get(f.rule, 0)
        seen[f.rule] = repeat + 1
        points = round(POINTS[Severity(f.severity)] * REPEAT_FACTOR**repeat, 2)
        reason = f"{f.severity} {f.rule}" + (f", repeat {repeat + 1} of the rule" if repeat else "")
        deductions.append(Deduction(finding_id=f.id, points=points, reason=reason))
    value = round(max(0.0, 100 - sum(d.points for d in deductions)), 1)
    return DimensionScore(
        dimension=agent,
        rules_version=RULES_VERSION,
        coverage=coverage,
        value=value,
        deductions=deductions,
    )


def readiness(scores: list[DimensionScore], findings: list[Scored]) -> Readiness:
    scored = [s for s in scores if s.value is not None]
    missing = [NAMES[s.dimension] for s in scores if s.value is None]
    if not scored:
        return Readiness(
            rules_version=RULES_VERSION,
            value=None,
            withheld_reason="No dimension had enough coverage to be scored.",
            provisional=True,
        )
    total = sum(WEIGHTS[s.dimension] for s in scored)
    value = round(sum(s.value * WEIGHTS[s.dimension] for s in scored) / total, 1)
    verified = [f for f in findings if f.verification == Verification.VERIFIED]
    # Every gate that applies is listed, whether or not it lowered the number this time.
    caps = []
    if any(f.severity == Severity.CRITICAL for f in verified):
        value = min(value, float(CRITICAL_CAP))
        caps.append(f"A verified critical finding caps readiness at {CRITICAL_CAP}.")
    if any(f.agent == AgentId.SECURITY and f.severity == Severity.HIGH for f in verified):
        value = min(value, float(SECURITY_HIGH_CAP))
        caps.append(f"A verified high security finding caps readiness at {SECURITY_HIGH_CAP}.")
    return Readiness(
        rules_version=RULES_VERSION,
        value=value,
        provisional=bool(missing),
        caps=caps,
        withheld_reason=(
            f"Provisional: {_names(missing)} {'has' if len(missing) == 1 else 'have'} no score, "
            f"so this number covers {_names([NAMES[s.dimension] for s in scored])} only."
            if missing
            else None
        ),
    )


def effort(rule: str) -> str:
    if rule in SMALL_FIXES:
        return "small"
    if rule in LARGE_FIXES:
        return "large"
    return "medium"


def priority(f: Scored) -> dict:
    impact = IMPACT[Severity(f.severity)]
    likelihood = LIKELIHOOD[Verification(f.verification)]
    size = effort(f.rule)
    value = round(impact * likelihood * f.confidence / EFFORT[size], 2)
    return {
        "impact": impact,
        "likelihood": likelihood,
        "confidence": f.confidence,
        "effort": size,
        "value": value,
    }


def order_key(f: Scored) -> tuple:
    """Confirmed findings first, confirmed criticals at the very top, then by priority. An
    unconfirmed finding never outranks a confirmed one."""
    verified = f.verification == Verification.VERIFIED
    return (not verified, f.severity != Severity.CRITICAL, -priority(f)["value"], str(f.id))
