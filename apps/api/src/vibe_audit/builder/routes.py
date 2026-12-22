"""Application Builder API.

Every step is a person's action: describe, approve the plan, ask for a change, restore a
version, audit a version. Generated files are served as plain text and as an archive, never
executed or rendered by the platform.
"""

import io
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.applications import intake
from vibe_audit.applications.models import Application, Requirement, Source
from vibe_audit.audits import routes as audits
from vibe_audit.audits.models import Audit
from vibe_audit.builder import files as F
from vibe_audit.builder.models import BuilderCheckpoint, BuilderProject
from vibe_audit.builder.runner import JOB_KIND, save_checkpoint
from vibe_audit.builder.schemas import (
    AuditStarted,
    ChangeInput,
    CheckpointOut,
    PlanAgain,
    ProjectInput,
    ProjectOut,
    ProjectSummary,
)
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.core.settings import Settings
from vibe_audit.identity.access import Caller, CanEdit, CanView, Config, Db
from vibe_audit.jobs.queue import enqueue
from vibe_audit.llm.gateway import spent
from vibe_audit.storage.objects import ObjectStore, get_object_store
from vibe_audit.usage import service as quotas

router = APIRouter(prefix="/builder", tags=["builder"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

# Served files can never run in the platform's origin.
TEXT_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cache-Control": "no-store",
}


def _log(db: Session, caller: Caller, action: str, project: BuilderProject, **detail: Any) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        subject=("builder_project", project.id),
        **detail,
    )


def _project(db: Session, caller: Caller, project_id: UUID, lock: bool = False) -> BuilderProject:
    query = select(BuilderProject).where(
        BuilderProject.id == project_id, BuilderProject.workspace_id == caller.workspace_id
    )
    project = db.scalar(query.with_for_update() if lock else query)
    if project is None:
        raise not_found("Project")
    return project


def _checkpoints(db: Session, project: BuilderProject) -> list[BuilderCheckpoint]:
    return list(
        db.scalars(
            select(BuilderCheckpoint)
            .where(BuilderCheckpoint.project_id == project.id)
            .order_by(BuilderCheckpoint.number)
        )
    )


def _checkpoint(db: Session, project: BuilderProject, number: int) -> BuilderCheckpoint:
    found = db.scalar(
        select(BuilderCheckpoint).where(
            BuilderCheckpoint.project_id == project.id, BuilderCheckpoint.number == number
        )
    )
    if found is None:
        raise not_found("Version")
    return found


def _out(checkpoint: BuilderCheckpoint, numbers: dict[UUID, int]) -> CheckpointOut:
    out = CheckpointOut.model_validate(checkpoint)
    out.parent_number = numbers.get(checkpoint.parent_id) if checkpoint.parent_id else None
    return out


def _read(store: ObjectStore, checkpoint: BuilderCheckpoint) -> dict[str, str]:
    with store.open(checkpoint.storage_key) as stream:
        return F.unpack(stream.read())


def _start(
    db: Session,
    project: BuilderProject,
    allowed: tuple[str, ...],
    state: str,
    pending: dict[str, Any],
    **values: Any,
) -> None:
    """Move the project from a resting state into a step, and queue the step. Only one wins."""
    moved = db.execute(
        update(BuilderProject)
        .where(BuilderProject.id == project.id, BuilderProject.state.in_(allowed))
        .values(state=state, pending=pending, error=None, **values)
    )
    if moved.rowcount != 1:
        raise AppError(409, "project_busy", "The project is not ready for that now.")
    enqueue(db, JOB_KIND, {"project_id": str(project.id)}, max_attempts=2)


@router.get("/status")
def status(_: CanView, settings: Config) -> dict[str, Any]:
    """Whether the builder can write code here, and its limits."""
    return {
        "model": settings.model_provider != "none",
        "budget_usd": settings.builder_model_budget_usd,
        "max_files": settings.builder_max_files,
        "max_checkpoints": settings.builder_max_checkpoints,
        "can_run": False,  # running generated code needs the sandbox runner, not built yet
    }


@router.get("/projects")
def list_projects(caller: CanView, db: Db) -> list[ProjectSummary]:
    projects = db.scalars(
        select(BuilderProject)
        .where(BuilderProject.workspace_id == caller.workspace_id)
        .order_by(BuilderProject.updated_at.desc())
    )
    return [ProjectSummary.model_validate(p) for p in projects]


@router.post("/projects", status_code=201)
def create_project(body: ProjectInput, caller: CanEdit, db: Db, settings: Config) -> ProjectOut:
    quotas.take_builder_project(db, settings, caller.workspace_id)
    project = BuilderProject(
        workspace_id=caller.workspace_id,
        name=body.name,
        prompt=body.prompt,
        state="planning",
        pending={"step": "plan", "by": str(caller.user.id), "feedback": None},
        budget_usd=Decimal(str(settings.builder_model_budget_usd)),
        created_by=caller.user.id,
    )
    db.add(project)
    db.flush()
    enqueue(db, JOB_KIND, {"project_id": str(project.id)}, max_attempts=2)
    _log(db, caller, "builder.created", project, name=body.name)
    db.commit()
    return get_project(project.id, caller, db, settings)


@router.get("/projects/{project_id}")
def get_project(project_id: UUID, caller: CanView, db: Db, settings: Config) -> ProjectOut:
    project = _project(db, caller, project_id)
    checkpoints = _checkpoints(db, project)
    numbers = {c.id: c.number for c in checkpoints}
    out = ProjectOut.model_validate(project)
    out.checkpoints = [_out(c, numbers) for c in checkpoints]
    out.spent_usd = spent(db, project_id=project.id)
    out.max_checkpoints = settings.builder_max_checkpoints
    return out


@router.post("/projects/{project_id}/plan")
def plan_again(
    project_id: UUID, body: PlanAgain, caller: CanEdit, db: Db, settings: Config
) -> ProjectOut:
    project = _project(db, caller, project_id)
    if _checkpoints(db, project):
        raise AppError(409, "already_generated", "Code exists; ask for a change instead.")
    pending = {"step": "plan", "by": str(caller.user.id), "feedback": body.feedback or None}
    _start(
        db,
        project,
        ("plan_ready", "failed"),
        "planning",
        pending,
        plan_approved_by=None,
        plan_approved_at=None,
    )
    _log(db, caller, "builder.replanned", project)
    db.commit()
    return get_project(project_id, caller, db, settings)


@router.post("/projects/{project_id}/approve")
def approve_plan(project_id: UUID, caller: CanEdit, db: Db, settings: Config) -> ProjectOut:
    project = _project(db, caller, project_id)
    _start(
        db,
        project,
        ("plan_ready",),
        "generating",
        {"step": "generate", "by": str(caller.user.id)},
        plan_approved_by=caller.user.id,
        plan_approved_at=datetime.now(UTC),
    )
    _log(db, caller, "builder.plan_approved", project)
    db.commit()
    return get_project(project_id, caller, db, settings)


@router.post("/projects/{project_id}/changes")
def request_change(
    project_id: UUID, body: ChangeInput, caller: CanEdit, db: Db, settings: Config
) -> ProjectOut:
    project = _project(db, caller, project_id)
    start_change(db, caller, settings, project, body.request, body.from_version)
    db.commit()
    return get_project(project_id, caller, db, settings)


def start_change(
    db: Session,
    caller: Caller,
    settings: Settings,
    project: BuilderProject,
    request: str,
    from_version: int | None = None,
) -> int:
    """Queue a change of one version (the latest by default). Returns that version's number.
    The caller commits."""
    checkpoints = _checkpoints(db, project)
    if len(checkpoints) >= settings.builder_max_checkpoints:
        raise AppError(409, "too_many_versions", "This project has reached its version limit.")
    if not checkpoints:
        raise AppError(409, "no_version", "There is no version to change yet.")
    base = _checkpoint(db, project, from_version) if from_version else checkpoints[-1]
    pending = {"step": "change", "by": str(caller.user.id), "from": base.number, "request": request}
    _start(db, project, ("ready",), "changing", pending)
    _log(db, caller, "builder.change_requested", project, version=base.number)
    return base.number


@router.post("/projects/{project_id}/versions/{number}/restore")
def restore(
    project_id: UUID, number: int, caller: CanEdit, db: Db, settings: Config, store: Store
) -> ProjectOut:
    """A new version with the files of an old one. Nothing is deleted."""
    project = _project(db, caller, project_id, lock=True)
    if project.state != "ready":
        raise AppError(409, "project_busy", "The project is not ready for that now.")
    if len(_checkpoints(db, project)) >= settings.builder_max_checkpoints:
        raise AppError(409, "too_many_versions", "This project has reached its version limit.")
    old = _checkpoint(db, project, number)
    save_checkpoint(
        db,
        store,
        project,
        _read(store, old),
        f"Restored version {number}.",
        kind="restored",
        parent=old,
        request=f"Restore version {number}",
        requested_by=str(caller.user.id),
    )
    _log(db, caller, "builder.restored", project, version=number)
    db.commit()
    return get_project(project_id, caller, db, settings)


@router.get("/projects/{project_id}/versions/{number}")
def get_version(project_id: UUID, number: int, caller: CanView, db: Db, store: Store) -> dict:
    """A version's files, and what changed since the version it came from."""
    project = _project(db, caller, project_id)
    checkpoint = _checkpoint(db, project, number)
    parent = db.get(BuilderCheckpoint, checkpoint.parent_id) if checkpoint.parent_id else None
    after = _read(store, checkpoint)
    before = _read(store, parent) if parent else {}
    numbers = {checkpoint.id: number} | ({parent.id: parent.number} if parent else {})
    return {
        "version": _out(checkpoint, numbers).model_dump(mode="json"),
        "changes": F.diff(before, after),
    }


@router.get("/projects/{project_id}/versions/{number}/files/{path:path}")
def get_file(
    project_id: UUID, number: int, path: str, caller: CanView, db: Db, store: Store
) -> Response:
    project = _project(db, caller, project_id)
    checkpoint = _checkpoint(db, project, number)
    if path not in {f["path"] for f in checkpoint.files}:
        raise not_found("File")
    return Response(
        _read(store, checkpoint)[path],
        media_type="text/plain; charset=utf-8",
        headers=TEXT_HEADERS,
    )


@router.get("/projects/{project_id}/versions/{number}/archive")
def get_archive(project_id: UUID, number: int, caller: CanView, db: Db, store: Store) -> Response:
    project = _project(db, caller, project_id)
    checkpoint = _checkpoint(db, project, number)
    with store.open(checkpoint.storage_key) as stream:
        data = stream.read()
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="project-v{number}.zip"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/projects/{project_id}/versions/{number}/audit", status_code=201)
def audit_version(
    project_id: UUID, number: int, caller: CanEdit, db: Db, settings: Config, store: Store
) -> AuditStarted:
    """Audit a version exactly as any submitted archive is audited.

    The first audit creates an application from the project, with the plan's features as its
    requirements. Each audit replaces the project's previous version in that application's
    sources, so an audit always looks at one version."""
    project = _project(db, caller, project_id, lock=True)
    application, audit = audit_checkpoint(
        db, caller, settings, store, project, _checkpoint(db, project, number)
    )
    return AuditStarted(application_id=application.id, audit_id=audit.id)


def audit_checkpoint(
    db: Session,
    caller: Caller,
    settings: Settings,
    store: ObjectStore,
    project: BuilderProject,
    checkpoint: BuilderCheckpoint,
    before_commit: Callable[[Audit], None] | None = None,
) -> tuple[Application, Audit]:
    """Start the audit of one version, and commit. `before_commit` runs in the same transaction,
    so whatever it records is there before the worker can pick the audit up."""
    number = checkpoint.number
    application = None
    if project.application_id:
        application = db.scalar(
            select(Application).where(
                Application.id == project.application_id,
                Application.workspace_id == caller.workspace_id,
            )
        )
    if application is None:
        application = _application_for(project, caller)
        db.add(application)
        db.flush()
        project.application_id = application.id
        _log(db, caller, "application.created", project, application_id=str(application.id))
    with store.open(checkpoint.storage_key) as stream:
        data = stream.read()
    facts = intake.inspect_archive(io.BytesIO(data))
    facts |= {"builder_project": str(project.id), "builder_version": number}
    replaced = [s for s in application.sources if s.facts.get("builder_project") == str(project.id)]
    for old in replaced:
        application.sources.remove(old)
    source_id = uuid4()
    stored = store.put(f"{caller.workspace_id}/{source_id}", io.BytesIO(data))
    application.sources.append(
        Source(
            id=source_id,
            workspace_id=caller.workspace_id,
            application_id=application.id,
            kind="archive",
            label=f"{project.name} version {number}.zip"[:255],
            facts=facts,
            storage_key=stored.key,
            sha256=stored.sha256,
            size_bytes=stored.size,
            created_by=caller.user.id,
        )
    )
    try:
        db.flush()
        audit = audits.begin(db, caller, settings, application)
        _log(db, caller, "builder.audit_started", project, version=number)
        if before_commit:
            before_commit(audit)
        db.commit()
    except BaseException:
        store.delete(stored.key)
        raise
    for old in replaced:
        if old.storage_key:
            store.delete(old.storage_key)
    return application, audit


def _application_for(project: BuilderProject, caller: Caller) -> Application:
    plan = project.plan or {}
    application = Application(
        workspace_id=caller.workspace_id,
        created_by=caller.user.id,
        name=project.name,
        description=(plan.get("summary") or project.prompt)[:5000],
        main_purpose=project.prompt[:5000],
        target_audience="",
        # Generated code has not been deployed anywhere.
        environment="local",
    )
    application.requirements = [
        Requirement(kind="feature", text=f"{f['name']}: {f['description']}"[:2000], position=i)
        for i, f in enumerate(plan.get("features", []))
    ]
    return application


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: UUID, caller: CanEdit, db: Db, store: Store) -> None:
    """Deletes the project and its versions. An application made from it stays."""
    project = _project(db, caller, project_id, lock=True)
    if project.state in ("planning", "generating", "changing"):
        raise AppError(409, "project_busy", "Wait for the current step to finish.")
    keys = [c.storage_key for c in _checkpoints(db, project)]
    _log(db, caller, "builder.deleted", project, name=project.name)
    db.delete(project)
    db.commit()
    for key in keys:
        store.delete(key)
