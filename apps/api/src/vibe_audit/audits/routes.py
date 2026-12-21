from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.applications.models import Application, SourceKind
from vibe_audit.audits import pipeline
from vibe_audit.audits.models import (
    ACTIVE_STATES,
    AgentRun,
    Audit,
    AuditProgress,
    Component,
    ComponentEdge,
    EvidenceRecord,
    FindingEvidence,
    FindingRecord,
    ModelCall,
    TestResultRecord,
)
from vibe_audit.audits.schemas import (
    AgentRunOut,
    AuditDetail,
    AuditSummary,
    ComponentOut,
    Counts,
    EdgeOut,
    EvidenceOut,
    FindingOut,
    MapOut,
    ProgressOut,
    RecentAudit,
    RequirementResult,
    TestResultOut,
)
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.identity.access import Caller, CanEdit, CanView, Config, Db
from vibe_audit.jobs.queue import enqueue
from vibe_audit.storage.objects import ObjectStore, get_object_store

router = APIRouter(tags=["audits"])

SEVERITY_ORDER = ["critical", "high", "medium", "low", "informational"]
CODE_SOURCES = (SourceKind.ARCHIVE, SourceKind.GITHUB)


def _application(db: Session, caller: Caller, application_id: UUID) -> Application:
    application = db.scalar(
        select(Application)
        .where(Application.id == application_id, Application.workspace_id == caller.workspace_id)
        .with_for_update()
    )
    if not application:
        raise not_found("Application")
    return application


def _audit(db: Session, caller: Caller, audit_id: UUID) -> Audit:
    audit = db.scalar(
        select(Audit).where(Audit.id == audit_id, Audit.workspace_id == caller.workspace_id)
    )
    if not audit:
        raise not_found("Audit")
    return audit


def _log(db: Session, caller: Caller, action: str, audit: Audit) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        subject=("audit", audit.id),
        application_id=str(audit.application_id),
    )


@router.post("/applications/{application_id}/audits", status_code=201)
def start_audit(application_id: UUID, caller: CanEdit, db: Db, settings: Config) -> AuditSummary:
    application = _application(db, caller, application_id)
    if not application.sources:
        raise AppError(422, "no_sources", "Add a URL, repository or archive first.")
    active = db.scalar(
        select(Audit.id).where(
            Audit.application_id == application.id, Audit.state.in_(ACTIVE_STATES)
        )
    )
    if active:
        raise AppError(409, "audit_running", "An audit of this application is already running.")
    snapshot = [
        {
            "source_id": str(s.id),
            "kind": s.kind,
            "label": s.label,
            "storage_key": s.storage_key,
            "sha256": s.sha256,
            "commit_sha": s.facts.get("commit_sha"),
            "locator": s.locator if s.kind == "url" else None,
            "host": s.facts.get("host") if s.kind == "url" else None,
        }
        for s in application.sources
    ]
    inputs = {
        "environment": application.environment,
        "requirements": [
            {"id": str(r.id), "kind": r.kind, "text": r.text} for r in application.requirements
        ],
        # Drafts are not pinned: only journeys a person wrote or approved ever run.
        "journeys": [
            {
                "id": str(j.id),
                "name": j.name,
                "requirement_id": str(j.requirement_id) if j.requirement_id else None,
                "steps": j.steps,
                "writes": j.writes,
            }
            for j in application.journeys
            if j.status == "approved"
        ],
    }
    audit = Audit(
        workspace_id=caller.workspace_id,
        application_id=application.id,
        snapshot=snapshot,
        inputs=inputs,
        budget={
            "max_seconds": settings.audit_max_seconds,
            "model_usd": settings.audit_model_budget_usd
            if settings.model_provider != "none"
            else 0,
        },
        config_version=pipeline.CONFIG_VERSION,
        requested_by=caller.user.id,
    )
    db.add(audit)
    try:
        db.flush()
    except IntegrityError:  # a concurrent request started one first
        db.rollback()
        raise AppError(
            409, "audit_running", "An audit of this application is already running."
        ) from None
    enqueue(db, pipeline.JOB_KIND, {"audit_id": str(audit.id)}, max_attempts=3)
    _log(db, caller, "audit.started", audit)
    db.commit()
    return AuditSummary.model_validate(audit)


@router.get("/applications/{application_id}/audits")
def list_audits(application_id: UUID, caller: CanView, db: Db) -> list[AuditSummary]:
    exists = db.scalar(
        select(Application.id).where(
            Application.id == application_id, Application.workspace_id == caller.workspace_id
        )
    )
    if not exists:
        raise not_found("Application")
    audits = db.scalars(
        select(Audit)
        .where(Audit.application_id == application_id, Audit.workspace_id == caller.workspace_id)
        .order_by(Audit.created_at.desc())
        .limit(50)
    )
    return [AuditSummary.model_validate(a) for a in audits]


@router.get("/audits")
def recent_audits(
    caller: CanView, db: Db, limit: int = Query(10, ge=1, le=50)
) -> list[RecentAudit]:
    """The workspace's latest audits, newest first."""
    findings = (
        select(func.count())
        .select_from(FindingRecord)
        .where(FindingRecord.audit_id == Audit.id)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Audit, Application.name, findings)
        .join(Application, Application.id == Audit.application_id)
        .where(Audit.workspace_id == caller.workspace_id)
        .order_by(Audit.created_at.desc())
        .limit(limit)
    )
    return [
        RecentAudit.model_validate(
            {
                **AuditSummary.model_validate(audit).model_dump(),
                "application_name": name,
                "findings": count,
            }
        )
        for audit, name, count in rows
    ]


def _count(db: Session, model, audit_id: UUID) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.audit_id == audit_id)) or 0


@router.get("/audits/{audit_id}")
def get_audit(audit_id: UUID, caller: CanView, db: Db) -> AuditDetail:
    audit = _audit(db, caller, audit_id)
    name = db.scalar(select(Application.name).where(Application.id == audit.application_id))
    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.audit_id == audit.id)
        .order_by(AgentRun.started_at, AgentRun.agent)
    ).all()
    progress = db.scalars(
        select(AuditProgress)
        .where(AuditProgress.audit_id == audit.id)
        .order_by(AuditProgress.id)
        .limit(500)
    ).all()
    cost = db.scalar(select(func.sum(ModelCall.cost_usd)).where(ModelCall.audit_id == audit.id))
    counts = Counts(
        components=_count(db, Component, audit.id),
        connections=_count(db, ComponentEdge, audit.id),
        findings=_count(db, FindingRecord, audit.id),
        model_calls=_count(db, ModelCall, audit.id),
        model_cost_usd=float(Decimal(cost or 0)),
    )
    return AuditDetail(
        **AuditSummary.model_validate(audit).model_dump(),
        application_name=name or "",
        snapshot=[{k: v for k, v in s.items() if k != "storage_key"} for s in audit.snapshot],
        profile=audit.profile,
        budget=audit.budget,
        config_version=audit.config_version,
        cancel_requested=audit.cancel_requested,
        runs=[AgentRunOut.model_validate(r) for r in runs],
        progress=[ProgressOut.model_validate(p) for p in progress],
        counts=counts,
    )


@router.post("/audits/{audit_id}/cancel")
def cancel_audit(audit_id: UUID, caller: CanEdit, db: Db) -> AuditSummary:
    audit = db.scalar(
        select(Audit)
        .where(Audit.id == audit_id, Audit.workspace_id == caller.workspace_id)
        .with_for_update()
    )
    if not audit:
        raise not_found("Audit")
    if audit.state not in ACTIVE_STATES:
        raise AppError(409, "audit_finished", "This audit has already finished.")
    if audit.state == "queued":
        audit.state, audit.finished_at = "cancelled", datetime.now(UTC)
    audit.cancel_requested = True
    _log(db, caller, "audit.cancelled", audit)
    db.commit()
    return AuditSummary.model_validate(audit)


@router.get("/audits/{audit_id}/map")
def get_map(audit_id: UUID, caller: CanView, db: Db) -> MapOut:
    audit = _audit(db, caller, audit_id)
    components = db.scalars(
        select(Component)
        .where(Component.audit_id == audit.id)
        .order_by(Component.kind, Component.name)
    ).all()
    edges = db.scalars(select(ComponentEdge).where(ComponentEdge.audit_id == audit.id)).all()
    wanted = {c.evidence_id for c in components} | {e.evidence_id for e in edges}
    evidence = db.scalars(
        select(EvidenceRecord).where(
            EvidenceRecord.audit_id == audit.id, EvidenceRecord.id.in_(wanted)
        )
    ).all()
    return MapOut(
        components=[ComponentOut.model_validate(c) for c in components],
        edges=[EdgeOut.model_validate(e) for e in edges],
        evidence={e.id: EvidenceOut.model_validate(e) for e in evidence},
    )


@router.get("/audits/{audit_id}/findings")
def get_findings(audit_id: UUID, caller: CanView, db: Db) -> list[FindingOut]:
    audit = _audit(db, caller, audit_id)
    rows = db.scalars(select(FindingRecord).where(FindingRecord.audit_id == audit.id)).all()
    links = db.execute(
        select(FindingEvidence.finding_id, EvidenceRecord)
        .join(EvidenceRecord, EvidenceRecord.id == FindingEvidence.evidence_id)
        .where(EvidenceRecord.audit_id == audit.id)
    ).all()
    by_finding: dict[UUID, list[EvidenceOut]] = {}
    for finding_id, evidence in links:
        by_finding.setdefault(finding_id, []).append(EvidenceOut.model_validate(evidence))
    findings = [
        FindingOut.model_validate(r).model_copy(update={"evidence": by_finding.get(r.id, [])})
        for r in rows
    ]
    # Verified before hypotheses, then by severity: a hypothesis never outranks a verified issue.
    return sorted(
        findings,
        key=lambda f: (f.verification != "verified", SEVERITY_ORDER.index(f.severity), f.title),
    )


@router.get("/audits/{audit_id}/evidence/{evidence_id}")
def get_evidence(audit_id: UUID, evidence_id: UUID, caller: CanView, db: Db) -> EvidenceOut:
    audit = _audit(db, caller, audit_id)
    evidence = db.scalar(
        select(EvidenceRecord).where(
            EvidenceRecord.id == evidence_id, EvidenceRecord.audit_id == audit.id
        )
    )
    if not evidence:
        raise not_found("Evidence")
    return EvidenceOut.model_validate(evidence)


# --- functional results ----------------------------------------------------------------------

Store = Annotated[ObjectStore, Depends(get_object_store)]
FILE_TYPES = {"trace": ("application/zip", "attachment"), "screenshot": ("image/png", "inline")}
EXECUTED = ("passed", "failed", "partially_passed")


def _tests(db: Session, audit: Audit) -> list[TestResultOut]:
    rows = db.execute(
        select(TestResultRecord, EvidenceRecord.files)
        .outerjoin(EvidenceRecord, EvidenceRecord.id == TestResultRecord.evidence_id)
        .where(TestResultRecord.audit_id == audit.id)
    ).all()
    order = {"failed": 0, "blocked": 1, "partially_passed": 2, "not_tested": 3, "passed": 4}
    results = [
        TestResultOut.model_validate(r).model_copy(update={"files": sorted(files or {})})
        for r, files in rows
    ]
    return sorted(results, key=lambda r: (r.kind != "page_load", order.get(r.status, 5), r.name))


@router.get("/audits/{audit_id}/tests")
def get_tests(audit_id: UUID, caller: CanView, db: Db) -> list[TestResultOut]:
    return _tests(db, _audit(db, caller, audit_id))


@router.get("/audits/{audit_id}/requirements")
def get_requirements(audit_id: UUID, caller: CanView, db: Db) -> list[RequirementResult]:
    """Each stated requirement and what the journeys linked to it showed. Nothing else counts."""
    audit = _audit(db, caller, audit_id)
    tests = [t for t in _tests(db, audit) if t.kind == "journey"]
    results = []
    for requirement in (audit.inputs or {}).get("requirements", []):
        mine = [t for t in tests if str(t.requirement_id) == requirement["id"]]
        ran = [t.status for t in mine if t.status in EXECUTED]
        if ran:
            status = (
                "passed"
                if all(s == "passed" for s in ran)
                else "failed"
                if all(s == "failed" for s in ran)
                else "partially_passed"
            )
            reason = None
        elif mine:
            status, reason = mine[0].status, mine[0].reason
        else:
            status, reason = "not_tested", "No approved journey checks this requirement."
        results.append(
            RequirementResult(
                id=requirement["id"],
                kind=requirement["kind"],
                text=requirement["text"],
                status=status,
                reason=reason,
                test_ids=[t.id for t in mine],
            )
        )
    return results


@router.get("/audits/{audit_id}/evidence/{evidence_id}/files/{name}")
def get_evidence_file(
    audit_id: UUID, evidence_id: UUID, name: str, caller: CanView, db: Db, store: Store
) -> Response:
    audit = _audit(db, caller, audit_id)
    evidence = db.scalar(
        select(EvidenceRecord).where(
            EvidenceRecord.id == evidence_id, EvidenceRecord.audit_id == audit.id
        )
    )
    stored = (evidence.files or {}).get(name) if evidence else None
    if name not in FILE_TYPES or not stored:
        raise not_found("File")
    media_type, disposition = FILE_TYPES[name]
    extension = "zip" if name == "trace" else "png"
    with store.open(stored["key"]) as handle:
        data = handle.read()
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{name}-{evidence_id}.{extension}"',
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )
