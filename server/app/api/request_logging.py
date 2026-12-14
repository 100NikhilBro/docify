"""Correlate HTTP requests without buffering streaming responses."""

import logging
import time
from uuid import uuid4

from starlette.datastructures import MutableHeaders

from app.logging_utils import get_logger, log_event, log_exception, request_id
from app.tracing import mark_trace_error, request_span

HEADER = "X-Request-ID"
logger = get_logger("docify.http")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


class RequestLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        correlation_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = correlation_id
        token = request_id.set(correlation_id)
        started = time.perf_counter()
        status = None
        complete = False
        failed = False
        method = scope["method"] if scope["method"] in METHODS else "OTHER"

        def fields():
            route = getattr(scope.get("route"), "path", None)
            return {
                "method": method,
                "route": route or ("<preflight>" if method == "OPTIONS" else "<unmatched>"),
                "status_code": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            }

        async def send_response(message):
            nonlocal status, complete
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = correlation_id
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                complete = True
                log_event(logger, "http.request.complete", **fields())

        try:
            with request_span(method, scope["path"], correlation_id) as span:
                try:
                    await self.app(scope, receive, send_response)
                finally:
                    if span is not None and span.is_recording():
                        span.set_attribute("docify.response_completed", complete)
                        span.set_attribute("http.response.status_code", status or 500)
                        if not complete or (status is not None and status >= 500):
                            mark_trace_error()
        except Exception as error:
            failed = True
            if status is None:
                status = 500
            log_exception(logger, "http.request", error, response_completed=complete, **fields())
            raise
        finally:
            if not complete and not failed:
                log_event(logger, "http.request.incomplete", level=logging.WARNING, **fields())
            request_id.reset(token)
