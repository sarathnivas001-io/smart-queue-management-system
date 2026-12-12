"""Catalog-backed Prometheus exposition validation for internal scrape evidence."""

from __future__ import annotations

import re
from pathlib import Path

from prometheus_client.parser import text_string_to_metric_families


_CATALOG = Path(__file__).resolve().parents[2].parent / "monitoring" / "METRIC_CATALOG.md"
_SECRET_PATTERNS = (
    re.compile(r"(?i)authorization\s*[:=]\s*bearer\s+[^\s,;\"]+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)(?:redis|rediss|postgres(?:ql)?(?:\+\w+)?)://[^\s/@:]+:[^\s/@]+@"),
    re.compile(r"(?i)(?:password|passwd|secret|access_token|jwt|ticket|credential)\s*[:=]\s*[^\s,;\"]+"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}\b"),
)
_BOUNDED_VALUES = {
    "method": {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "OTHER"},
    "status_class": {"1xx", "2xx", "3xx", "4xx", "5xx"},
    "bucket": {"login", "authenticated-read", "admin-mutation", "order-create", "websocket", "other"},
    "operation": {"ping", "health", "pubsub_subscribe", "pubsub_read", "reconnect_ping", "publish", "ticket_consume", "rate_limit", "other"},
    "reason": {"invalid_or_expired", "subject_mismatch", "recent_auth_required", "subject_not_found", "inactive_user", "missing_ticket", "invalid_ticket", "invalid_subject", "replay", "user_not_found", "assignment_denied", "rate_limited", "rate_limit_unavailable", "origin_denied", "other", "price_changed", "unavailable_item", "idempotency_conflict", "invalid_key", "invalid_order", "inactive_session", "not_found", "inactive_resource", "integrity_error"},
    "category": {"connected", "ping", "pong", "error", "unknown", "order", "queue", "session", "assignment", "other"},
    "outcome": {"success", "invalid_credentials", "rate_limited", "dependency_unavailable", "error", "allowed", "rejected", "unavailable", "cancelled", "commit", "rollback", "completed", "exception", "accepted"},
    "from_status": {"PENDING", "PLACED", "IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED", "CANCELLED"},
    "to_status": {"PENDING", "PLACED", "IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED", "CANCELLED"},
    "disconnect_reason": {"normal", "client_disconnect", "server_shutdown", "send_failure", "other"},
}
_METRIC_REASON_VALUES = {
    "sqms_websocket_disconnects_total": {"normal", "unexpected", "authorization", "shutdown", "delivery_failure"},
    "sqms_websocket_ticket_rejections_total": {"missing_ticket", "invalid_ticket", "invalid_subject", "replay", "user_not_found", "inactive_user", "assignment_denied", "authorization_unavailable", "rate_limited", "rate_limit_unavailable", "origin_denied", "other"},
    "sqms_authentication_token_rejections_total": {"invalid_or_expired", "subject_mismatch", "recent_auth_required", "subject_not_found", "inactive_user"},
    "sqms_order_rejections_total": {"price_changed", "unavailable_item", "idempotency_conflict", "invalid_key", "invalid_order", "inactive_session", "not_found", "inactive_resource", "integrity_error", "other"},
}
_ROUTE_RE = re.compile(r"^/(?:[A-Za-z0-9_-]+|\{[A-Za-z_][A-Za-z0-9_]*\})(?:/(?:[A-Za-z0-9_-]+|\{[A-Za-z_][A-Za-z0-9_]*\}))*/*$")


def catalog_schema(catalog_path: Path | None = None) -> dict[str, set[str]]:
    path = catalog_path or _CATALOG
    schema: dict[str, set[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `sqms_"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        name = cells[0].strip("`")
        labels = set(re.findall(r"`([a-z_]+)`", cells[2]))
        schema[name] = labels
    return schema


def _base_metric(sample_name: str, catalog: dict[str, set[str]]) -> str:
    if sample_name in catalog:
        return sample_name
    if sample_name.endswith("_created"):
        counter_base = sample_name[:-len("_created")]
        if counter_base + "_total" in catalog:
            return counter_base + "_total"
    for suffix in ("_bucket", "_sum", "_count", "_created"):
        if sample_name.endswith(suffix) and sample_name[:-len(suffix)] in catalog:
            return sample_name[:-len(suffix)]
    return sample_name


def _validate_labels(base: str, sample_name: str, labels: dict[str, str], catalog: dict[str, set[str]]) -> None:
    allowed_labels = catalog[base] | ({"le"} if sample_name.endswith("_bucket") else set())
    if set(labels) != allowed_labels:
        raise ValueError(f"Unexpected labels for {base}: {sorted(labels)}")
    for label, value in labels.items():
        if label == "le":
            if value != "+Inf":
                float(value)
            continue
        if label == "route":
            segments = [segment for segment in value.strip("/").split("/") if segment]
            if value not in {"/", "unmatched"} and (
                len(value) > 128 or not _ROUTE_RE.fullmatch(value) or any(segment.isdigit() for segment in segments)
            ):
                raise ValueError("HTTP route label is not a bounded route template.")
        elif label == "reason":
            allowed = _METRIC_REASON_VALUES.get(base, _BOUNDED_VALUES["reason"])
            if value not in allowed:
                raise ValueError(f"Unbounded or unapproved value for {base}.{label}.")
        elif label in _BOUNDED_VALUES and value not in _BOUNDED_VALUES[label]:
            raise ValueError(f"Unbounded or unapproved value for label {label}.")
        elif label not in _BOUNDED_VALUES:
            raise ValueError(f"No bounded-value policy for label {label}.")


def validate_metric_samples(samples: dict[str, dict[str, float]], catalog_path: Path | None = None) -> None:
    import json
    catalog = catalog_schema(catalog_path)
    serialized = json.dumps(samples)
    for pattern in _SECRET_PATTERNS:
        if pattern.search(serialized):
            raise ValueError("Sensitive value detected in captured metric samples.")
    for sample_name, series in samples.items():
        base = _base_metric(sample_name, catalog)
        if base not in catalog:
            raise ValueError(f"Metric is absent from catalog: {sample_name}")
        for raw_labels in series:
            _validate_labels(base, sample_name, json.loads(raw_labels), catalog)


def validate_exposition(exposition: str, catalog_path: Path | None = None) -> None:
    catalog = catalog_schema(catalog_path)
    if not catalog:
        raise ValueError("Metrics catalog is unavailable or empty.")
    for pattern in _SECRET_PATTERNS:
        if pattern.search(exposition):
            raise ValueError("Sensitive value detected in Prometheus exposition.")
    for family in text_string_to_metric_families(exposition):
        for sample in family.samples:
            base = _base_metric(sample.name, catalog)
            if base not in catalog:
                if sample.name.startswith("sqms_"):
                    raise ValueError(f"Metric is absent from catalog: {sample.name}")
                continue
            _validate_labels(base, sample.name, dict(sample.labels), catalog)
