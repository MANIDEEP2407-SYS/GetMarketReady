from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VIBE_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,  # settings hold keys and passwords; errors must not print them
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str
    # Per process, and also how many requests one process works on at once. All API and worker
    # processes together must stay under PostgreSQL's max_connections (100 by default).
    database_pool_size: int = 15
    storage_driver: Literal["local", "s3"] = "local"
    storage_root: Path = Path(".data/objects")
    # S3 credentials come from the AWS SDK's own lookup, never from these settings.
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None  # for S3-compatible services
    # Encryption at rest: "id:base64key", newest first (core/crypto.py). Required in production.
    encryption_keys: SecretStr | None = None
    allowed_origins: list[str] = ["http://localhost:3000"]

    session_days: int = 14
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536

    login_window_minutes: int = 15
    login_max_per_email_and_ip: int = 8
    login_max_per_ip: int = 40
    login_max_per_email: int = 100
    registrations_max_per_ip: int = 20
    mfa_max_failures_per_day: int = 20
    mail_max_per_ip: int = 20
    mail_max_per_address: int = 4

    # Outgoing mail: "folder" writes .eml files, for development.
    mail_driver: Literal["none", "folder", "smtp"] = "none"
    mail_folder: Path = Path(".data/mail")
    mail_from: str = "Vibe Audit AI <no-reply@localhost>"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    # Where links in mail point. Defaults to the first allowed origin.
    public_url: str | None = None
    # Whether testing authorizations and invitations need a confirmed address. By default they do
    # when real mail is configured.
    require_verified_email: bool | None = None

    # Quotas per workspace.
    quota_members: int = 50
    quota_applications: int = 100
    quota_builder_projects: int = 50
    quota_audits_per_day: int = 50
    quota_storage_bytes: int = 2048 * MB
    quota_model_usd_30_days: float = 100.0
    invitations_max_per_day: int = 50

    max_archive_bytes: int = 50 * MB
    max_document_bytes: int = 10 * MB
    max_sources_per_application: int = 50

    github_api_url: str = "https://api.github.com"
    # Repository archives may only be downloaded from these hosts (GitHub redirects to codeload).
    github_download_hosts: list[str] = ["codeload.github.com"]
    max_repository_bytes: int = 100 * MB
    # Public repository archives are kept by repository and commit for this many days, so another
    # audit of the same commit needs no download. 0 turns this off.
    repository_cache_days: int = 7

    # Security agent. Vulnerability data comes from OSV (https://osv.dev), queried by exact version.
    osv_api_url: str = "https://api.osv.dev"
    osv_max_advisories: int = 100
    # Passive checks of live hosts: read-only requests, at most this many, this far apart.
    probe_max_requests: int = 40
    probe_min_interval_seconds: float = 0.5
    # Lets passive checks reach 127.0.0.1 over http, for local fixtures. Refused in production.
    probe_allow_loopback: bool = False
    # Functional agent: None uses Playwright's bundled Chromium, falling back to installed Chrome.
    browser_channel: str | None = None
    journey_step_timeout_ms: int = 10_000
    journey_max_seconds: int = 90
    max_journeys_per_audit: int = 20
    # Product agent: pages measured per audit, and the Core Web Vitals 'poor' thresholds.
    max_pages_per_audit: int = 8
    product_lcp_poor_ms: int = 4000
    product_cls_poor: float = 0.25

    # Where pg_dump and pg_restore are, if not on the PATH (vibe_audit/ops.py).
    postgres_bin: Path | None = None

    # Background work
    worker_poll_seconds: float = 1.0
    job_lease_seconds: int = 120
    audit_max_seconds: int = 45 * 60

    # Source analysis reads at most this much, and skips files above the per-file limit.
    analysis_max_file_bytes: int = 1 * MB
    analysis_max_total_bytes: int = 200 * MB

    # Language model. "none" disables every model call; audits still run without one.
    # Credentials come from the Anthropic SDK's own lookup (ANTHROPIC_API_KEY or `ant auth login`)
    # and are never read or logged by this application.
    model_provider: Literal["none", "anthropic"] = "none"
    model_name: str = "claude-opus-5-5"
    model_effort: Literal["low", "medium", "high"] = "medium"
    audit_model_budget_usd: float = 0.50

    # Application Builder: generated files are stored and audited, never executed here.
    builder_model_budget_usd: float = 3.00
    builder_max_files: int = 40
    builder_max_file_bytes: int = 100_000
    builder_max_total_bytes: int = 600_000
    # Each version is a person's request; this bounds how many a project can have.
    builder_max_checkpoints: int = 30
    builder_max_output_tokens: int = 32_000
    # Improvement cycles (M8). Each cycle needs a person to choose findings and approve a fix.
    improvement_max_cycles: int = 20
    improvement_max_findings: int = 25

    @property
    def web_url(self) -> str:
        return (self.public_url or self.allowed_origins[0]).rstrip("/")

    @property
    def verified_email_required(self) -> bool:
        if self.require_verified_email is None:
            return self.mail_driver == "smtp"
        return self.require_verified_email

    @property
    def secure_cookies(self) -> bool:
        return self.environment == "production"

    @property
    def session_cookie(self) -> str:
        # The __Host- prefix makes browsers refuse the cookie unless it is Secure and host-only.
        return "__Host-vibe_session" if self.secure_cookies else "vibe_session"

    @model_validator(mode="after")
    def _production_is_strict(self) -> "Settings":
        if self.environment == "production" and any(
            not origin.startswith("https://") for origin in self.allowed_origins
        ):
            raise ValueError("production allowed_origins must all be https")
        if self.environment == "production" and self.probe_allow_loopback:
            raise ValueError("probe_allow_loopback is for local development and tests only")
        if self.environment == "production" and not self.encryption_keys:
            raise ValueError("production needs encryption_keys")
        if self.storage_driver == "s3" and not self.s3_bucket:
            raise ValueError("the s3 storage driver needs s3_bucket")
        if self.mail_driver == "smtp" and not self.smtp_host:
            raise ValueError("the smtp mail driver needs smtp_host")
        if self.environment == "production":
            if self.mail_driver == "folder" or self.smtp_security == "none":
                raise ValueError("production mail must use smtp with starttls or tls")
            if self.public_url and not self.public_url.startswith("https://"):
                raise ValueError("production public_url must be https")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
