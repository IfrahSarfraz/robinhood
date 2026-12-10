"""Consistent error JSON: {error, message, field?}."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.llm.base import LLMError, LLMRateLimited

logger = logging.getLogger("robinhood.errors")


class AppError(Exception):
    """Domain error rendered as {error, message, field?} (+ optional extra keys)."""

    def __init__(self, status_code: int, error: str, message: str, field: str | None = None,
                 **extra):
        super().__init__(message)
        self.status_code = status_code
        self.error = error
        self.message = message
        self.field = field
        self.extra = extra

    def body(self) -> dict:
        d: dict = {"error": self.error, "message": self.message}
        if self.field:
            d["field"] = self.field
        d.update(self.extra)
        return d


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(exc.body(), status_code=exc.status_code)

    @app.exception_handler(LLMError)
    async def _llm_error(_: Request, exc: LLMError):
        limited = isinstance(exc, LLMRateLimited)
        return JSONResponse({"error": "gemini_rate_limited" if limited else "llm_unavailable",
                             "message": "Gemini is temporarily unavailable or over quota. Check the API key, model access, and rate limits, then try again."},
                            status_code=429 if limited else 503)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errs = exc.errors()
        first = errs[0] if errs else {}
        loc = [str(x) for x in first.get("loc", []) if x not in ("body", "query", "path")]
        body = {"error": "validation_error", "message": str(first.get("msg", "Invalid input"))}
        if loc:
            body["field"] = ".".join(loc)
        return JSONResponse(body, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        codes = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}
        return JSONResponse({"error": codes.get(exc.status_code, "http_error"),
                             "message": str(exc.detail)}, status_code=exc.status_code)

    @app.exception_handler(RateLimitExceeded)
    async def _rate(_: Request, exc: RateLimitExceeded):
        return JSONResponse({"error": "rate_limited",
                             "message": "Too many requests. Please slow down and try again shortly."},
                            status_code=429)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        logger.error("Unhandled error type=%s", type(exc).__name__)  # no PII / no message
        return JSONResponse({"error": "internal_error",
                             "message": "Something went wrong on our side."}, status_code=500)
