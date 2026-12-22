"""The verdict on a change: may it be merged, as far as the evidence goes?

- **fail**: a *verified* finding at or above the threshold is new, or worse than on the base
  branch. Hypotheses and a language model's opinions are listed but never block.
- **inconclusive**: nothing blocks, but the comparison could not be made: no audit of the base
  branch, an audit that did not finish, or checks and files that were not the same in both.
- **pass**: both audits looked at the same things and found nothing that blocks.
- **recorded**: the run had no base branch. It becomes the baseline of its own branch.
"""

from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_audit.audits.comparison import compare
from vibe_audit.audits.models import Audit, EvidenceRecord, FindingEvidence, FindingRecord
from vibe_audit.ci.models import CiRun
from vibe_audit.improvements.outcomes import model_only

SEVERITIES = ["low", "medium", "high", "critical"]


def _rank(severity: str) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else -1


def _places(db: Session, finding_id: UUID) -> Counter[str]:
    """Where a finding was seen, by the text of each line, since line numbers move."""
    rows = db.scalars(
        select(EvidenceRecord.locations)
        .join(FindingEvidence, FindingEvidence.evidence_id == EvidenceRecord.id)
        .where(FindingEvidence.finding_id == finding_id, FindingEvidence.relation == "supports")
    )
    return Counter(
        " ".join(str(loc.get("excerpt") or "").split()) for locations in rows for loc in locations
    )


def _worse(db: Session, old: FindingRecord, new: FindingRecord) -> str | None:
    """A finding is identified by its rule and file, so one that was already there can hide a
    second case. Compare what it rests on too."""
    if _rank(new.severity) > _rank(old.severity):
        return f"more severe than on the base branch (was {old.severity})"
    if new.verification == "verified" != old.verification:
        return "now confirmed; on the base branch it was not"
    if _places(db, new.id) - _places(db, old.id):
        return "on a line that is new or changed; the base branch has it elsewhere in this file"
    return None


def _show(f: FindingRecord, why: str) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "title": f.title,
        "severity": f.severity,
        "verification": f.verification,
        "agent": f.agent,
        "subject": f.subject,
        "why": why,
    }


def verdict(db: Session, run: CiRun, audit: Audit, threshold: str) -> dict[str, Any]:
    out: dict[str, Any] = {"verdict": None, "reasons": [], "blocking": [], "other_new": []}
    if audit.state in ("queued", "running"):
        return out
    if audit.state != "complete":
        detail = f": {audit.error}" if audit.error else ""
        return out | {
            "verdict": "inconclusive",
            "reasons": [f"The audit did not finish ({audit.state}){detail}"],
        }
    if run.base_branch is None:
        return out | {"verdict": "recorded"}
    baseline = db.get(Audit, run.baseline_audit_id) if run.baseline_audit_id else None
    if baseline is None:
        return out | {
            "verdict": "inconclusive",
            "reasons": [
                f"There is no finished audit of {run.base_branch} to compare with. Run the gate "
                "on that branch once."
            ],
        }

    difference = compare(db, baseline, audit)
    found = {
        a.id: {
            f.fingerprint: f
            for f in db.scalars(select(FindingRecord).where(FindingRecord.audit_id == a.id))
        }
        for a in (baseline, audit)
    }
    old, new = found[baseline.id], found[audit.id]
    by_id = {str(f.id): f for f in new.values()}
    changes = [(by_id[f["id"]], "new in this change") for f in difference["new"]]
    changes = [(f, why) for f, why in changes if f.verification != "refuted"]
    changes += [
        (f, why)
        for key, f in new.items()
        if key in old and f.verification != "refuted" and (why := _worse(db, old[key], f))
    ]

    opinions = model_only(db, [f.id for f, _ in changes]) if changes else set()
    for f, why in sorted(changes, key=lambda c: (-_rank(c[0].severity), c[0].title)):
        blocks = (
            f.verification == "verified"
            and f.id not in opinions
            and _rank(f.severity) >= _rank(threshold)
        )
        out["blocking" if blocks else "other_new"].append(_show(f, why))

    for change in difference["coverage_changes"]:
        unread = change["unread_after"] + change["unread_before"]
        what = (
            f"files that could not be read: {', '.join(unread[:5])}"
            if unread
            else "different checks ran"
        )
        out["reasons"].append(
            f"The {change['agent']} results cannot be compared with {run.base_branch}: {what}."
        )
        out["other_new"] += [
            _show(by_id[f["id"]], "not comparable, so it may not be new")
            for f in change["findings_only_after"]
        ]
    out["verdict"] = "fail" if out["blocking"] else "inconclusive" if out["reasons"] else "pass"
    return out
