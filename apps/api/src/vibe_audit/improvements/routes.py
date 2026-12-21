"""Improvement cycles: choose findings, approve a fix, re-audit, see each finding's outcome.

Nothing here changes an application by itself. For an app the Application Builder made, the fix is
a change request the person reads, edits and sends; it becomes a new version. For any other app the
person changes their code and updates the application's source. Either way the re-audit is the
person's action, and the outcomes come from that audit's evidence (outcomes.py).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.applications.models import Application
from vibe_audit.audits import routes as audits
from vibe_audit.audits.models import Audit, EvidenceRecord, FindingEvidence, FindingRecord
from vibe_audit.builder import routes as builder
from vibe_audit.builder.models import BuilderCheckpoint, BuilderProject
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.identity.access import Caller, CanEdit, CanView, Config, Db
from vibe_audit.improvements.models import CycleFinding, ImprovementCycle
from vibe_audit.improvements.outcomes import OUTCOME_ORDER, model_only
from vibe_audit.improvements.schemas import (
    CycleFindingOut,
    CycleInput,
    CycleOut,
    CycleSummary,
    FixInput,
)

router = APIRouter(tags=["improvements"])
Store = builder.Store

FAILED = ("failed", "cancelled")


def _log(db: Session, caller: Caller, action: str, cycle: ImprovementCycle, **detail: Any) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        subject=("improvement_cycle", cycle.id),
        application_id=str(cycle.application_id),
        **detail,
    )


def _application(db: Session, caller: Caller, application_id: UUID) -> Application:
    application = db.scalar(
        select(Application).where(
            Application.id == application_id, Application.workspace_id == caller.workspace_id
        )
    )
    if application is None:
        raise not_found("Application")
    return application


def _cycle(db: Session, caller: Caller, cycle_id: UUID, lock: bool = False) -> ImprovementCycle:
    query = select(ImprovementCycle).where(
        ImprovementCycle.id == cycle_id, ImprovementCycle.workspace_id == caller.workspace_id
    )
    cycle = db.scalar(query.with_for_update() if lock else query)
    if cycle is None:
        raise not_found("Improvement cycle")
    return cycle


def _project(db: Session, caller: Caller, cycle: ImprovementCycle) -> BuilderProject | None:
    if cycle.builder_project_id is None:
        return None
    return db.scalar(
        select(BuilderProject).where(
            BuilderProject.id == cycle.builder_project_id,
            BuilderProject.workspace_id == caller.workspace_id,
        )
    )


def _latest_version(db: Session, project: BuilderProject) -> BuilderCheckpoint | None:
    return db.scalar(
        select(BuilderCheckpoint)
        .where(BuilderCheckpoint.project_id == project.id)
        .order_by(BuilderCheckpoint.number.desc())
        .limit(1)
    )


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


def _suggest(db: Session, findings: list[FindingRecord]) -> str:
    """A change request built from the findings themselves, for the person to read and edit."""
    places: dict[UUID, list[str]] = {f.id: [] for f in findings}
    rows = db.execute(
        select(FindingEvidence.finding_id, EvidenceRecord.locations)
        .join(EvidenceRecord, EvidenceRecord.id == FindingEvidence.evidence_id)
        .where(FindingEvidence.finding_id.in_(places), FindingEvidence.relation == "supports")
    )
    for finding_id, locations in rows:
        for loc in locations or []:
            where = loc.get("path") or loc.get("url")
            if where and len(places[finding_id]) < 3:
                places[finding_id].append(f"{where}:{loc['line']}" if loc.get("line") else where)
    lines = ["Fix these findings from the audit. Change nothing else."]
    for i, f in enumerate(findings, 1):
        where = f" in {f.subject}" if f.subject else ""
        at = f" Where: {', '.join(places[f.id])}." if places[f.id] else ""
        lines.append(f"{i}. {f.title} ({f.severity}){where}. {f.recommendation}{at}")
    return "\n".join(lines)[:5000]


def _chosen(db: Session, cycle: ImprovementCycle) -> list[tuple[CycleFinding, FindingRecord]]:
    rows = db.execute(
        select(CycleFinding, FindingRecord)
        .join(FindingRecord, FindingRecord.id == CycleFinding.finding_id)
        .where(CycleFinding.cycle_id == cycle.id)
    ).all()
    return sorted(rows, key=lambda r: (OUTCOME_ORDER.get(r[0].outcome, 9), r[1].title))


def _summary(db: Session, cycle: ImprovementCycle) -> CycleSummary:
    rows = db.execute(
        select(CycleFinding.outcome, func.count())
        .where(CycleFinding.cycle_id == cycle.id)
        .group_by(CycleFinding.outcome)
    ).all()
    counts = {outcome or "undecided": n for outcome, n in rows}
    return CycleSummary(
        id=cycle.id,
        number=cycle.number,
        state=cycle.state,
        baseline_audit_id=cycle.baseline_audit_id,
        followup_audit_id=cycle.followup_audit_id,
        created_at=cycle.created_at,
        completed_at=cycle.completed_at,
        findings=sum(counts.values()),
        outcomes=counts,
    )


@router.get("/applications/{application_id}/cycles")
def list_cycles(application_id: UUID, caller: CanView, db: Db) -> list[CycleSummary]:
    application = _application(db, caller, application_id)
    cycles = db.scalars(
        select(ImprovementCycle)
        .where(
            ImprovementCycle.application_id == application.id,
            ImprovementCycle.workspace_id == caller.workspace_id,
        )
        .order_by(ImprovementCycle.number.desc())
    )
    return [_summary(db, c) for c in cycles]


@router.post("/applications/{application_id}/cycles", status_code=201)
def start_cycle(
    application_id: UUID, body: CycleInput, caller: CanEdit, db: Db, settings: Config
) -> CycleOut:
    """Choose findings of a completed audit to fix. One open cycle per application."""
    application = _application(db, caller, application_id)
    baseline = db.scalar(
        select(Audit).where(
            Audit.id == body.audit_id,
            Audit.application_id == application.id,
            Audit.workspace_id == caller.workspace_id,
        )
    )
    if baseline is None:
        raise not_found("Audit")
    if baseline.state != "complete":
        raise AppError(409, "audit_not_complete", "Choose findings from a completed audit.")
    if baseline.trigger == "ci":
        raise AppError(
            409,
            "ci_audit",
            "This audit is of code submitted by CI, not of the application's own sources. Fix it "
            "on that branch; the next CI run checks it again.",
        )
    ids = list(dict.fromkeys(body.finding_ids))
    if len(ids) > settings.improvement_max_findings:
        raise AppError(
            422,
            "too_many_findings",
            f"Choose at most {settings.improvement_max_findings} findings for one cycle.",
        )
    findings = list(
        db.scalars(
            select(FindingRecord).where(
                FindingRecord.audit_id == baseline.id, FindingRecord.id.in_(ids)
            )
        )
    )
    if len(findings) != len(ids):
        raise AppError(422, "unknown_finding", "Every finding must come from that audit.")
    if any(f.verification == "refuted" for f in findings):
        raise AppError(422, "finding_refuted", "A refuted finding needs no fix.")
    if model_only(db, ids):
        raise AppError(
            422,
            "finding_is_opinion",
            "A finding that rests only on a language model's opinion cannot be re-checked by an "
            "audit. Decide on it yourself.",
        )
    count = db.scalar(select(func.count()).where(ImprovementCycle.application_id == application.id))
    if count >= settings.improvement_max_cycles:
        raise AppError(409, "too_many_cycles", "This application has reached its cycle limit.")
    project = db.scalar(
        select(BuilderProject).where(
            BuilderProject.application_id == application.id,
            BuilderProject.workspace_id == caller.workspace_id,
        )
    )
    cycle = ImprovementCycle(
        workspace_id=caller.workspace_id,
        application_id=application.id,
        number=count + 1,
        baseline_audit_id=baseline.id,
        builder_project_id=project.id if project else None,
        created_by=caller.user.id,
    )
    db.add(cycle)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(
            409, "cycle_open", "Finish or cancel the open cycle of this application first."
        ) from None
    db.add_all(
        CycleFinding(
            cycle_id=cycle.id,
            finding_id=f.id,
            workspace_id=caller.workspace_id,
            baseline_audit_id=baseline.id,
        )
        for f in findings
    )
    _log(db, caller, "improvement.started", cycle, findings=len(findings))
    db.commit()
    return get_cycle(cycle.id, caller, db)


@router.get("/cycles/{cycle_id}")
def get_cycle(cycle_id: UUID, caller: CanView, db: Db) -> CycleOut:
    cycle = _cycle(db, caller, cycle_id)
    chosen = _chosen(db, cycle)
    project = _project(db, caller, cycle)
    latest = _latest_version(db, project) if project else None
    followup = db.get(Audit, cycle.followup_audit_id) if cycle.followup_audit_id else None
    fixed = (
        latest.number
        if latest and cycle.fix_from_version and latest.number > cycle.fix_from_version
        else None
    )
    name = db.scalar(select(Application.name).where(Application.id == cycle.application_id))
    return CycleOut(
        **_summary(db, cycle).model_dump(),
        application_id=cycle.application_id,
        application_name=name or "",
        followup_state=followup.state if followup else None,
        builder_project_id=project.id if project else None,
        builder_state=project.state if project else None,
        fix_request=cycle.fix_request,
        fix_from_version=cycle.fix_from_version,
        fix_version=fixed,
        fix_requested_at=cycle.fix_requested_at,
        suggested_fix=_suggest(db, [f for _, f in chosen]) if project else None,
        changes=cycle.changes,
        chosen=[
            CycleFindingOut(
                finding=_brief(f),
                outcome=row.outcome,
                note=row.note,
                followup_finding_ids=row.followup_finding_ids,
                evidence_ids=row.evidence_ids,
                basis=row.basis,
                decided_at=row.decided_at,
            )
            for row, f in chosen
        ],
    )


def _open(cycle: ImprovementCycle, db: Session) -> None:
    if cycle.state != "open":
        raise AppError(409, "cycle_closed", "This cycle is finished.")
    if cycle.followup_audit_id:
        followup = db.get(Audit, cycle.followup_audit_id)
        if followup is not None and followup.state not in FAILED:
            raise AppError(409, "reaudit_started", "The re-audit has already started.")


@router.post("/cycles/{cycle_id}/fix")
def ask_for_fix(
    cycle_id: UUID, body: FixInput, caller: CanEdit, db: Db, settings: Config
) -> CycleOut:
    """Send the person's change request to the Application Builder. It becomes a new version."""
    cycle = _cycle(db, caller, cycle_id, lock=True)
    _open(cycle, db)
    project = _project(db, caller, cycle)
    if project is None:
        raise AppError(
            409,
            "no_builder",
            "The builder did not make this app. Change your code, update the application's "
            "source, then re-audit.",
        )
    cycle.fix_from_version = builder.start_change(db, caller, settings, project, body.request)
    cycle.fix_request = body.request
    cycle.fix_requested_by, cycle.fix_requested_at = caller.user.id, datetime.now(UTC)
    _log(db, caller, "improvement.fix_requested", cycle, version=cycle.fix_from_version)
    db.commit()
    return get_cycle(cycle_id, caller, db)


@router.post("/cycles/{cycle_id}/reaudit")
def reaudit(cycle_id: UUID, caller: CanEdit, db: Db, settings: Config, store: Store) -> CycleOut:
    """Start the follow-up audit: of the fixed version for a builder app, otherwise of the
    application's sources as they are now."""
    cycle = _cycle(db, caller, cycle_id, lock=True)
    _open(cycle, db)
    project = _project(db, caller, cycle)

    def link(audit: Audit) -> None:
        cycle.followup_audit_id = audit.id
        _log(db, caller, "improvement.reaudit_started", cycle, audit_id=str(audit.id))

    if project is not None:
        project = db.scalar(
            select(BuilderProject).where(BuilderProject.id == project.id).with_for_update()
        )
        latest = _latest_version(db, project)
        if not cycle.fix_from_version or not latest or latest.number <= cycle.fix_from_version:
            raise AppError(409, "no_fix", "Ask for the fix first, and wait for its version.")
        if project.state != "ready":
            raise AppError(409, "project_busy", "Wait for the builder to finish.")
        builder.audit_checkpoint(db, caller, settings, store, project, latest, before_commit=link)
    else:
        application = _application(db, caller, cycle.application_id)
        link(audits.begin(db, caller, settings, application))
        db.commit()
    return get_cycle(cycle_id, caller, db)


@router.post("/cycles/{cycle_id}/cancel")
def cancel_cycle(cycle_id: UUID, caller: CanEdit, db: Db) -> CycleOut:
    cycle = _cycle(db, caller, cycle_id, lock=True)
    if cycle.state != "open":
        raise AppError(409, "cycle_closed", "This cycle is finished.")
    cycle.state = "cancelled"
    _log(db, caller, "improvement.cancelled", cycle)
    db.commit()
    return get_cycle(cycle_id, caller, db)
