"""CI: tokens for builds, and the two calls a build makes."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.applications import intake
from vibe_audit.applications.models import Application
from vibe_audit.audits import routes as audits
from vibe_audit.audits.models import ACTIVE_STATES, Audit
from vibe_audit.ci import gate
from vibe_audit.ci.models import CiRun, CiToken
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.identity.access import Caller, CanManage, CanView, Config, Db, client_ip
from vibe_audit.identity.security import digest, new_session_token
from vibe_audit.storage.objects import ObjectStore, get_object_store
from vibe_audit.usage import service as quotas

router = APIRouter(tags=["ci"])

Store = Annotated[ObjectStore, Depends(get_object_store)]
Branch = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Commit = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{7,64}$")]

PREFIX = "vibe_ci_"
# The same for every run, so findings of two runs can be matched.
LABEL = "Submitted by CI"
MAX_TOKENS = 20


class TokenInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    days: int = Field(90, ge=1, le=365)


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None


class NewToken(TokenOut):
    token: str  # only in this reply


class RunOut(BaseModel):
    audit_id: UUID
    state: str
    branch: str
    base_branch: str | None
    commit_sha: str
    created_at: datetime


class CiOut(BaseModel):
    tokens: list[TokenOut]
    runs: list[RunOut]


class Started(BaseModel):
    audit_id: UUID
    url: str


class GateFinding(BaseModel):
    id: UUID
    title: str
    severity: str
    verification: str
    agent: str
    subject: str | None
    why: str


class GateOut(BaseModel):
    audit_id: UUID
    url: str
    state: str
    # Null while the audit runs. See ci/gate.py for what each one means.
    verdict: Literal["pass", "fail", "inconclusive", "recorded"] | None
    threshold: str
    branch: str
    base_branch: str | None
    baseline_commit: str | None
    reasons: list[str]
    blocking: list[GateFinding]
    other_new: list[GateFinding]


# --- for people -----------------------------------------------------------------------------------


def _application(db: Session, caller: Caller, application_id: UUID) -> Application:
    application = db.scalar(
        select(Application).where(
            Application.id == application_id, Application.workspace_id == caller.workspace_id
        )
    )
    if application is None:
        raise not_found("Application")
    return application


def _log(db: Session, caller: Caller, action: str, application: Application, **detail) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        subject=("application", application.id),
        **detail,
    )


def _usable():
    return CiToken.revoked_at.is_(None), CiToken.expires_at > datetime.now(UTC)


@router.get("/applications/{application_id}/ci")
def ci_overview(application_id: UUID, caller: CanView, db: Db) -> CiOut:
    application = _application(db, caller, application_id)
    tokens = db.scalars(
        select(CiToken)
        .where(CiToken.application_id == application.id, *_usable())
        .order_by(CiToken.created_at)
    ).all()
    runs = db.execute(
        select(CiRun, Audit)
        .join(Audit, Audit.id == CiRun.audit_id)
        .where(CiRun.application_id == application.id)
        .order_by(Audit.created_at.desc())
        .limit(10)
    )
    return CiOut(
        tokens=[TokenOut.model_validate(t) for t in tokens],
        runs=[
            RunOut(
                audit_id=a.id,
                state=a.state,
                branch=r.branch,
                base_branch=r.base_branch,
                commit_sha=r.commit_sha,
                created_at=a.created_at,
            )
            for r, a in runs
        ],
    )


@router.post("/applications/{application_id}/ci/tokens", status_code=201)
def create_token(application_id: UUID, body: TokenInput, caller: CanManage, db: Db) -> NewToken:
    application = _application(db, caller, application_id)
    active = db.scalars(
        select(CiToken.id).where(CiToken.application_id == application.id, *_usable())
    ).all()
    if len(active) >= MAX_TOKENS:
        raise AppError(409, "too_many_tokens", "Revoke a token you no longer use first.")
    secret = PREFIX + new_session_token()
    token = CiToken(
        workspace_id=caller.workspace_id,
        application_id=application.id,
        name=body.name,
        token_hash=digest(secret),
        created_by=caller.user.id,
        expires_at=datetime.now(UTC) + timedelta(days=body.days),
    )
    db.add(token)
    _log(db, caller, "ci.token_created", application, name=body.name)
    db.commit()
    db.refresh(token)
    return NewToken(**TokenOut.model_validate(token).model_dump(), token=secret)


@router.delete("/applications/{application_id}/ci/tokens/{token_id}", status_code=204)
def revoke_token(application_id: UUID, token_id: UUID, caller: CanManage, db: Db) -> None:
    application = _application(db, caller, application_id)
    token = db.scalar(
        select(CiToken).where(
            CiToken.id == token_id, CiToken.application_id == application.id, *_usable()
        )
    )
    if token is None:
        raise not_found("Token")
    token.revoked_at = datetime.now(UTC)
    _log(db, caller, "ci.token_revoked", application, name=token.name)
    db.commit()


# --- for builds -----------------------------------------------------------------------------------


def current_token(db: Db, authorization: Annotated[str, Header()] = "") -> CiToken:
    scheme, _, secret = authorization.partition(" ")
    token = None
    if scheme.lower() == "bearer" and secret.startswith(PREFIX):
        token = db.scalar(
            select(CiToken).where(CiToken.token_hash == digest(secret.strip()), *_usable())
        )
    if token is None:
        raise AppError(401, "bad_token", "This CI token is not valid. It may have expired.")
    return token


Token = Annotated[CiToken, Depends(current_token)]


@router.post("/ci/audits", status_code=201)
def start_ci_audit(
    request: Request,
    file: Annotated[UploadFile, File()],
    branch: Annotated[Branch, Form()],
    commit: Annotated[Commit, Form()],
    token: Token,
    db: Db,
    settings: Config,
    store: Store,
    base_branch: Annotated[Branch | None, Form()] = None,
) -> Started:
    """Audit the submitted code only. The application's own sources, and any live site among them,
    are left out: they do not show this change."""
    if not file.size:
        raise AppError(422, "empty_file", "The file is empty.", "file")
    if file.size > settings.max_archive_bytes:
        limit = settings.max_archive_bytes // 1048576
        raise AppError(413, "too_large", f"The limit is {limit} MB.", "file")
    intake.inspect_archive(file.file)
    application = db.scalar(
        select(Application).where(Application.id == token.application_id).with_for_update()
    )
    if application is None:
        raise not_found("Application")
    audits.refuse_if_running(db, application)
    quotas.take_storage(db, settings, token.workspace_id, file.size)

    baseline = None
    if base_branch:
        baseline = db.scalar(
            select(Audit.id)
            .join(CiRun, CiRun.audit_id == Audit.id)
            .where(
                CiRun.application_id == application.id,
                CiRun.branch == base_branch,
                CiRun.base_branch.is_(None),  # a pull request is never a baseline
                Audit.state == "complete",
            )
            .order_by(Audit.created_at.desc())
            .limit(1)
        )
    stored = store.put(f"{token.workspace_id}/{uuid4()}", file.file)
    try:
        audit = audits.queue(
            db,
            settings,
            application,
            snapshot=[
                {
                    "source_id": None,
                    "kind": "archive",
                    "label": LABEL,
                    "storage_key": stored.key,
                    "sha256": stored.sha256,
                    "commit_sha": commit,
                    "locator": None,
                    "host": None,
                }
            ],
            trigger="ci",
            requested_by=None,
        )
        db.add(
            CiRun(
                audit_id=audit.id,
                workspace_id=token.workspace_id,
                application_id=application.id,
                token_id=token.id,
                branch=branch,
                commit_sha=commit,
                base_branch=base_branch,
                baseline_audit_id=baseline,
                storage_key=stored.key,
                size_bytes=stored.size,
            )
        )
        token.last_used_at = datetime.now(UTC)
        record(
            db,
            "ci.audit_started",
            workspace_id=token.workspace_id,
            actor_id=None,
            actor_email=None,
            ip=client_ip(request),
            subject=("audit", audit.id),
            application_id=str(application.id),
            token=token.name,
            branch=branch,
        )
        old = _replaced_archives(db, application.id, keep=audit.id)
        db.commit()
    except BaseException:
        db.rollback()
        store.delete(stored.key)
        raise
    for key in old:
        store.delete(key)
    return Started(audit_id=audit.id, url=f"{settings.web_url}/audits/{audit.id}")


def _replaced_archives(db: Session, application_id: UUID, keep: UUID) -> list[str]:
    """Code from earlier runs is not needed once their audits have ended. The findings stay."""
    ended = select(Audit.id).where(
        Audit.application_id == application_id, Audit.state.not_in(ACTIVE_STATES)
    )
    mine = (CiRun.storage_key.is_not(None), CiRun.audit_id != keep, CiRun.audit_id.in_(ended))
    keys = list(db.scalars(select(CiRun.storage_key).where(*mine)))
    db.execute(update(CiRun).where(*mine).values(storage_key=None, size_bytes=0))
    return [k for k in keys if k]


@router.get("/ci/audits/{audit_id}/gate")
def gate_verdict(
    audit_id: UUID,
    token: Token,
    db: Db,
    settings: Config,
    threshold: Literal["low", "medium", "high", "critical"] = "high",
) -> GateOut:
    run = db.scalar(
        select(CiRun).where(
            CiRun.audit_id == audit_id, CiRun.application_id == token.application_id
        )
    )
    audit = db.get(Audit, audit_id) if run else None
    if run is None or audit is None:
        raise not_found("Audit")
    baseline = db.get(CiRun, run.baseline_audit_id) if run.baseline_audit_id else None
    result: dict[str, Any] = gate.verdict(db, run, audit, threshold)
    return GateOut(
        audit_id=audit.id,
        url=f"{settings.web_url}/audits/{audit.id}",
        state=audit.state,
        threshold=threshold,
        branch=run.branch,
        base_branch=run.base_branch,
        baseline_commit=baseline.commit_sha if baseline else None,
        **result,
    )
