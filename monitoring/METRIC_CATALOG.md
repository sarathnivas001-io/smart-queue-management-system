# Stage 12.1 metric catalog

All metrics use the `sqms_` prefix and a custom process-local registry. No user IDs, order/session IDs, email addresses, credentials, raw Redis keys, SQL statements, or raw request URLs are labels. Counter values reset when their process restarts. Histograms export bucket, sum and count samples. The exposition includes client-generated families in addition to the 50 logical metric definitions below; the measured targeted-test scrape emitted 87 `# TYPE` declarations and 488 `sqms_` sample lines.

| Metric | Type / unit | Labels | Meaning, collection point and limitations |
|---|---|---|---|
| `sqms_http_requests_total` | Counter / requests | `method`, `route`, `status_class`, `outcome` | Completed, exceptional or cancelled HTTP handling. Route templates include router prefixes; unknown routes use `unmatched`. Monitoring and health paths are excluded. |
| `sqms_http_request_duration_seconds` | Histogram / seconds | `method`, `route` | Monotonic duration for measured HTTP requests; fixed latency buckets include 0.3, 0.5 and 1 second. Excludes health and monitoring endpoints. |
| `sqms_http_requests_in_progress` | Gauge / requests | `method` | Active measured HTTP requests; decremented in the middleware `finally` path, including cancellation and exception. |
| `sqms_authentication_attempts_total` | Counter / attempts | `outcome` | Login outcomes (`success`, `invalid_credentials`, `rate_limited`, `dependency_unavailable`, `error`). No account identity is recorded. |
| `sqms_authentication_duration_seconds` | Histogram / seconds | — | Login handler duration using a monotonic clock, including limiter and authentication work. |
| `sqms_authentication_token_rejections_total` | Counter / rejections | `reason` | Bounded bearer-token failure categories, such as invalid/expired, subject mismatch, inactive user or recent-auth requirement. |
| `sqms_rate_limit_decisions_total` | Counter / decisions | `bucket`, `outcome` | Redis-backed shared limiter outcomes: allowed, rejected or unavailable. Both labels are allowlisted categories. |
| `sqms_rate_limit_operation_duration_seconds` | Histogram / seconds | `bucket` | Duration of the existing shared limiter operation; does not alter thresholds or fail-closed behavior. |
| `sqms_db_pool_connections_checked_out` | Gauge / connections | — | Current SQLAlchemy pool checkouts from the engine's pool hook. Process-local. |
| `sqms_db_pool_connections_idle` | Gauge / connections | — | Connections currently checked in/idle in the local pool; not a count of potential capacity. |
| `sqms_db_pool_connections_capacity` | Gauge / connections | — | Configured pool size plus configured overflow (15 for the current settings), not measured use. |
| `sqms_db_pool_connections_overflow_active` | Gauge / connections | — | Current pool overflow value; represents active overflow connections, bounded below at zero. |
| `sqms_db_pool_connections_overflow_capacity` | Gauge / connections | — | Configured maximum overflow, not measured use. |
| `sqms_db_pool_timeouts_total` | Counter / timeouts | — | SQLAlchemy checkout timeouts observed through the existing request database dependency. No acquire-wait duration is captured. |
| `sqms_db_query_duration_seconds` | Histogram / seconds | — | SQLAlchemy cursor execution duration from before/after driver execute hooks. It does not include complete result fetching or lock-wait attribution. |
| `sqms_db_query_errors_total` | Counter / errors | — | SQL execution failures observed by SQLAlchemy's engine error hook; SQL and parameters are not labels. |
| `sqms_db_transactions_total` | Counter / transactions | `outcome` | SQLAlchemy transaction endings observed by engine commit/rollback hooks. |
| `sqms_db_transaction_duration_seconds` | Histogram / seconds | — | Time from engine transaction begin to commit or rollback. It is not a lock-wait metric. |
| `sqms_redis_operations_total` | Counter / operations | `operation`, `outcome` | Instrumented Redis operations by bounded category and success/error/cancelled/unavailable result. Keys and payloads are excluded. |
| `sqms_redis_operation_duration_seconds` | Histogram / seconds | `operation` | Duration of instrumented Redis operation contexts. It does not measure a separate pool-acquisition phase. |
| `sqms_redis_connection_failures_total` | Counter / failures | — | Redis connection/timeout failures classified by exception type. |
| `sqms_redis_command_failures_total` | Counter / failures | — | Redis operation failures not classified as connection or timeout failures. |
| `sqms_redis_publication_failures_total` | Counter / failures | — | Failed WebSocket event publication attempts. |
| `sqms_redis_available` | Gauge / boolean | — | Latest observed Redis state (`1` available, `0` unavailable); it is not a historical uptime percentage. |
| `sqms_redis_pubsub_subscriber_connected` | Gauge / boolean | — | Latest observed Pub/Sub subscriber state (`1` connected, `0` disconnected). |
| `sqms_redis_pubsub_reconnection_attempts_total` | Counter / attempts | — | Existing subscriber reconnect attempts. |
| `sqms_websocket_connections_active` | Gauge / connections | — | Authenticated WebSockets currently connected to this process. Sum only across distinct targets. |
| `sqms_websocket_connections_total` | Counter / connections | — | Authenticated WebSocket connections accepted by this process. |
| `sqms_websocket_disconnects_total` | Counter / disconnects | `reason` | WebSocket disconnects using bounded categories. Operational value `authorization` is permitted for this metric only; it is not a credential or Authorization header. |
| `sqms_websocket_handshake_duration_seconds` | Histogram / seconds | `outcome` | Ticket/authentication handshake duration through accepted or rejected completion; separate from steady-state delivery. |
| `sqms_websocket_messages_received_total` | Counter / messages | `category` | Inbound WebSocket messages mapped to a fixed event category. |
| `sqms_websocket_messages_sent_total` | Counter / server sends | `category` | Successful server-side send calls. This does not prove client receipt or processing. |
| `sqms_websocket_server_send_duration_seconds` | Histogram / seconds | `category` | Local server-side send call duration; not end-to-end delivery latency. |
| `sqms_websocket_delivery_failures_total` | Counter / failures | `category` | Failed local server-side send calls using a bounded event category. |
| `sqms_websocket_ticket_rejections_total` | Counter / rejections | `reason` | Rejected WebSocket tickets/handshakes by bounded reason. There is no client subscription-rejection metric because the application has no client subscription endpoint. |
| `sqms_orders_committed_total` | Counter / orders | — | New orders counted immediately after PostgreSQL commit; idempotent replay responses are not new commits. |
| `sqms_order_creation_duration_seconds` | Histogram / seconds | — | Order-creation service duration, including validation and persistence. |
| `sqms_order_rejections_total` | Counter / rejections | `reason` | Order creation failures mapped to bounded exception categories. Post-commit exceptions are not mislabeled as rejected creations. |
| `sqms_order_idempotency_replays_total` | Counter / replays | — | Requests that returned the already persisted idempotent order. |
| `sqms_order_transaction_rollbacks_total` | Counter / rollbacks | — | Explicit order-creation transaction rollback paths. |
| `sqms_order_status_transitions_total` | Counter / transitions | `from_status`, `to_status` | Successful committed status transitions, recorded after commit using bounded enum values. |
| `sqms_queue_advancements_total` | Counter / advancements | — | Queue token advancements counted after commit. |
| `sqms_queue_advancement_conflicts_total` | Counter / conflicts | — | Stale or otherwise rejected queue advancement conflicts. |
| `sqms_session_openings_total` | Counter / sessions | — | Service-session openings counted after commit. |
| `sqms_session_closures_total` | Counter / sessions | — | Service-session closures counted after commit. |
| `sqms_process_cpu_seconds_total` | Counter / seconds | — | CPU time consumed by this process, accumulated from the resource sampler. Not host CPU. |
| `sqms_process_cpu_utilization_cores` | Gauge / core-equivalents | — | Process CPU delta divided by elapsed sample time; latest interval only, not host CPU percent. |
| `sqms_process_resident_memory_bytes` | Gauge / bytes | — | Current process RSS from Windows process memory API or POSIX `/proc` sampling. |
| `sqms_process_uptime_seconds` | Gauge / seconds | — | Monotonic process uptime. |
| `sqms_host_available_memory_bytes` | Gauge / bytes | — | Operating-system available physical memory from Windows or POSIX sampling; shared host-wide value, not process memory. |

Windows open file descriptors are not reported: the current implementation does not treat Windows handles as POSIX file descriptors. No host CPU metric, DB pool acquisition duration, lock-wait duration, or end-to-end WebSocket delivery latency is claimed. Values are process-local and are not durable business records.

## Stage 12.2 usage notes

The provisioned dashboards and rules under `monitoring/grafana/` and `monitoring/prometheus/rules/` use only the metrics listed above. Scrape target labels `environment`, `process` and `application`, and Prometheus' `instance`, are assigned by the local file-based target definitions; they do not add labels to application metric instrumentation. Fleet histogram quantiles are computed from summed bucket rates before `histogram_quantile`, never by averaging per-process quantiles. Missing instrumentation is shown as absent or called out explicitly in dashboard text panels; it is not represented as a measured zero. Runtime verification status is summarized in [`docs/public/MONITORING_STATUS.md`](../docs/public/MONITORING_STATUS.md).
