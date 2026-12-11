"""Minimal async HTTP/1.1 client for synchronized loopback burst tests."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from urllib.parse import urlencode


@dataclass
class PreparedRequest:
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    source_ip: str


def source_ip(index: int, *, shared: bool = False) -> str:
    return "127.0.0.1" if shared else f"127.0.0.{2 + (index % 253)}"


async def prepare_request(host: str, port: int, method: str, path: str, *,
                          headers: dict[str, str] | None = None, body: bytes = b"",
                          ip: str, timeout: float = 20.0) -> PreparedRequest:
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port, local_addr=(ip, 0), limit=1024 * 1024), timeout=timeout
    )
    return PreparedRequest(reader, writer, method, path, headers or {}, body, ip)


async def send_prepared(prepared: PreparedRequest, *, barrier: asyncio.Event | None = None,
                        state: dict | None = None) -> dict:
    if barrier:
        await barrier.wait()
    dispatch = time.perf_counter()
    start = time.perf_counter()
    if state is not None:
        state["in_flight"] += 1
        state["peak_in_flight"] = max(state["peak_in_flight"], state["in_flight"])
    headers = {
        "Host": "127.0.0.1",
        "Connection": "close",
        "Content-Length": str(len(prepared.body)),
        **prepared.headers,
    }
    wire = f"{prepared.method} {prepared.path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    try:
        prepared.writer.write(wire.encode("ascii") + prepared.body)
        await prepared.writer.drain()
        status_line = await asyncio.wait_for(prepared.reader.readline(), timeout=60)
        parts = status_line.decode("latin1").strip().split(" ", 2)
        status = int(parts[1])
        response_headers = {}
        while True:
            line = await asyncio.wait_for(prepared.reader.readline(), timeout=60)
            if line in (b"\r\n", b"\n", b""):
                break
            if b":" in line:
                key, value = line.decode("latin1").split(":", 1)
                response_headers[key.lower().strip()] = value.strip()
        if "chunked" in response_headers.get("transfer-encoding", "").lower():
            chunks: list[bytes] = []
            while True:
                size_line = await prepared.reader.readline()
                size = int(size_line.split(b";", 1)[0].strip(), 16)
                if size == 0:
                    await prepared.reader.readline()
                    break
                chunks.append(await prepared.reader.readexactly(size))
                await prepared.reader.readexactly(2)
            response_body = b"".join(chunks)
        elif response_headers.get("content-length"):
            response_body = await asyncio.wait_for(
                prepared.reader.readexactly(int(response_headers["content-length"])), timeout=60
            )
        else:
            response_body = await asyncio.wait_for(prepared.reader.read(), timeout=60)
        parsed = None
        if response_body:
            try:
                parsed = json.loads(response_body)
            except (ValueError, UnicodeDecodeError):
                parsed = response_body.decode("utf-8", "replace")[:1000]
        return {"status": status, "headers": response_headers, "body": parsed,
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
                "source_ip": prepared.source_ip, "error": None,
                "dispatch_offset_ms": round((dispatch - state["burst_start"]) * 1000, 3) if state else None,
                "completion_offset_ms": round((time.perf_counter() - state["burst_start"]) * 1000, 3) if state else None}
    except Exception as exc:
        return {"status": None, "headers": {}, "body": None,
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
                "source_ip": prepared.source_ip, "error": type(exc).__name__,
                "dispatch_offset_ms": round((dispatch - state["burst_start"]) * 1000, 3) if state else None,
                "completion_offset_ms": round((time.perf_counter() - state["burst_start"]) * 1000, 3) if state else None}
    finally:
        if state is not None:
            state["in_flight"] -= 1
        prepared.writer.close()
        try:
            await prepared.writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def request(host: str, port: int, method: str, path: str, *,
                  headers: dict[str, str] | None = None, body: bytes = b"", ip: str,
                  timeout: float = 20.0) -> dict:
    try:
        prepared = await prepare_request(host, port, method, path, headers=headers, body=body, ip=ip, timeout=timeout)
    except Exception as exc:
        return {"status": None, "headers": {}, "body": None, "elapsed_ms": 0,
                "source_ip": ip, "error": type(exc).__name__}
    return await send_prepared(prepared)


async def synchronized_requests(host: str, port: int, requests: list[dict], *, timeout: float = 20.0) -> tuple[list[dict], dict]:
    """Open the client sockets first, then release all HTTP requests together."""
    prepared: list[PreparedRequest | None] = [None] * len(requests)
    errors: list[dict | None] = [None] * len(requests)
    connected = 0
    connected_lock = asyncio.Lock()
    all_connected = asyncio.Event()

    async def connect_one(index: int, spec: dict) -> None:
        nonlocal connected
        try:
            prepared[index] = await prepare_request(
                host, port, spec["method"], spec["path"], headers=spec.get("headers"),
                body=spec.get("body", b""), ip=spec["ip"], timeout=timeout,
            )
        except Exception as exc:
            errors[index] = {"status": None, "headers": {}, "body": None, "elapsed_ms": 0,
                             "source_ip": spec["ip"], "error": type(exc).__name__}
        finally:
            async with connected_lock:
                connected += 1
                if connected == len(requests):
                    all_connected.set()

    preparation_started = time.perf_counter()
    tasks = [asyncio.create_task(connect_one(i, spec)) for i, spec in enumerate(requests)]
    await asyncio.wait_for(all_connected.wait(), timeout=timeout + 3)
    connected_at = time.perf_counter()
    state = {"in_flight": 0, "peak_in_flight": 0, "burst_start": connected_at}
    async def dispatch_one(i: int):
        if errors[i] is not None:
            return errors[i]
        return await send_prepared(prepared[i], barrier=all_connected, state=state)
    results = await asyncio.gather(*(dispatch_one(i) for i in range(len(requests))))
    completed_at = time.perf_counter()
    return results, {"prepared_sockets": sum(x is not None for x in prepared),
                     "connection_preparation_s": round(connected_at - preparation_started, 6),
                     "dispatch_window_s": round(completed_at - connected_at, 6),
                     "peak_in_flight": state["peak_in_flight"],
                     "dispatch_timestamps_monotonic": True}


def form_login_body(email: str, password: str) -> bytes:
    return urlencode({"username": email, "password": password}).encode("ascii")


def json_body(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("utf-8")
