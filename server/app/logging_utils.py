"""Structured application logs with request-local correlation."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_configured = False


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event_name", record.getMessage()),
        }
        payload.update(getattr(record, "event_fields", {}))
        if correlation_id := request_id.get():
            payload["request_id"] = correlation_id
        return json.dumps(payload, ensure_ascii=True)


def get_logger(name: str = "docify") -> logging.Logger:
    global _configured
    if not _configured:
        root = logging.getLogger("docify")
        if not root.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(JsonLogFormatter())
            root.addHandler(handler)
            root.setLevel(logging.INFO)
            root.propagate = False
        _configured = True
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, *, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra={"event_name": event, "event_fields": fields})


def log_exception(logger: logging.Logger, stage: str, exc: BaseException, **fields) -> None:
    log_event(logger, f"{stage}.failed", level=logging.ERROR, error_type=type(exc).__name__, **fields)
