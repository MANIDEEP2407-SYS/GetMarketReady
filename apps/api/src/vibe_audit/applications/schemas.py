from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

from vibe_audit.applications.models import Environment

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Lines = Annotated[list[Line], Field(max_length=100)]
Prose = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
GitRef = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$")]


class ApplicationInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
    ]
    target_audience: Prose = ""
    main_purpose: Prose = ""
    environment: Environment = Environment.STAGING
    expected_features: Lines = []
    user_journeys: Lines = []
    external_services: Lines = []


class UrlSource(BaseModel):
    url: Annotated[str, Field(max_length=2000)]


class GithubSource(BaseModel):
    repository: Annotated[str, Field(max_length=300)]
    ref: GitRef | None = None


class AuthorizationInput(BaseModel):
    target_host: Annotated[str, Field(min_length=1, max_length=255)]
    statement_version: str
    accepted: Literal[True]
    valid_days: Annotated[int, Field(ge=1, le=90)] = 30


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RequirementOut(OrmModel):
    id: UUID
    kind: str
    text: str


class SourceOut(OrmModel):
    id: UUID
    kind: str
    label: str
    locator: str | None
    facts: dict[str, Any]
    sha256: str | None
    size_bytes: int | None
    created_at: datetime


class AuthorizationOut(OrmModel):
    id: UUID
    target_host: str
    statement: str
    granted_by_email: str
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class VerificationOut(OrmModel):
    id: UUID
    host: str
    token: str
    path: str = "/.well-known/vibe-audit.txt"
    verified_at: datetime | None
    last_checked_at: datetime | None
    last_error: str | None

    @computed_field
    @property
    def line(self) -> str:
        return f"vibe-audit-verification={self.token}"


class VerificationInput(BaseModel):
    target_host: Annotated[str, Field(min_length=1, max_length=255)]


class JourneyOut(OrmModel):
    id: UUID
    requirement_id: UUID | None
    name: str
    script: str
    writes: bool
    status: Literal["approved", "draft"]
    origin: Literal["user", "model"]
    created_at: datetime
    updated_at: datetime


class JourneyInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    script: Annotated[str, Field(min_length=1, max_length=5000)]
    requirement_id: UUID | None = None


class ApplicationSummary(BaseModel):
    id: UUID
    name: str
    description: str
    environment: str
    source_kinds: list[str]
    created_at: datetime


class ApplicationOut(OrmModel):
    id: UUID
    name: str
    description: str
    target_audience: str
    main_purpose: str
    environment: str
    created_at: datetime
    updated_at: datetime
    requirements: list[RequirementOut]
    sources: list[SourceOut]
    authorizations: list[AuthorizationOut]
    verifications: list[VerificationOut]
    journeys: list[JourneyOut]
