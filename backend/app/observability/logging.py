"""Request correlation and credential-safe configurable Python logging."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import time
from datetime import datetime, timezone

from app.core.config import settings


request_id_context: contextvars.ContextVar[str] = contextvars.ContextVar("sqms_request_id", default="-")
_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+"),
    re.compile(r"(?i)(password|secret|token|ticket|credential)(\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(redis(?:s)?://)[^\s/@:]+:[^\s/@]+@"),
    re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://)[^\s/@:]+:[^\s/@]+@"),
)


def redact_message(value: str) -> str:
    clean = value
    for pattern in _SECRET_PATTERNS:
        if "authorization" in pattern.pattern.lower():
            clean = pattern.sub(r"\1[REDACTED]", clean)
        elif "redis" in pattern.pattern.lower():
            clean = pattern.sub(r"\1[REDACTED]@", clean)
        elif "postgres" in pattern.pattern.lower():
            clean = pattern.sub(r"\1[REDACTED]@", clean)
        else:
            clean = pattern.sub(r"\1\2[REDACTED]", clean)
    return clean


class CorrelationAndRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_context.get()
        if not getattr(record, "_sqms_redacted", False):
            record.msg = redact_message(record.getMessage())
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record._sqms_redacted = True
        return True


class UTCFormatter(logging.Formatter):
    converter = time.gmtime


class StructuredJSONFormatter(logging.Formatter):
    _allowed_fields = ("http_method", "http_route", "http_status", "duration_seconds", "outcome", "exception_type")

    def format(self, record: logging.LogRecord) -> str:
        component = record.name.removeprefix("app.").split(".", 1)[0]
        body = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "component": component,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": redact_message(record.getMessage()),
        }
        for field in self._allowed_fields:
            if hasattr(record, field):
                body[field] = getattr(record, field)
        return json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str)


def configure_logging() -> None:
    """Apply formatting to existing handlers without duplicating them."""
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    formatter: logging.Formatter
    if settings.STRUCTURED_LOGGING:
        formatter = StructuredJSONFormatter()
    else:
        formatter = UTCFormatter("%(asctime)sZ %(levelname)s %(name)s [%(request_id)s] %(message)s", "%Y-%m-%dT%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for handler in root.handlers:
        handler.setFormatter(formatter)
        if not any(isinstance(item, CorrelationAndRedactionFilter) for item in handler.filters):
            handler.addFilter(CorrelationAndRedactionFilter())


def valid_or_new_request_id(value: str | None) -> str:
    if value and len(value) <= 64 and re.fullmatch(r"[A-Za-z0-9._-]+", value):
        return value
    import uuid

    return uuid.uuid4().hex
