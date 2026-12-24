"""FastAPI application factory."""

from __future__ import annotations

import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from starlette.exceptions import HTTPException
from starlette.responses import Response

from neocortex.api.deps import get_env, require_admin, require_operator
from neocortex.api.errors import (
    ApiError,
    ApiRoute,
    api_error_handler,
    domain_router,
    http_error_handler,
    not_found_body,
    unhandled_error_handler,
    validation_error_handler,
)
from neocortex.api.registry import ROUTE_MODULES, iter_route_modules
from neocortex.api.responses import ApiJSONResponse, json_response
from neocortex.obs import log_event

# Kept identical to the pre-FastAPI health payload.
_HEALTH_MODULES = ROUTE_MODULES

_CATCH_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


def _health_body(env: Any) -> dict[str, Any]:
    return {
        "ok": True,
        "service": "neocortex",
        "version": "0.1.0",
        "environment": getattr(env, "ENVIRONMENT", "unknown"),
        "framework": "workers-entrypoint",
        "routes": {
            "dispatch": "handle(request, env, path, method) -> Response | None",
            "modules": list(_HEALTH_MODULES),
        },
    }


class RequestLogMiddleware:
    """Pure ASGI: match and log the raw path, and leave bodies unstreamed."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw = scope.get("raw_path")
        if raw:
            scope["path"] = raw.decode("latin-1")
        started = time.perf_counter()
        status = 500

        async def send_logged(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                scope["response_started"] = True
            await send(message)

        try:
            await self.app(scope, receive, send_logged)
        finally:
            if not scope.get("skip_request_log"):
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                log_event(
                    "request",
                    method=scope["method"],
                    path=Request(scope).url.path,
                    status=status,
                    handler=scope.get("handler", "dispatch"),
                    duration_ms=duration_ms,
                )


def create_app() -> FastAPI:
    app = FastAPI(
        title="Neocortex API",
        default_response_class=ApiJSONResponse,
        redirect_slashes=False,
        docs_url=None,
        openapi_url=None,
        redoc_url=None,
    )
    app.router.route_class = ApiRoute

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    app.add_middleware(RequestLogMiddleware)

    docs = domain_router(auth=require_admin)

    @docs.get("/api/openapi.json", include_in_schema=False)
    async def openapi_json() -> Response:
        return json_response(app.openapi())

    @docs.get("/api/docs", include_in_schema=False)
    async def swagger_ui() -> Response:
        return get_swagger_ui_html(
            openapi_url="/api/openapi.json", title=app.title
        )

    app.include_router(docs)

    health = domain_router()

    @health.get("/health")
    @health.get("/api/health")
    async def health_check(request: Request) -> Response:
        request.scope["handler"] = "health"
        return json_response(_health_body(get_env(request)))

    spike = domain_router(auth=require_operator)

    @spike.post("/api/spike/workflow")
    async def spike_workflow(request: Request) -> Response:
        request.scope["handler"] = "spike_workflow"
        env = get_env(request)
        if not hasattr(env, "SPIKE_WORKFLOW"):
            return json_response(
                {"ok": False, "error": "SPIKE_WORKFLOW binding missing"},
                status=503,
            )
        instance = await env.SPIKE_WORKFLOW.create()
        instance_id = getattr(instance, "id", None)
        return json_response(
            {"ok": True, "instance_id": str(instance_id or instance)}
        )

    app.include_router(health)
    app.include_router(spike)
    for module in iter_route_modules():
        router = getattr(module, "router", None)
        if router is not None:
            app.include_router(router)

    @app.api_route("/{full_path:path}", methods=_CATCH_ALL_METHODS, include_in_schema=False)
    async def unmatched(request: Request, full_path: str) -> Response:
        path = request.url.path
        request.scope["handler"] = "api_404"
        headers: dict[str, str] = {}
        if path.startswith("/webhooks/"):
            headers["x-neocortex-unmatched"] = "1"
            request.scope["skip_request_log"] = True
        return json_response(not_found_body(path), status=404, headers=headers)

    return app


app = create_app()
