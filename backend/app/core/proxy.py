"""Single source of truth for peer identity and trusted external scheme."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from typing import Any

from app.core.config import settings


def _peer_address(peer_ip: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        if not peer_ip or "%" in peer_ip:
            return None
        return ipaddress.ip_address(peer_ip)
    except ValueError:
        return None


def _trusted_networks(values: Sequence[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    networks = []
    for value in values:
        try:
            network = ipaddress.ip_network(value, strict=True)
        except ValueError:
            # Settings validation rejects this before startup. Fallback to no
            # forwarding trust if called with an unvalidated test override.
            return []
        if network.prefixlen == 0:
            return []
        networks.append(network)
    return networks


def _parse_forwarded_values(values: Sequence[str] | None) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address] | None:
    """Parse one unambiguous X-Forwarded-For field; malformed input is ignored."""
    if not values or len(values) != 1:
        return None
    raw = values[0]
    if not raw or "%" in raw:
        return None
    tokens = raw.split(",")
    if any(not token.strip() for token in tokens):
        return None
    addresses = []
    try:
        for token in tokens:
            addresses.append(ipaddress.ip_address(token.strip()))
    except ValueError:
        return None
    return addresses


def resolve_client_ip(
    peer_ip: str | None,
    forwarded_for_values: Sequence[str] | None,
    *,
    mode: str | None = None,
    trusted_proxies: Sequence[str] | None = None,
) -> str:
    """Return the same peer identity used by rate limits and metrics controls.

    direct and render_conservative modes never consume caller-supplied
    forwarding headers. Render does not publish an ingress peer allowlist, so
    this mode deliberately uses the socket peer until a verifiable boundary
    is configured. In trusted_cidrs mode, XFF is walked right-to-left only
    while each current hop is in an explicitly configured network.
    """
    peer = _peer_address(peer_ip)
    if peer is None:
        return "unknown"
    effective_mode = mode or settings.PROXY_MODE
    if effective_mode != "trusted_cidrs":
        return str(peer)

    configured = trusted_proxies if trusted_proxies is not None else settings.TRUSTED_PROXY_IPS
    networks = _trusted_networks(configured)
    if not any(peer in network for network in networks):
        return str(peer)

    chain = _parse_forwarded_values(forwarded_for_values)
    if not chain:
        return str(peer)

    current = peer
    for candidate in reversed(chain):
        if not any(current in network for network in networks):
            break
        current = candidate
    return str(current)


def trusted_client_ip(
    peer_ip: str | None,
    forwarded_for: str | Sequence[str] | None,
    trusted_proxies: Sequence[str] | None = None,
) -> str:
    """Compatibility helper for existing rate-limit tests and callers."""
    if forwarded_for is None:
        values = None
    elif isinstance(forwarded_for, str):
        values = [forwarded_for]
    else:
        values = list(forwarded_for)
    explicit_networks = trusted_proxies is not None
    return resolve_client_ip(
        peer_ip,
        values,
        mode="trusted_cidrs" if explicit_networks else None,
        trusted_proxies=trusted_proxies,
    )


def request_client_ip(request: Any) -> str:
    """Resolve HTTP client identity through the configured single policy."""
    peer = request.client.host if request.client else None
    forwarded = _header_values(request.headers, "x-forwarded-for")
    return resolve_client_ip(peer, forwarded)


def websocket_client_ip(websocket: Any) -> str:
    """Resolve WebSocket client identity through the same HTTP policy."""
    peer = websocket.client.host if websocket.client else None
    forwarded = _header_values(websocket.headers, "x-forwarded-for")
    return resolve_client_ip(peer, forwarded)


def websocket_origin_values(websocket: Any) -> list[str]:
    """Return all Origin fields, including duplicate values, from a socket."""
    return _header_values(websocket.headers, "origin")


def _header_values(headers: Any, name: str) -> list[str]:
    if hasattr(headers, "getlist"):
        return list(headers.getlist(name))
    value = headers.get(name) if hasattr(headers, "get") else None
    return [value] if isinstance(value, str) and value else []


def websocket_origin_allowed(
    origin_values: Sequence[str],
    *,
    production: bool,
    allowed_origins: Sequence[str],
) -> bool:
    """Browser CSWSH defense; ticket authentication remains independently required."""
    if not origin_values:
        return not production
    if len(origin_values) != 1:
        return False
    origin = origin_values[0]
    return bool(origin and origin in allowed_origins)


class RenderExternalSchemeMiddleware:
    """Use the validated Render HTTPS origin for generated URLs and HSTS.

    The scheme is sourced from validated service configuration, never from
    X-Forwarded-Proto. Uvicorn must run with proxy-header processing disabled.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if settings.PROXY_MODE == "render_conservative" and scope.get("type") in {"http", "websocket"}:
            normalized_scope = dict(scope)
            normalized_scope["scheme"] = "https" if scope["type"] == "http" else "wss"
            await self.app(normalized_scope, receive, send)
            return
        await self.app(scope, receive, send)
