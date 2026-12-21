from fastapi import APIRouter, FastAPI
from sqlalchemy import text

from vibe_audit.activity.routes import router as activity
from vibe_audit.applications.routes import router as applications
from vibe_audit.audits.routes import router as audits
from vibe_audit.builder.routes import router as builder
from vibe_audit.capabilities.registry import router as capabilities
from vibe_audit.ci.routes import router as ci
from vibe_audit.core import registry  # noqa: F401  (loads every model)
from vibe_audit.core.crypto import get_key_ring
from vibe_audit.core.errors import install_error_handlers
from vibe_audit.core.http import BodyLimit, OriginCheck, SecurityHeaders
from vibe_audit.core.settings import MB, get_settings
from vibe_audit.identity.access import Db
from vibe_audit.identity.account import router as account
from vibe_audit.identity.routes import router as auth
from vibe_audit.identity.workspaces import router as workspaces
from vibe_audit.improvements.routes import router as improvements


def create_app() -> FastAPI:
    settings = get_settings()
    get_key_ring()  # a malformed key stops the server here, not at the first upload
    docs = settings.environment != "production"
    app = FastAPI(
        title="Vibe Audit AI API",
        version="0.1.0",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    install_error_handlers(app)

    # The last middleware added runs first.
    app.add_middleware(
        BodyLimit, default_bytes=1 * MB, upload_bytes=settings.max_archive_bytes + 1 * MB
    )
    app.add_middleware(OriginCheck, allowed_origins=settings.allowed_origins)
    app.add_middleware(SecurityHeaders)

    api = APIRouter(prefix="/api/v1")
    for router in (
        auth,
        account,
        workspaces,
        applications,
        audits,
        builder,
        improvements,
        ci,
        activity,
        capabilities,
    ):
        api.include_router(router)

    @api.get("/health", tags=["health"])
    def health(db: Db) -> dict[str, str]:
        db.execute(text("select 1"))
        return {"status": "ok"}

    app.include_router(api)
    return app
