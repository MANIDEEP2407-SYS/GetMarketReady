"""Compare two audits of one application (Module 10E).

Findings are compared only where both audits looked: for each agent, when the checks that ran
are the same in both audits, and both could read the same source files, a finding that appears
or disappears is a change in the application. Otherwise the difference may come from what was
checked, and it is listed separately as a coverage change. Scores are compared only under the
same rules version.
"""

from collections import Counter
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_audit.audits.models import AgentRun, Audit, FindingRecord

AGENTS = ["network", "security", "functional", "product"]
SOURCE_AGENTS = {"network", "security"}  # the agents that read source code


def not_read(audit: Audit, other: Audit) -> list[str]:
    """Source this audit could not read, leaving out files the other audit could not read either.

    A finding that is absent here may be in one of these, so its absence proves nothing.
    """
    read = (audit.profile or {}).get("sources", [])
    known = {
        path
        for source in (other.profile or {}).get("sources", [])
        for path in source["files"].get("unread", {})
    }
    submitted = Counter(
        e["label"] for e in audit.snapshot or [] if e["kind"] in ("archive", "github")
    )
    missing = submitted - Counter(s["source"] for s in read)
    out = [f"{label} (could not be opened)" for label in missing.elements()]
    for source in read:
        if source["files"].get("stopped_at_limit"):
            out.append(f"{source['source']} (reading stopped at the size limit)")
        out += [
            f"{path} ({reason})"
            for path, reason in source["files"].get("unread", {}).items()
            if path not in known
        ]
    return sorted(out)


def _performed(db: Session, audit: Audit) -> dict[str, set[str] | None]:
    runs = {r.agent: r for r in db.scalars(select(AgentRun).where(AgentRun.audit_id == audit.id))}
    return {
        a: (
            {c["check"] for c in runs[a].coverage if c["performed"]}
            if a in runs and runs[a].state == "complete"
            else None
        )
        for a in AGENTS
    }


def _brief(f: FindingRecord) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "agent": f.agent,
        "rule": f.rule,
        "title": f.title,
        "severity": f.severity,
        "verification": f.verification,
        "subject": f.subject,
    }


def compare(db: Session, before: Audit, after: Audit) -> dict[str, Any]:
    if before.created_at > after.created_at:
        before, after = after, before
    found = {
        audit.id: {
            f.fingerprint: f
            for f in db.scalars(select(FindingRecord).where(FindingRecord.audit_id == audit.id))
        }
        for audit in (before, after)
    }
    old, new = found[before.id], found[after.id]
    checks_before, checks_after = _performed(db, before), _performed(db, after)
    same_rules = (before.scores or {}).get("rules_version") == (after.scores or {}).get(
        "rules_version"
    ) and before.scores is not None

    unread_before, unread_after = not_read(before, after), not_read(after, before)
    appeared, resolved, unchanged, coverage = [], [], 0, []
    for agent in AGENTS:
        a, b = checks_before[agent], checks_after[agent]
        gone = [old[k] for k in old.keys() - new.keys() if old[k].agent == agent]
        came = [new[k] for k in new.keys() - old.keys() if new[k].agent == agent]
        unchanged += sum(1 for k in old.keys() & new.keys() if old[k].agent == agent)
        reads = agent in SOURCE_AGENTS
        same_source = not reads or not (unread_before or unread_after)
        if a is not None and a == b and same_source:
            appeared += came
            resolved += gone
        elif gone or came or a != b or not same_source:
            coverage.append(
                {
                    "agent": agent,
                    "only_before": sorted(a - (b or set())) if a is not None else [],
                    "only_after": sorted(b - (a or set())) if b is not None else [],
                    "unread_before": unread_before if reads else [],
                    "unread_after": unread_after if reads else [],
                    "ran_before": a is not None,
                    "ran_after": b is not None,
                    "findings_only_before": [_brief(f) for f in gone],
                    "findings_only_after": [_brief(f) for f in came],
                }
            )

    def score(audit: Audit, dimension: str | None) -> float | None:
        s = audit.scores or {}
        if dimension is None:
            return (s.get("readiness") or {}).get("value")
        return next(
            (d["value"] for d in s.get("dimensions", []) if d["dimension"] == dimension), None
        )

    def delta(x, y):
        return round(y - x, 1) if same_rules and x is not None and y is not None else None

    return {
        "before": {
            "id": str(before.id),
            "created_at": before.created_at.astimezone(UTC).isoformat(),
        },
        "after": {"id": str(after.id), "created_at": after.created_at.astimezone(UTC).isoformat()},
        "same_rules_version": same_rules,
        "readiness": {
            "before": score(before, None),
            "after": score(after, None),
            "change": delta(score(before, None), score(after, None)),
        },
        "dimensions": [
            {
                "dimension": d,
                "before": score(before, d),
                "after": score(after, d),
                "change": delta(score(before, d), score(after, d)),
            }
            for d in AGENTS
        ],
        "new": [_brief(f) for f in sorted(appeared, key=lambda f: f.title)],
        "resolved": [_brief(f) for f in sorted(resolved, key=lambda f: f.title)],
        "unchanged": unchanged,
        "coverage_changes": coverage,
    }
