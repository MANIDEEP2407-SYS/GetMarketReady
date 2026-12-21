"""Decide what the follow-up audit showed for each chosen finding.

The decision uses stored findings and the agents' coverage only; no model takes part.

- **not resolved**: the follow-up found the same finding (same fingerprint), or the same rule now
  matches somewhere the baseline did not (the problem moved).
- **regressed**: the follow-up found it, and it is worse: higher severity, or a stronger standing
  (for example a hypothesis that is now confirmed).
- **resolved**: the follow-up did not find it, and the same agent completed and performed every
  kind of check that the baseline's run performed, on source it could read. Counts in check names
  are ignored, so "Test code (3 files)" and "Test code (4 files)" are the same kind of check.
- **not checked**: the follow-up's agent did not complete, skipped a check the baseline ran, or (for
  a finding in the source) could not read a file, so absence proves nothing.
"""

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_audit.audits.comparison import AGENTS, SOURCE_AGENTS, not_read
from vibe_audit.audits.models import AgentRun, Audit, EvidenceRecord, FindingEvidence, FindingRecord
from vibe_audit.improvements.models import CycleFinding, ImprovementCycle

SEVERITY = ["informational", "low", "medium", "high", "critical"]
STANDING = ["refuted", "disputed", "hypothesis", "verified"]
# How chosen findings are listed: what still needs work first.
OUTCOME_ORDER = {"regressed": 0, "not_resolved": 1, "not_checked": 2, "resolved": 3}


def kind(check: str) -> str:
    return re.sub(r"\d+", "#", check).strip()


def performed(db: Session, audit: Audit) -> dict[str, tuple[UUID, set[str]]]:
    """For each agent that completed: its run and the kinds of check it performed."""
    runs = db.scalars(
        select(AgentRun).where(AgentRun.audit_id == audit.id, AgentRun.state == "complete")
    )
    return {
        r.agent: (r.id, {kind(c["check"]) for c in r.coverage if c["performed"]})
        for r in runs
        if r.agent in AGENTS
    }


def _methods(db: Session, finding_ids: list[UUID]) -> dict[UUID, set[str]]:
    """How the evidence that supports each finding was obtained."""
    methods: dict[UUID, set[str]] = {i: set() for i in finding_ids}
    rows = db.execute(
        select(FindingEvidence.finding_id, EvidenceRecord.method)
        .join(EvidenceRecord, EvidenceRecord.id == FindingEvidence.evidence_id)
        .where(FindingEvidence.finding_id.in_(finding_ids), FindingEvidence.relation == "supports")
    )
    for finding_id, method in rows:
        methods[finding_id].add(method)
    return methods


def model_only(db: Session, finding_ids: list[UUID]) -> set[UUID]:
    """Findings that rest only on a language model's opinion. A re-audit cannot check those."""
    return {i for i, m in _methods(db, finding_ids).items() if m and m <= {"model_inference"}}


def _evidence(db: Session, finding_ids: list[UUID]) -> dict[UUID, list[str]]:
    out: dict[UUID, list[str]] = {i: [] for i in finding_ids}
    rows = db.execute(
        select(FindingEvidence.finding_id, FindingEvidence.evidence_id)
        .where(FindingEvidence.finding_id.in_(finding_ids), FindingEvidence.relation == "supports")
        .order_by(FindingEvidence.evidence_id)
    )
    for finding_id, evidence_id in rows:
        out[finding_id].append(str(evidence_id))
    return out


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


def decide(db: Session, cycle: ImprovementCycle) -> None:
    """Write each chosen finding's outcome and the cycle's other changes. Commits nothing."""
    baseline = db.get(Audit, cycle.baseline_audit_id)
    followup = db.get(Audit, cycle.followup_audit_id)
    if baseline is None or followup is None or followup.state != "complete":
        raise ValueError("the follow-up audit has not completed")

    before = {
        f.fingerprint: f
        for f in db.scalars(select(FindingRecord).where(FindingRecord.audit_id == baseline.id))
    }
    after = {
        f.fingerprint: f
        for f in db.scalars(select(FindingRecord).where(FindingRecord.audit_id == followup.id))
    }
    evidence = _evidence(db, [f.id for f in after.values()])
    checks_before, checks_after = performed(db, baseline), performed(db, followup)
    sources = [
        {"label": s.get("label"), "sha256": s.get("sha256")} for s in followup.snapshot or []
    ]
    unread = not_read(followup, baseline)
    now = datetime.now(UTC)

    chosen = db.execute(
        select(CycleFinding, FindingRecord)
        .join(FindingRecord, FindingRecord.id == CycleFinding.finding_id)
        .where(CycleFinding.cycle_id == cycle.id)
    ).all()
    methods = _methods(db, [f.id for _, f in chosen])
    for row, f in chosen:
        ran_before = checks_before.get(f.agent, (None, set()))[1]
        ran_after = checks_after.get(f.agent)
        missing = sorted(ran_before - ran_after[1]) if ran_after else sorted(ran_before)
        in_source = "static_analysis" in methods[f.id]
        row.basis = {
            "agent": f.agent,
            "baseline_checks": sorted(ran_before),
            "followup_run": str(ran_after[0]) if ran_after else None,
            "missing_checks": missing,
            "unread_source": unread if in_source else [],
            "followup_sources": sources,
        }
        matched: list[FindingRecord] = []
        if (same := after.get(f.fingerprint)) is not None:
            matched = [same]
            worse = SEVERITY.index(same.severity) > SEVERITY.index(f.severity) or STANDING.index(
                same.verification
            ) > STANDING.index(f.verification)
            if worse:
                row.outcome = "regressed"
                row.note = (
                    f"Found again and worse: now {same.severity}, {same.verification} "
                    f"(was {f.severity}, {f.verification})."
                )
            else:
                row.outcome = "not_resolved"
                row.note = "The follow-up audit found it again."
        elif moved := [
            g for g in after.values() if g.rule == f.rule and g.fingerprint not in before
        ]:
            matched = moved
            row.outcome = "not_resolved"
            places = ", ".join(sorted({g.subject or g.title for g in moved}))
            row.note = f"Not found where it was, but the same rule now matches: {places}."
        elif ran_after is None:
            row.outcome = "not_checked"
            row.note = f"The {f.agent} agent did not complete in the follow-up audit."
        elif missing:
            row.outcome = "not_checked"
            row.note = "The follow-up audit did not repeat: " + "; ".join(missing) + "."
        elif in_source and unread:
            row.outcome = "not_checked"
            listed = "; ".join(unread[:5]) + (f"; and {len(unread) - 5} more" * (len(unread) > 5))
            row.note = f"Not found again, but the follow-up audit could not read: {listed}."
        else:
            row.outcome = "resolved"
            row.note = (
                f"Not found again. The follow-up's {f.agent} agent completed and performed every "
                "kind of check the baseline's did."
            )
        row.followup_finding_ids = [str(g.id) for g in matched]
        row.evidence_ids = sorted({e for g in matched for e in evidence[g.id]})
        row.decided_at = now

    # Other changes, only where the baseline would have found them: the same agent performed the
    # same kinds of check, and read every source file the follow-up read.
    unread_before = not_read(baseline, followup)
    comparable = [
        a
        for a in AGENTS
        if a in checks_before
        and a in checks_after
        and checks_after[a][1] <= checks_before[a][1]
        and not (a in SOURCE_AGENTS and unread_before)
    ]
    earlier = set(
        db.scalars(
            select(FindingRecord.fingerprint)
            .join(CycleFinding, CycleFinding.finding_id == FindingRecord.id)
            .join(ImprovementCycle, ImprovementCycle.id == CycleFinding.cycle_id)
            .where(
                ImprovementCycle.application_id == cycle.application_id,
                ImprovementCycle.number < cycle.number,
                CycleFinding.outcome == "resolved",
            )
        )
    )
    cycle.changes = {
        "introduced": [
            _brief(g)
            for k, g in sorted(after.items(), key=lambda kv: kv[1].title)
            if k not in before and g.agent in comparable
        ],
        # Resolved by an earlier cycle and found again: a regression of that cycle's fix.
        "returned": [_brief(g) for k, g in sorted(after.items()) if k in earlier],
        "compared_agents": comparable,
    }
    cycle.state, cycle.completed_at = "complete", now


def settle(db: Session, audit: Audit) -> int:
    """Decide every open cycle whose follow-up is this completed audit. Commits."""
    cycles = db.scalars(
        select(ImprovementCycle).where(
            ImprovementCycle.followup_audit_id == audit.id, ImprovementCycle.state == "open"
        )
    ).all()
    for cycle in cycles:
        decide(db, cycle)
    db.commit()
    return len(cycles)
