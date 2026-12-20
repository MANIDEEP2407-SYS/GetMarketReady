from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.applications import intake
from vibe_audit.applications.models import (
    Application,
    Requirement,
    RequirementKind,
    Source,
    SourceKind,
    TestAuthorization,
)
from vibe_audit.applications.schemas import (
    ApplicationInput,
    ApplicationOut,
    ApplicationSummary,
    AuthorizationInput,
    AuthorizationOut,
    GithubSource,
    SourceOut,
    UrlSource,
)
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.core.settings import Settings
from vibe_audit.identity.access import (
    Caller,
    CanAuthorize,
    CanDelete,
    CanEdit,
    CanView,
    Config,
    Db,
)
from vibe_audit.storage.objects import ObjectStore, get_object_store

router = APIRouter(prefix="/applications", tags=["applications"])

Store = Annotated[ObjectStore, Depends(get_object_store)]

STATEMENT_VERSION = "2026-12"
STATEMENT = (
    "I own this application or have the owner's written permission to test it. "
    "I authorize Vibe Audit AI to run non-destructive, rate-limited security checks against "
    "this host until the authorization expires or is revoked."
)


def get_github(settings: Config) -> Iterator[httpx.Client]:
    with httpx.Client(
        base_url=settings.github_api_url,
        timeout=10,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "vibe-audit"},
    ) as client:
        yield client


def _load(db: Session, caller: Caller, application_id: UUID, *, lock: bool = False) -> Application:
    query = select(Application).where(
        Application.id == application_id, Application.workspace_id == caller.workspace_id
    )
    application = db.scalar(query.with_for_update() if lock else query)
    if not application:
        raise not_found("Application")
    return application


def _log(db: Session, caller: Caller, action: str, application_id: UUID, **detail) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        subject=("application", application_id),
        **detail,
    )


def _apply(application: Application, body: ApplicationInput) -> None:
    for field in ("name", "description", "target_audience", "main_purpose", "environment"):
        setattr(application, field, getattr(body, field))

    # Keep the ID of any line whose text is unchanged: later audits refer to these IDs.
    existing = {(r.kind, r.text): r for r in application.requirements}
    wanted: list[Requirement] = []
    for kind, lines in (
        (RequirementKind.FEATURE, body.expected_features),
        (RequirementKind.JOURNEY, body.user_journeys),
        (RequirementKind.EXTERNAL_SERVICE, body.external_services),
    ):
        for position, text in enumerate(dict.fromkeys(lines)):
            requirement = existing.get((kind, text)) or Requirement(kind=kind, text=text)
            requirement.position = position
            wanted.append(requirement)
    application.requirements = wanted


@router.get("")
def list_applications(caller: CanView, db: Db) -> list[ApplicationSummary]:
    kinds = (
        select(Source.application_id, func.array_agg(Source.kind.distinct()).label("kinds"))
        .where(Source.workspace_id == caller.workspace_id)
        .group_by(Source.application_id)
        .subquery()
    )
    rows = db.execute(
        select(Application, kinds.c.kinds)
        .outerjoin(kinds, kinds.c.application_id == Application.id)
        .where(Application.workspace_id == caller.workspace_id)
        .order_by(Application.created_at.desc())
    )
    return [
        ApplicationSummary(
            id=a.id,
            name=a.name,
            description=a.description,
            environment=a.environment,
            source_kinds=source_kinds or [],
            created_at=a.created_at,
        )
        for a, source_kinds in rows
    ]


@router.post("", status_code=201)
def create_application(body: ApplicationInput, caller: CanEdit, db: Db) -> ApplicationOut:
    application = Application(workspace_id=caller.workspace_id, created_by=caller.user.id)
    _apply(application, body)
    db.add(application)
    db.flush()
    _log(db, caller, "application.created", application.id, name=body.name)
    db.commit()
    return ApplicationOut.model_validate(application)


@router.get("/authorization-statement")
def authorization_statement(_: CanView) -> dict[str, str]:
    return {"version": STATEMENT_VERSION, "text": STATEMENT}


@router.get("/{application_id}")
def get_application(application_id: UUID, caller: CanView, db: Db) -> ApplicationOut:
    return ApplicationOut.model_validate(_load(db, caller, application_id))


@router.put("/{application_id}")
def update_application(
    application_id: UUID, body: ApplicationInput, caller: CanEdit, db: Db
) -> ApplicationOut:
    application = _load(db, caller, application_id, lock=True)
    _apply(application, body)
    _log(db, caller, "application.updated", application.id, name=body.name)
    db.commit()
    db.refresh(application)
    return ApplicationOut.model_validate(application)


@router.delete("/{application_id}", status_code=204)
def delete_application(application_id: UUID, caller: CanDelete, db: Db, store: Store) -> None:
    application = _load(db, caller, application_id, lock=True)
    keys = [s.storage_key for s in application.sources if s.storage_key]
    _log(db, caller, "application.deleted", application.id, name=application.name)
    db.delete(application)
    db.commit()
    # Files go last: a crash here leaves an orphaned file rather than a record without its file.
    for key in keys:
        store.delete(key)


def _add_source(
    db: Session, caller: Caller, settings: Settings, application_id: UUID, source: Source
) -> SourceOut:
    # The row lock makes the count and the insert one step under concurrent uploads.
    _load(db, caller, application_id, lock=True)
    count = db.scalar(
        select(func.count()).select_from(Source).where(Source.application_id == application_id)
    )
    if (count or 0) >= settings.max_sources_per_application:
        raise AppError(409, "too_many_sources", "This application has reached its source limit.")
    source.workspace_id, source.application_id = caller.workspace_id, application_id
    source.created_by = caller.user.id
    db.add(source)
    _log(db, caller, "source.added", application_id, kind=source.kind, label=source.label)
    db.commit()
    return SourceOut.model_validate(source)


@router.post("/{application_id}/sources/url", status_code=201)
def add_url(
    application_id: UUID, body: UrlSource, caller: CanEdit, db: Db, settings: Config
) -> SourceOut:
    url, host = intake.public_url(body.url)
    source = Source(kind=SourceKind.URL, label=host, locator=url, facts={"host": host})
    return _add_source(db, caller, settings, application_id, source)


@router.post("/{application_id}/sources/github", status_code=201)
def add_github(
    application_id: UUID,
    body: GithubSource,
    caller: CanEdit,
    db: Db,
    settings: Config,
    github: Annotated[httpx.Client, Depends(get_github)],
) -> SourceOut:
    _load(db, caller, application_id)
    owner, repo = intake.parse_github(body.repository)
    db.commit()  # release the connection while waiting on GitHub
    facts = intake.inspect_github(github, owner, repo, body.ref)
    source = Source(
        kind=SourceKind.GITHUB,
        label=facts["full_name"],
        locator=f"https://github.com/{facts['full_name']}",
        facts=facts,
    )
    return _add_source(db, caller, settings, application_id, source)


@router.post("/{application_id}/sources/upload", status_code=201)
def upload(
    application_id: UUID,
    kind: Annotated[Literal["archive", "document"], Form()],
    file: Annotated[UploadFile, File()],
    caller: CanEdit,
    db: Db,
    settings: Config,
    store: Store,
) -> SourceOut:
    _load(db, caller, application_id)
    name = intake.display_name(file.filename)
    limit = settings.max_archive_bytes if kind == "archive" else settings.max_document_bytes
    if not file.size:
        raise AppError(422, "empty_file", "The file is empty.", "file")
    if file.size > limit:
        raise AppError(413, "too_large", f"The limit is {limit // 1048576} MB.", "file")

    if kind == "archive":
        facts = intake.inspect_archive(file.file)
    else:
        facts = {"type": intake.document_type(name)}

    source_id = uuid4()
    stored = store.put(f"{caller.workspace_id}/{source_id}", file.file)
    source = Source(
        id=source_id,
        kind=kind,
        label=name,
        facts=facts,
        storage_key=stored.key,
        sha256=stored.sha256,
        size_bytes=stored.size,
    )
    try:
        return _add_source(db, caller, settings, application_id, source)
    except BaseException:
        store.delete(stored.key)
        raise


def _revoke_orphaned_consent(
    db: Session, caller: Caller, application: Application, removed: Source
) -> None:
    """Consent covers a submitted host, so it ends when that host is no longer submitted."""
    host = removed.facts["host"]
    if any(s.id != removed.id and s.facts.get("host") == host for s in application.sources):
        return
    for authorization in application.authorizations:
        if authorization.target_host == host and not authorization.revoked_at:
            authorization.revoked_at = datetime.now(UTC)
            _log(db, caller, "testing.revoked", application.id, host=host)


@router.delete("/{application_id}/sources/{source_id}", status_code=204)
def delete_source(
    application_id: UUID, source_id: UUID, caller: CanEdit, db: Db, store: Store
) -> None:
    application = _load(db, caller, application_id, lock=True)
    source = next((s for s in application.sources if s.id == source_id), None)
    if not source:
        raise not_found("Source")
    if source.kind == SourceKind.URL:
        _revoke_orphaned_consent(db, caller, application, source)
    key = source.storage_key
    _log(db, caller, "source.removed", application.id, kind=source.kind, label=source.label)
    db.delete(source)
    db.commit()
    if key:
        store.delete(key)


@router.post("/{application_id}/authorizations", status_code=201)
def authorize_testing(
    application_id: UUID, body: AuthorizationInput, caller: CanAuthorize, db: Db
) -> AuthorizationOut:
    application = _load(db, caller, application_id, lock=True)
    if body.statement_version != STATEMENT_VERSION:
        raise AppError(409, "statement_changed", "The statement has changed. Reload and read it.")
    hosts = {s.facts["host"] for s in application.sources if s.kind == SourceKind.URL}
    if body.target_host not in hosts:
        raise AppError(422, "unknown_host", "Add this host as a URL source first.", "target_host")
    now = datetime.now(UTC)
    if any(
        a.target_host == body.target_host and not a.revoked_at and a.expires_at > now
        for a in application.authorizations
    ):
        raise AppError(409, "already_authorized", "Testing of this host is already authorized.")

    authorization = TestAuthorization(
        workspace_id=caller.workspace_id,
        application_id=application.id,
        target_host=body.target_host,
        statement_version=STATEMENT_VERSION,
        statement=STATEMENT,
        granted_by=caller.user.id,
        granted_by_email=caller.user.email,
        granted_at=now,
        expires_at=now + timedelta(days=body.valid_days),
    )
    db.add(authorization)
    _log(
        db,
        caller,
        "testing.authorized",
        application.id,
        host=body.target_host,
        valid_days=body.valid_days,
    )
    db.commit()
    return AuthorizationOut.model_validate(authorization)


@router.post("/{application_id}/authorizations/{authorization_id}/revoke")
def revoke_authorization(
    application_id: UUID, authorization_id: UUID, caller: CanAuthorize, db: Db
) -> AuthorizationOut:
    application = _load(db, caller, application_id, lock=True)
    authorization = next((a for a in application.authorizations if a.id == authorization_id), None)
    if not authorization:
        raise not_found("Authorization")
    if not authorization.revoked_at:
        authorization.revoked_at = datetime.now(UTC)
        host = authorization.target_host
        _log(db, caller, "testing.revoked", application.id, host=host)
        db.commit()
    return AuthorizationOut.model_validate(authorization)
