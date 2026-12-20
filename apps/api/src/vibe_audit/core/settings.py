from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VIBE_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str
    storage_root: Path = Path(".data/objects")
    allowed_origins: list[str] = ["http://localhost:3000"]

    session_days: int = 14
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536

    login_window_minutes: int = 15
    login_max_per_email_and_ip: int = 8
    login_max_per_ip: int = 40
    login_max_per_email: int = 100
    registrations_max_per_ip: int = 20

    max_archive_bytes: int = 50 * MB
    max_document_bytes: int = 10 * MB
    max_sources_per_application: int = 50

    github_api_url: str = "https://api.github.com"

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
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
