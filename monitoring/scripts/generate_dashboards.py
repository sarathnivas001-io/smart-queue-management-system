"""Generate reproducible Grafana dashboards from the Stage 12.1 metric catalog."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "grafana" / "dashboards"
DS = {"type": "prometheus", "uid": "sqms-prometheus"}
FILTER = 'environment=~"$environment",instance=~"$instance",process=~"$process"'


def query_panel(panel_id, title, expr, unit="short", kind="timeseries", description="", legend_format=None, range_query=True):
    if kind == "table":
        options = {"showHeader": True, "cellHeight": "sm", "sortBy": []}
    elif kind == "stat":
        options = {"colorMode": "value", "graphMode": "area", "justifyMode": "auto", "orientation": "auto", "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "textMode": "auto"}
    elif kind == "gauge":
        options = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "orientation": "auto", "showThresholdLabels": False, "showThresholdMarkers": True}
    else:
        options = {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True}, "tooltip": {"mode": "multi", "sort": "desc"}}
    if title in {"Application target availability", "Redis availability", "Pub/Sub subscriber connected"}:
        color = {"mode": "thresholds"}
        thresholds = {"mode": "absolute", "steps": [{"color": "red", "value": None}, {"color": "green", "value": 1}]}
        mappings = [{"type": "value", "options": {"0": {"text": "Unavailable", "color": "red"}, "1": {"text": "Available", "color": "green"}}}]
    else:
        color = {"mode": "thresholds" if kind in {"gauge", "stat"} else "palette-classic"}
        thresholds = {"mode": "absolute", "steps": [{"color": "green", "value": None}]}
        mappings = []
    if title in {"Pool utilization", "PostgreSQL pool utilization"}:
        thresholds = {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 0.8}, {"color": "red", "value": 0.95}]}
    if title == "HTTP 5xx rate":
        thresholds = {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 0.01}, {"color": "red", "value": 0.05}]}
    if title in {"HTTP P95 latency", "Request latency P95"}:
        thresholds = {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "yellow", "value": 0.5}, {"color": "red", "value": 1}]}
    panel = {
        "id": panel_id,
        "type": kind,
        "title": title,
        "description": description,
        "datasource": DS,
        "gridPos": {"x": ((panel_id - 1) % 2) * 12, "y": ((panel_id - 1) // 2) * 8, "w": 12, "h": 8},
        "fieldConfig": {"defaults": {"unit": unit, "color": color, "thresholds": thresholds, "mappings": mappings, "custom": {"drawStyle": "line", "lineInterpolation": "smooth", "lineWidth": 2, "fillOpacity": 12, "showPoints": "never", "spanNulls": False}}, "overrides": []},
        "options": options,
        "targets": [{"refId": "A", "expr": expr, "legendFormat": legend_format or "{{instance}} {{route}} {{method}} {{outcome}}", "range": range_query, "datasource": DS}],
    }
    if title == "Response status distribution":
        panel["fieldConfig"]["overrides"] = [
            {"matcher": {"id": "byName", "options": "2xx"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "green"}}]},
            {"matcher": {"id": "byName", "options": "4xx"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "yellow"}}]},
            {"matcher": {"id": "byName", "options": "5xx"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]},
        ]
    return panel


def text_panel(panel_id, title, text):
    p = query_panel(panel_id, title, "vector(0)", kind="text")
    p["options"] = {"mode": "markdown", "content": text}
    p.pop("targets", None)
    return p


def make_dashboard(uid, title, panels, extra_variables=()):
    panels = [dict(p, gridPos={"x": ((i - 1) % 2) * 12, "y": ((i - 1) // 2) * 8, "w": 12, "h": 8}) for i, p in enumerate(panels, 1)]
    def variable(name, label, query):
        return {"name": name, "label": label, "type": "query", "datasource": DS, "refresh": 1, "query": query, "current": {"selected": False, "text": "All", "value": "$__all"}, "includeAll": True, "allValue": ".*", "multi": True, "sort": 1}
    variables = [
        variable("environment", "Environment", 'label_values(up{job=~"sqms-(development|performance)"}, environment)'),
        variable("instance", "Backend target", 'label_values(up{environment=~"$environment"}, instance)'),
        variable("process", "Backend process", 'label_values(up{environment=~"$environment",instance=~"$instance"}, process)'),
    ]
    variable_queries = {
        "route": ("Normalized route", f'label_values(sqms_http_requests_total{{{FILTER}}}, route)'),
        "method": ("HTTP method", f'label_values(sqms_http_requests_total{{{FILTER}}}, method)'),
        "redis_operation": ("Redis operation", f'label_values(sqms_redis_operations_total{{{FILTER}}}, operation)'),
        "redis_outcome": ("Redis outcome", f'label_values(sqms_redis_operations_total{{{FILTER}}}, outcome)'),
        "rate_limit_outcome": ("Rate-limit outcome", f'label_values(sqms_rate_limit_decisions_total{{{FILTER}}}, outcome)'),
        "websocket_category": ("WebSocket category", f'label_values(sqms_websocket_messages_sent_total{{{FILTER}}}, category)'),
        "order_reason": ("Order rejection reason", f'label_values(sqms_order_rejections_total{{{FILTER}}}, reason)'),
    }
    variables.extend(variable(name, *variable_queries[name]) for name in extra_variables)
    return {
        "uid": uid,
        "title": title,
        "style": "dark",
        "description": "SQMS operational metrics. All measurements are sourced from the process-local Prometheus instrumentation catalog; absent series mean unavailable or not yet observed, not zero.",
        "tags": ["sqms", "operations"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "refresh": "30s",
        "time": {"from": "now-1h", "to": "now"},
        "templating": {"list": variables},
        "annotations": {"list": [{"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"}, "enable": True, "hide": True, "iconColor": "blue", "name": "Annotations & Alerts", "type": "dashboard"}]},
        "panels": panels,
    }


def p(i, title, metric, unit="short", description="", kind="timeseries", legend_format=None, range_query=True):
    selector = f"{{{FILTER}}}"
    expr = metric if "(" in metric or "{" in metric else metric + selector
    return query_panel(i, title, expr, unit, kind=kind, description=description, legend_format=legend_format, range_query=range_query)


dashboards = [
    make_dashboard("sqms-system-overview", "SQMS — System Overview", [
        p(1, "Application target availability", "up{job=~\"sqms-(development|performance)\",environment=~\"$environment\",instance=~\"$instance\",process=~\"$process\"}", kind="stat"),
        p(2, "HTTP request rate", "sqms:http_requests_per_second:rate5m"),
        p(3, "HTTP 5xx rate", "sqms:http_5xx_ratio:rate5m", "percentunit"),
        p(4, "HTTP P95 latency", "sqms:http_request_latency_seconds:p95", "s", kind="stat"),
        p(5, "Committed order throughput", "sqms:orders_committed_per_second:rate5m", "ops"),
        p(6, "Active WebSocket connections", "sqms:websocket_connections_active:sum", kind="stat"),
        p(7, "PostgreSQL pool utilization", "sqms:db_pool_utilization:ratio", "percentunit", kind="gauge"),
        p(8, "Redis availability", "sqms_redis_available", "bool", kind="stat"),
        p(9, "Pub/Sub subscriber connected", "sqms_redis_pubsub_subscriber_connected", "bool", kind="stat"),
        p(10, "Application process uptime", "sqms_process_uptime_seconds", "s"),
        p(11, "Process CPU core-equivalents", "sqms_process_cpu_utilization_cores", "short"),
        p(12, "Process resident memory", "sqms_process_resident_memory_bytes", "bytes"),
        p(13, "Host available physical memory", "sqms_host_available_memory_bytes", "bytes"),
    ]),
    make_dashboard("sqms-http-auth", "SQMS — HTTP and Authentication", [
        p(1, "Request rate by normalized route", f"sum by (route) (rate(sqms_http_requests_total{{{FILTER},route=~\"$route\"}}[5m]))", "reqps"),
        p(2, "Request rate by method", f"sum by (method) (rate(sqms_http_requests_total{{{FILTER},method=~\"$method\"}}[5m]))", "reqps"),
        p(3, "Response status distribution", f"sum by (status_class) (increase(sqms_http_requests_total{{{FILTER}}}[$__range]))", "short", kind="table", legend_format="{{status_class}}", range_query=False),
        p(4, "Request latency P50", f"histogram_quantile(0.50,sum by (route,le) (rate(sqms_http_request_duration_seconds_bucket{{{FILTER},route=~\"$route\"}}[5m])))", "s"),
        p(5, "Request latency P95", f"histogram_quantile(0.95,sum by (route,le) (rate(sqms_http_request_duration_seconds_bucket{{{FILTER},route=~\"$route\"}}[5m])))", "s"),
        p(6, "Request latency P99", f"histogram_quantile(0.99,sum by (route,le) (rate(sqms_http_request_duration_seconds_bucket{{{FILTER},route=~\"$route\"}}[5m])))", "s"),
        p(7, "Slow endpoint P95 (top 10)", f"topk(10,histogram_quantile(0.95,sum by (route,le) (rate(sqms_http_request_duration_seconds_bucket{{{FILTER}}}[5m]))))", "s"),
        p(8, "Active HTTP requests", f"sum by (method) (sqms_http_requests_in_progress{{{FILTER}}})"),
        p(9, "Authentication outcomes", f"sum by (outcome) (rate(sqms_authentication_attempts_total{{{FILTER}}}[5m]))", "ops"),
        p(10, "Authentication latency P95", f"histogram_quantile(0.95,sum by (le) (rate(sqms_authentication_duration_seconds_bucket{{{FILTER}}}[5m])))", "s"),
        p(11, "Rate-limit rejections per second", "sqms:rate_limit_rejections_per_second:rate5m", "ops"),
        p(12, "Rate-limiter dependency failures", f"sum by (bucket) (rate(sqms_rate_limit_decisions_total{{{FILTER},outcome=\"unavailable\"}}[5m]))", "ops"),
        p(13, "Rate-limit decisions by outcome", f"sum by (bucket,outcome) (rate(sqms_rate_limit_decisions_total{{{FILTER},outcome=~\"$rate_limit_outcome\"}}[5m]))", "ops"),
    ], ("route", "method", "rate_limit_outcome")),
    make_dashboard("sqms-postgres-redis", "SQMS — PostgreSQL and Redis", [
        p(1, "Database connections checked out", "sqms_db_pool_connections_checked_out"),
        p(2, "Database connections idle", "sqms_db_pool_connections_idle"),
        p(3, "Configured pool capacity", "sqms_db_pool_connections_capacity"),
        p(4, "Active pool overflow", "sqms_db_pool_connections_overflow_active"),
        p(5, "Pool utilization", "sqms:db_pool_utilization:ratio", "percentunit", kind="gauge"),
        p(6, "Database query latency P95", f"histogram_quantile(0.95,sum by (le) (rate(sqms_db_query_duration_seconds_bucket{{{FILTER}}}[5m])))", "s"),
        p(7, "Transaction duration P95", f"histogram_quantile(0.95,sum by (le) (rate(sqms_db_transaction_duration_seconds_bucket{{{FILTER}}}[5m])))", "s"),
        p(8, "Pool checkout timeouts", f"sum by (instance) (increase(sqms_db_pool_timeouts_total{{{FILTER}}}[5m]))"),
        p(9, "Redis availability", "sqms_redis_available", "bool", kind="stat"),
        p(10, "Redis operation latency P95", f"histogram_quantile(0.95,sum by (operation,le) (rate(sqms_redis_operation_duration_seconds_bucket{{{FILTER},operation=~\"$redis_operation\"}}[5m])))", "s"),
        p(11, "Redis operation failures", "sqms:redis_operation_failures_per_second:rate5m", "ops"),
        p(12, "Pub/Sub subscriber connected", "sqms_redis_pubsub_subscriber_connected", "bool", kind="stat"),
        p(13, "Subscriber reconnection attempts", f"sum by (instance) (rate(sqms_redis_pubsub_reconnection_attempts_total{{{FILTER}}}[5m]))", "ops"),
        p(14, "Redis connection failures", f"sum by (instance) (rate(sqms_redis_connection_failures_total{{{FILTER}}}[5m]))", "ops"),
        text_panel(15, "Pool acquisition latency", "Not instrumented. Pool checkout timeout counts are available; acquisition wait duration is not measured."),
    ], ("redis_operation", "redis_outcome")),
    make_dashboard("sqms-websocket-realtime", "SQMS — WebSocket and Real-Time Events", [
        p(1, "Active WebSocket connections by process", "sqms_websocket_connections_active", kind="stat"),
        p(2, "Connections accepted per second", f"sum by (instance) (rate(sqms_websocket_connections_total{{{FILTER}}}[5m]))", "ops"),
        p(3, "Disconnects per second", f"sum by (reason) (rate(sqms_websocket_disconnects_total{{{FILTER}}}[5m]))", "ops"),
        p(4, "Handshake latency P95", f"histogram_quantile(0.95,sum by (outcome,le) (rate(sqms_websocket_handshake_duration_seconds_bucket{{{FILTER}}}[5m])))", "s"),
        p(5, "Ticket rejections per second", f"sum by (reason) (rate(sqms_websocket_ticket_rejections_total{{{FILTER}}}[5m]))", "ops"),
        p(6, "Messages sent per second", f"sum by (category) (rate(sqms_websocket_messages_sent_total{{{FILTER},category=~\"$websocket_category\"}}[5m]))", "ops", "Successful server-side send calls only; client receipt is not confirmed."),
        p(7, "Messages received per second", f"sum by (category) (rate(sqms_websocket_messages_received_total{{{FILTER}}}[5m]))", "ops"),
        p(8, "Redis event publication failures", f"sum by (instance) (rate(sqms_redis_publication_failures_total{{{FILTER}}}[5m]))", "ops"),
        p(9, "Server-side send duration P95", f"histogram_quantile(0.95,sum by (category,le) (rate(sqms_websocket_server_send_duration_seconds_bucket{{{FILTER},category=~\"$websocket_category\"}}[5m])))", "s", "Server-side send duration; it is not end-to-end delivery latency."),
        p(10, "Server-side send failures", f"sum by (category) (rate(sqms_websocket_delivery_failures_total{{{FILTER},category=~\"$websocket_category\"}}[5m]))", "ops"),
        p(11, "Subscriber reconnections", f"sum by (instance) (rate(sqms_redis_pubsub_reconnection_attempts_total{{{FILTER}}}[5m]))", "ops"),
        text_panel(12, "End-to-end client delivery latency", "Not instrumented. Server-side send completion does not establish client receipt or processing."),
    ], ("websocket_category",)),
    make_dashboard("sqms-order-queue", "SQMS — Order and Queue Operations", [
        p(1, "Orders committed per second", "sqms:orders_committed_per_second:rate5m", "ops"),
        p(2, "Order creation latency P95", "sqms:order_creation_latency_seconds:p95", "s"),
        p(3, "Order rejection outcomes", f"sum by (reason) (increase(sqms_order_rejections_total{{{FILTER},reason=~\"$order_reason\"}}[$__range]))", "short", kind="table", legend_format="{{reason}}", range_query=False),
        p(4, "Idempotent replay responses", f"sum by (instance) (rate(sqms_order_idempotency_replays_total{{{FILTER}}}[5m]))", "ops"),
        p(5, "Order transaction rollbacks", f"sum by (instance) (rate(sqms_order_transaction_rollbacks_total{{{FILTER}}}[5m]))", "ops"),
        p(6, "Order status transitions", f"sum by (from_status,to_status) (rate(sqms_order_status_transitions_total{{{FILTER}}}[5m]))", "ops"),
        p(7, "Queue advancements", f"sum by (instance) (rate(sqms_queue_advancements_total{{{FILTER}}}[5m]))", "ops"),
        p(8, "Queue advancement conflicts", f"sum by (instance) (rate(sqms_queue_advancement_conflicts_total{{{FILTER}}}[5m]))", "ops"),
        p(9, "Service session openings", f"sum by (instance) (rate(sqms_session_openings_total{{{FILTER}}}[5m]))", "ops"),
        p(10, "Service session closures", f"sum by (instance) (rate(sqms_session_closures_total{{{FILTER}}}[5m]))", "ops"),
        text_panel(11, "Current waiting-order aggregates", "Not instrumented. Prometheus counters are operational measurements, not an authoritative historical business ledger."),
    ], ("order_reason",)),
]

OUT.mkdir(parents=True, exist_ok=True)
for dashboard in dashboards:
    path = OUT / f"{dashboard['uid']}.json"
    path.write_text(json.dumps(dashboard, indent=2) + "\n", encoding="utf-8")
    print(f"{path.name}: {len(dashboard['panels'])} panels")
