"""FastAPI app factory — the `KtorConfig` equivalent.

Takes the list of controllers assembled by the composition root and mounts
each one. Also installs the domain-exception handlers and the outermost
request-id middleware that owns the boundary records.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from shougong.httpapi.controller.base import IController
from shougong.usecase.commons.exceptions import (
    ConflictError,
    DomainError,
    InvalidArgumentError,
    ResourceNotFoundError,
    ValidationError,
)
from shougong.usecase.commons.logging import get_logger
from shougong.usecase.commons.request_context import (
    REQUEST_ID_HEADER,
    bind_request_id,
    current_request_id,
    reset_request_id,
    resolve_request_id,
)
from shougong.usecase.hanzihero.model import (
    HanziHeroAuthenticationError,
    HanziHeroNotConnectedError,
    HanziHeroSessionExpiredError,
    HanziHeroUnavailableError,
)
from shougong.usecase.reading.model import ReadingGenerationError

_log = get_logger(__name__)

type Lifespan = AbstractAsyncContextManager[None]

# Fallback codes for responses produced by a framework layer that never reaches
# a domain handler. A domain error handler sets `state.error_type` and wins.
_STATUS_ERROR_TYPES: dict[int, str] = {
    400: "invalid_argument",
    404: "resource_not_found",
    409: "conflict",
    # FastAPI's request-validation 422 is an argument error, not a domain error.
    422: "invalid_argument",
}


class RequestContextMiddleware:
    """Bind the request id before routing and own the 4xx WARN / 5xx ERROR records."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        token = bind_request_id(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        status_code: int | None = None
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self._app(scope, receive, send_with_request_id)
        except Exception as error:
            _log_5xx(scope, error)
            if response_started:
                raise
            response = JSONResponse(
                status_code=500,
                content={"code": "internal_error", "detail": "Internal Server Error"},
            )
            await response(scope, receive, send_with_request_id)
        else:
            if status_code is not None and 400 <= status_code < 500:
                _log_4xx(scope, status_code)
            elif status_code is not None and 500 <= status_code < 600:
                _log_5xx_response(scope, status_code)
        finally:
            reset_request_id(token)


def _request_attributes(scope: Scope, status_code: int) -> dict[str, object]:
    attributes: dict[str, object] = {
        "http.request.method": scope.get("method", ""),
        "http.response.status_code": status_code,
        "request.id": current_request_id(),
    }
    route = scope.get("route")
    route_path = getattr(route, "path_format", None) or getattr(route, "path", None)
    if route_path:
        attributes["http.route"] = route_path
    else:
        attributes["url.path"] = scope.get("path", "")
    return {key: value for key, value in attributes.items() if value is not None}


def _log_4xx(scope: Scope, status_code: int) -> None:
    state = scope.get("state") or {}
    error_type = state.get("error_type") or _STATUS_ERROR_TYPES.get(status_code, f"http_{status_code}")
    _log.warning(
        "http.request.failed",
        **{**_request_attributes(scope, status_code), "error.type": error_type},
    )


def _log_5xx(scope: Scope, error: Exception) -> None:
    _log.error(
        "http.request.failed",
        exc_info=error,
        **{**_request_attributes(scope, 500), "error.type": type(error).__name__},
    )


def _log_5xx_response(scope: Scope, status_code: int) -> None:
    state = scope.get("state") or {}
    error_type = state.get("error_type") or f"http_{status_code}"
    attributes = {**_request_attributes(scope, status_code), "error.type": error_type}
    error = state.get("error_exception")
    if error is not None:
        _log.error("http.request.failed", exc_info=error, **attributes)
        return
    _log.error("http.request.failed", **attributes)


def install_request_context_middleware(app: FastAPI) -> None:
    """Add the outermost middleware after instrumentation; last added wins."""
    app.add_middleware(RequestContextMiddleware)


def build_app(
    controllers: Sequence[IController],
    *,
    lifespan: object | None = None,
) -> FastAPI:
    app = FastAPI(title="shougong", lifespan=lifespan)  # type: ignore[arg-type]

    for controller in controllers:
        _log.info("route.init", controller=type(controller).__name__)
        app.include_router(controller.router())

    _install_exception_handlers(app)
    return app


def _install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ResourceNotFoundError)
    async def _not_found(request: Request, exc: ResourceNotFoundError) -> JSONResponse:
        return _problem(request, 404, "resource_not_found", str(exc))

    @app.exception_handler(InvalidArgumentError)
    async def _invalid(request: Request, exc: InvalidArgumentError) -> JSONResponse:
        return _problem(request, 400, "invalid_argument", str(exc))

    @app.exception_handler(ValidationError)
    async def _validation(request: Request, exc: ValidationError) -> JSONResponse:
        return _problem(request, 422, "validation_error", str(exc))

    @app.exception_handler(ConflictError)
    async def _conflict(request: Request, exc: ConflictError) -> JSONResponse:
        return _problem(request, 409, "conflict", str(exc))

    @app.exception_handler(HanziHeroAuthenticationError)
    async def _hanzihero_authentication(request: Request, exc: HanziHeroAuthenticationError) -> JSONResponse:
        return _problem(request, 400, "hanzihero_authentication_failed", str(exc))

    @app.exception_handler(HanziHeroNotConnectedError)
    async def _hanzihero_not_connected(request: Request, exc: HanziHeroNotConnectedError) -> JSONResponse:
        return _problem(request, 409, "hanzihero_not_connected", str(exc))

    @app.exception_handler(HanziHeroSessionExpiredError)
    async def _hanzihero_session_expired(request: Request, exc: HanziHeroSessionExpiredError) -> JSONResponse:
        return _problem(request, 409, "hanzihero_reconnect_required", str(exc))

    @app.exception_handler(HanziHeroUnavailableError)
    async def _hanzihero_unavailable(request: Request, exc: HanziHeroUnavailableError) -> JSONResponse:
        return _problem(request, 502, "hanzihero_unavailable", str(exc), error=exc)

    @app.exception_handler(ReadingGenerationError)
    async def _reading_generation(request: Request, exc: ReadingGenerationError) -> JSONResponse:
        return _problem(request, 502, exc.code.value, str(exc), error=exc)

    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError) -> JSONResponse:
        return _problem(request, 422, "domain_error", str(exc))


def _problem(request: Request, status: int, code: str, detail: str, *, error: Exception | None = None) -> JSONResponse:
    request.state.error_type = code
    if error is not None:
        request.state.error_exception = error
    return JSONResponse(status_code=status, content={"code": code, "detail": detail})
