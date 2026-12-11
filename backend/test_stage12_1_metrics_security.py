from app.observability.metrics_security import validate_exposition


def test_authorization_disconnect_reason_is_allowed_only_for_its_metric():
    validate_exposition('''# HELP sqms_websocket_disconnects_total disconnects\n# TYPE sqms_websocket_disconnects_total counter\nsqms_websocket_disconnects_total{reason="authorization"} 1.0\n''')


def test_authorization_reason_is_not_globally_allowed():
    exposition = '''# HELP sqms_order_rejections_total rejects\n# TYPE sqms_order_rejections_total counter\nsqms_order_rejections_total{reason="authorization"} 1.0\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Authorization operational label must be scoped to its known metric.")


def test_authorization_unavailable_is_scoped_to_ticket_rejections():
    exposition = '''# HELP sqms_order_rejections_total rejects\n# TYPE sqms_order_rejections_total counter\nsqms_order_rejections_total{reason="authorization_unavailable"} 1.0\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Authorization-unavailable label must not be globally allowed.")


def test_bearer_token_is_rejected_even_in_catalogued_label():
    exposition = '''# HELP sqms_http_requests_total requests\n# TYPE sqms_http_requests_total counter\nsqms_http_requests_total{method="GET",route="/Bearer abcdefghijklmnop",status_class="2xx",outcome="completed"} 1.0\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Bearer token-like route value must be rejected.")


def test_raw_numeric_resource_id_is_rejected_as_route_label():
    exposition = '''# HELP sqms_http_requests_total requests\n# TYPE sqms_http_requests_total counter\nsqms_http_requests_total{method="GET",route="/api/v1/orders/123456",status_class="2xx",outcome="completed"} 1.0\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Raw numeric resource ID must not be accepted as a route template.")


def test_unknown_sensitive_label_is_rejected():
    exposition = '''# HELP sqms_http_requests_total requests\n# TYPE sqms_http_requests_total counter\nsqms_http_requests_total{method="GET",route="/",status_class="2xx",outcome="completed",authorization="Bearer secret-token-value"} 1.0\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Unknown sensitive label must be rejected.")


def test_connection_credential_is_rejected():
    exposition = '''# HELP sqms_redis_operations_total ops\n# TYPE sqms_redis_operations_total counter\nsqms_redis_operations_total{operation="ping",outcome="error"} 1.0\n# NOTE redis://user:secret@host\n'''
    try:
        validate_exposition(exposition)
    except ValueError:
        return
    raise AssertionError("Connection credentials must be rejected.")


def test_sensitive_value_matrix_is_rejected():
    sensitive_values = (
        'Authorization: Bearer abcdefghijklmnop.secret-value',
        'Bearer abcdefghijklmnop.secret-value',
        'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signaturevalue',
        'password=sentinel-password',
        'ticket=sentinel-websocket-ticket',
        'postgresql://dbuser:sentinel-db-password@localhost/db',
        'redis://redisuser:sentinel-redis-password@localhost/12',
        'customer@example.invalid',
    )
    for value in sensitive_values:
        exposition = f'''# HELP sqms_redis_available redis state\n# TYPE sqms_redis_available gauge\nsqms_redis_available 1.0\n# NOTE {value}\n'''
        try:
            validate_exposition(exposition)
        except ValueError:
            continue
        raise AssertionError(f"Sensitive sentinel was accepted: {value.split('=')[0]}")
