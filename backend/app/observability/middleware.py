"""HTTP request metrics and correlation middleware helpers."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time

from fastapi import Request
from starlette.responses import Response
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import settings
from app.core.proxy import request_client_ip
from app.observability.logging import request_id_context, valid_or_new_request_id
from app.observability.metrics import (
    HTTP_REQUESTS,
    HTTP_REQUEST_DURATION,
    HTTP_REQUESTS_IN_PROGRESS,
)

logger = logging.getLogger(__name__)

_EXCLUDED_PATHS = {"/metrics", "/health", "/health/live", "/health/ready", "/health/db"}


def normalized_route(request: Request) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    route_regex = getattr(route, "path_regex", None)
    request_path = request.scope.get("path", "")
    if isinstance(template, str) and template.startswith("/"):
        if route_regex is not None and isinstance(request_path, str):
            starts = [index for index, character in enumerate(request_path) if character == "/"]
            for start in starts:
                if route_regex.fullmatch(request_path[start:]):
                    prefix = request_path[:start].rstrip("/")
                    return f"{prefix}{template}" or "/"
        return template
    return "unmatched"


def metrics_client_allowed(request: Request) -> bool:
    client_ip = request_client_ip(request)
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for raw_network in settings.METRICS_ALLOWED_NETWORKS:
        try:
            if address in ipaddress.ip_network(raw_network, strict=False):
                return True
        except ValueError:
            logger.error("Ignoring invalid METRICS_ALLOWED_NETWORKS entry")
    return False


async def request_observability_middleware(request: Request, call_next) -> Response:
    request_id = valid_or_new_request_id(request.headers.get("x-request-id"))
    token = request_id_context.set(request_id)
    request.state.request_id = request_id
    request_started = time.perf_counter()
    raw_method = request.method.upper()
    method = raw_method if raw_method in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"} else "OTHER"
    path = request.url.path
    measure = path not in _EXCLUDED_PATHS
    if measure:
        HTTP_REQUESTS_IN_PROGRESS.labels(method=method).inc()
    status_code = 500
    outcome = "exception"
    try:
        response = await call_next(request)
        status_code = response.status_code
        outcome = "completed"
        response.headers["X-Request-ID"] = request_id
        return response
    except asyncio.CancelledError:
        status_code = 499
        outcome = "cancelled"
        raise
    except SQLAlchemyTimeoutError as exc:
        logger.error("Database pool checkout timed out", extra={"exception_type": type(exc).__name__})
        raise
    except Exception as exc:
        logger.error("Unhandled request exception", extra={"exception_type": type(exc).__name__})
        raise
    finally:
        duration = time.perf_counter() - request_started
        route = normalized_route(request)
        if measure:
            status_class = f"{status_code // 100}xx"
            HTTP_REQUESTS.labels(method=method, route=route, status_class=status_class, outcome=outcome).inc()
            HTTP_REQUEST_DURATION.labels(method=method, route=route).observe(duration)
            HTTP_REQUESTS_IN_PROGRESS.labels(method=method).dec()
        if path not in {"/metrics"}:
            logger.info(
                "HTTP request completed",
                extra={"http_method": method, "http_route": route, "http_status": status_code,
                       "duration_seconds": round(duration, 6), "outcome": outcome},
            )
        request_id_context.reset(token)
