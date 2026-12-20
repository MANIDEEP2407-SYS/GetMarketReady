from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """An expected failure with a message that is safe to show to the user."""

    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field


def not_found(what: str) -> AppError:
    # Also returned to non-members, so that resource IDs cannot be probed.
    return AppError(404, "not_found", f"{what} not found.")


def _body(code: str, message: str, fields: dict[str, str] | None = None) -> dict:
    return {"error": {"code": code, "message": message, "fields": fields or {}}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        fields = {exc.field: exc.message} if exc.field else None
        return JSONResponse(_body(exc.code, exc.message, fields), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Input values are left out: they can contain passwords.
        fields: dict[str, str] = {}
        for err in exc.errors():
            path = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path"))
            fields.setdefault(path or "request", err["msg"].removeprefix("Value error, "))
        return JSONResponse(
            jsonable_encoder(_body("invalid_input", "Some fields need attention.", fields)),
            status_code=422,
        )
