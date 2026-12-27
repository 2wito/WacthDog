import json
import logging
import math
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.modules.alerts.domain import AlertNotFound
from app.modules.telemetry.domain import (
    RateLimited,
    SensorAlreadyExists,
    SensorNotFound,
)
from app.modules.thresholds.domain import InvalidThresholds
from app.shared.errors import StorageUnavailable

logger = logging.getLogger(__name__)
Handler = Callable[[Request, Exception], Awaitable[Response]]


def add_error_handlers(app: FastAPI) -> None:
    """Translate expected errors. Anything else is a bug and stays a 500."""
    app.add_exception_handler(SensorNotFound, _respond(404, "Sensor not found"))
    app.add_exception_handler(AlertNotFound, _respond(404, "Alert not found"))
    app.add_exception_handler(
        SensorAlreadyExists, _respond(409, "Sensor already exists")
    )
    app.add_exception_handler(InvalidThresholds, _invalid_thresholds)
    app.add_exception_handler(StorageUnavailable, _storage_unavailable)
    app.add_exception_handler(RateLimited, _rate_limited)
    app.add_exception_handler(RequestValidationError, _invalid_request)


def _respond(status_code: int, detail: str) -> Handler:
    async def handler(request: Request, error: Exception) -> Response:
        return JSONResponse({"detail": detail}, status_code)

    return handler


async def _storage_unavailable(request: Request, error: Exception) -> Response:
    logger.error("Storage unavailable during %s: %s", request.method, error)
    return JSONResponse({"detail": "Storage is unavailable, try again later"}, 503)


async def _rate_limited(request: Request, error: Exception) -> Response:
    assert isinstance(error, RateLimited)
    retry_after = max(1, math.ceil(error.retry_after_s))
    return JSONResponse(
        {"detail": "Too many heartbeats"},
        429,
        headers={"Retry-After": str(retry_after)},
    )


async def _invalid_thresholds(request: Request, error: Exception) -> Response:
    assert isinstance(error, InvalidThresholds)
    content = {"detail": str(error), "problem": error.problem, "field": error.field}
    return JSONResponse(content, 422)


async def _invalid_request(request: Request, error: Exception) -> Response:
    """Like FastAPI's handler, but never repeats the input.

    The input may hold secrets, or values such as NaN that are not valid JSON.
    """
    assert isinstance(error, RequestValidationError)
    detail = [
        {"loc": problem["loc"], "msg": problem["msg"], "type": problem["type"]}
        for problem in error.errors()
    ]
    # json.dumps escapes everything outside ASCII, including broken Unicode.
    return Response(json.dumps({"detail": detail}), 422, media_type="application/json")
