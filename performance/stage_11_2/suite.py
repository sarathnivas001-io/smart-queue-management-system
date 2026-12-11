"""HTTP-based Stage 11.2 concurrency, transactional and operational scenarios."""

from __future__ import annotations

import asyncio
import json
import math
import statistics
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from http_client import form_login_body, json_body, request, source_ip, synchronized_requests


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(p * len(ordered)) - 1)], 3)


def summarized(name: str, started: float, results: list[dict], dispatch: dict | None = None) -> dict:
    latencies = [float(r["elapsed_ms"]) for r in results if r.get("status") is not None]
    statuses = Counter(str(r.get("status", "NETWORK_ERROR")) for r in results)
    return {
        "name": name,
        "started_at_utc": datetime.fromtimestamp(started, timezone.utc).isoformat(),
        "attempted": len(results),
        "status_distribution": dict(statuses),
        "network_errors": sum(r.get("status") is None for r in results),
        "p50_ms": percentile(latencies, .50),
        "p95_ms": percentile(latencies, .95),
        "p99_ms": percentile(latencies, .99),
        "max_ms": max(latencies) if latencies else None,
        "dispatch": dispatch or {},
        "requests": [{k: r.get(k) for k in ("status", "elapsed_ms", "dispatch_offset_ms", "completion_offset_ms", "source_ip", "error")} |
                     {"order_id": (r.get("body") or {}).get("id") if isinstance(r.get("body"), dict) else None,
                      "token_number": (r.get("body") or {}).get("token_number") if isinstance(r.get("body"), dict) else None}
                     for r in results],
    }


class Suite:
    def __init__(self, host: str, port: int, base_url: str, fixture: dict, engine: AsyncEngine, results_dir: Path):
        self.host, self.port, self.base_url = host, port, base_url.rstrip("/")
        self.fixture, self.engine, self.results_dir = fixture, engine, results_dir
        self.canteen_id = int(fixture["canteen_id"])
        self.stage = fixture["stage_11_2"]
        self.tokens: dict[int, str] = {}
        self.role_tokens: dict[str, str] = {}
        self.completed: list[dict] = []

    def path_for(self, counter: dict) -> str:
        return (f"/api/v1/canteens/{self.canteen_id}/counters/{counter['id']}"
                f"/sessions/{counter['session_id']}/orders")

    def fixture_accounts(self) -> list[dict]:
        return self.fixture["users"]["customer"]

    async def authenticate(self, account: dict, index: int, *, label: str | None = None) -> dict:
        response = await request(self.host, self.port, "POST", "/api/v1/auth/login",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"},
                                 body=form_login_body(account["email"], account["password"]),
                                 ip=source_ip(index), timeout=30)
        if response.get("status") == 200 and isinstance(response.get("body"), dict):
            token = response["body"].get("access_token")
            if token:
                self.tokens[int(account["id"])] = token
                if label:
                    self.role_tokens[label] = token
        return response

    async def authenticate_all(self) -> dict:
        accounts: list[tuple[dict, str | None]] = [(a, None) for a in self.fixture_accounts()]
        accounts.extend((c["operator"], f"operator:{name}") for name, c in self.stage["counters"].items())
        accounts.append((self.stage["cashier"], "cashier"))
        accounts.append((self.fixture["users"]["canteen_admin"][0], "manager"))
        accounts.append((self.fixture["users"]["super_admin"][0], "super_admin"))
        semaphore = asyncio.Semaphore(8)
        started = time.perf_counter()
        async def one(i: int, account: dict, label: str | None):
            async with semaphore:
                return await self.authenticate(account, i, label=label)
        responses = await asyncio.gather(*(one(i, account, label) for i, (account, label) in enumerate(accounts)))
        bad = [{"index": i, "status": response.get("status"), "error": response.get("error")}
               for i, response in enumerate(responses) if response.get("status") != 200]
        result = {"accounts": len(accounts), "authenticated": len(self.tokens),
                  "duration_s": round(time.perf_counter() - started, 3),
                  "status_distribution": dict(Counter(str(r.get("status", "NETWORK_ERROR")) for r in responses)),
                  "failures": bad}
        if bad:
            raise RuntimeError(f"Authentication preparation failed for {len(bad)} fixtures; see stage report output.")
        return result

    def customer_headers(self, account: dict, index: int, *, key: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.tokens[int(account['id'])]}"}
        if key:
            headers["Idempotency-Key"] = key
        return headers

    def order_spec(self, account_index: int, counter: dict, *, key: str | None = None,
                   item: dict | None = None, quantity: int = 1) -> dict:
        account = self.fixture_accounts()[account_index]
        key = key or f"s112-order-{uuid.uuid4().hex}"
        selected_item = item or counter
        payload = {"items": [{"menu_item_id": int(selected_item["item_id"]), "quantity": quantity,
                              "confirmed_unit_price": selected_item["price"]}]}
        return {"method": "POST", "path": self.path_for(counter),
                "headers": {**self.customer_headers(account, account_index, key=key), "Content-Type": "application/json"},
                "body": json_body(payload), "ip": source_ip(account_index)}

    async def burst_orders(self, label: str, indices: list[int], counters: list[dict]) -> dict:
        specs = [self.order_spec(index, counters[pos % len(counters)]) for pos, index in enumerate(indices)]
        started = time.time()
        rows, dispatch = await synchronized_requests(self.host, self.port, specs, timeout=25)
        result = summarized(label, started, rows, dispatch)
        result["successfully_created"] = sum(r.get("status") == 201 for r in rows)
        result["idempotent_replays"] = sum(r.get("status") == 200 for r in rows)
        result["rate_limit_429"] = sum(r.get("status") == 429 for r in rows)
        result["business_conflicts"] = sum(r.get("status") == 409 for r in rows)
        result["unexpected"] = sum(r.get("status") != 201 for r in rows)
        self.save(label, result)
        return result

    async def one_order(self, account_index: int, counter: dict, *, key: str | None = None,
                        item: dict | None = None, quantity: int = 1) -> dict:
        spec = self.order_spec(account_index, counter, key=key, item=item, quantity=quantity)
        return await request(self.host, self.port, spec["method"], spec["path"],
                             headers=spec["headers"], body=spec["body"], ip=spec["ip"])

    async def status_change(self, counter: dict, order_id: int, operator: str, status: str, index: int = 0) -> dict:
        path = (f"/api/v1/canteens/{self.canteen_id}/counters/{counter['id']}"
                f"/sessions/{counter['session_id']}/orders/{order_id}/status")
        return await request(self.host, self.port, "PATCH", path,
                             headers={"Authorization": f"Bearer {self.role_tokens[f'operator:{operator}']}",
                                      "Content-Type": "application/json"},
                             body=json_body({"status": status}), ip=source_ip(index))

    async def serve_next(self, counter: dict, operator: str, expected: int, index: int = 0) -> dict:
        path = (f"/api/v1/canteens/{self.canteen_id}/counters/{counter['id']}"
                f"/sessions/{counter['session_id']}/serve-next")
        return await request(self.host, self.port, "POST", path,
                             headers={"Authorization": f"Bearer {self.role_tokens[f'operator:{operator}']}",
                                      "Content-Type": "application/json"},
                             body=json_body({"expected_current_token": expected}), ip=source_ip(index))

    async def close_session(self, counter: dict, *, ip_index: int = 0) -> dict:
        path = (f"/api/v1/canteens/{self.canteen_id}/counters/{counter['id']}"
                f"/sessions/{counter['session_id']}/close")
        return await request(self.host, self.port, "PATCH", path,
                             headers={"Authorization": f"Bearer {self.role_tokens['manager']}"}, ip=source_ip(ip_index))

    async def idempotency_suite(self) -> dict:
        counter = self.stage["counters"]["staff-operations"]
        account_index = 5
        scenarios = []
        for count in (10, 50, 100):
            key = f"s112-idem-{count}-{uuid.uuid4().hex}"
            spec = self.order_spec(account_index, counter, key=key)
            requests = [dict(spec, ip=source_ip(i)) for i in range(count)]
            started = time.time()
            rows, dispatch = await synchronized_requests(self.host, self.port, requests, timeout=25)
            result = summarized(f"idempotency-{count}-identical", started, rows, dispatch)
            result["new_orders"] = sum(r.get("status") == 201 for r in rows)
            result["replays"] = sum(r.get("status") == 200 for r in rows)
            result["rate_limit_429"] = sum(r.get("status") == 429 for r in rows)
            integrity = await self.database_integrity()
            result["integrity_valid"] = integrity["valid"]
            result["valid"] = result["new_orders"] == 1 and result["replays"] == count - 1 and integrity["valid"]
            self.save(result["name"], result)
            scenarios.append(result)

        key = f"s112-conflict-{uuid.uuid4().hex}"
        original = await self.one_order(account_index, counter, key=key)
        conflict = await self.one_order(account_index, counter, key=key, quantity=2)
        other_user = await self.one_order(account_index + 1, counter, key=key)
        conflict_result = {"original_status": original.get("status"), "different_payload_status": conflict.get("status"),
                           "different_user_status": other_user.get("status"),
                           "valid": original.get("status") == 201 and conflict.get("status") == 409 and other_user.get("status") == 409}
        conflict_result["integrity_valid"] = (await self.database_integrity())["valid"]
        conflict_result["valid"] = conflict_result["valid"] and conflict_result["integrity_valid"]
        self.save("idempotency-conflict-contracts", conflict_result)
        scenarios.append(conflict_result)

        ambiguous_key = f"s112-ambiguous-{uuid.uuid4().hex}"
        spec = self.order_spec(account_index + 2, counter, key=ambiguous_key)
        try:
            from http_client import prepare_request
            prepared = await prepare_request(self.host, self.port, spec["method"], spec["path"],
                                             headers=spec["headers"], body=spec["body"], ip=spec["ip"])
            headers = (f"POST {prepared.path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n"
                       f"Content-Type: application/json\r\nAuthorization: {spec['headers']['Authorization']}\r\n"
                       f"Idempotency-Key: {ambiguous_key}\r\nContent-Length: {len(spec['body'])}\r\n\r\n")
            prepared.writer.write(headers.encode("ascii") + spec["body"])
            await prepared.writer.drain()
            prepared.writer.close()
            await prepared.writer.wait_closed()
            await asyncio.sleep(.15)
            retry = await self.one_order(account_index + 2, counter, key=ambiguous_key)
            committed_count = await self.db_scalar("SELECT COUNT(*) FROM orders WHERE idempotency_key=:key", {"key": ambiguous_key})
            ambiguous = {"first_response": "intentionally_dropped_after_request_dispatch", "retry_status": retry.get("status"),
                         "orders_for_key_after_retry": int(committed_count),
                         "valid": retry.get("status") in {200, 201} and int(committed_count) == 1}
        except Exception as exc:
            ambiguous = {"first_response": "dispatch_error", "error_type": type(exc).__name__, "valid": False}
        ambiguous["integrity_valid"] = (await self.database_integrity())["valid"]
        ambiguous["valid"] = ambiguous["valid"] and ambiguous["integrity_valid"]
        self.save("idempotency-ambiguous-retry", ambiguous)
        scenarios.append(ambiguous)
        return {"scenarios": scenarios, "valid": all(item.get("valid") for item in scenarios)}

    async def replay_after_mutations_and_close(self) -> dict:
        counter = self.stage["counters"]["closure-replay"]
        account_index = 22
        key = f"s112-replay-close-{uuid.uuid4().hex}"
        created = await self.one_order(account_index, counter, key=key)
        order = created.get("body") if isinstance(created.get("body"), dict) else {}
        async with self.engine.begin() as db:
            await db.execute(text("UPDATE menu_items SET price=price + 1.00, is_available=false WHERE id=:id"), {"id": counter["item_id"]})
        replay_changed = await self.one_order(account_index, counter, key=key)
        async with self.engine.begin() as db:
            await db.execute(text("UPDATE menu_items SET price=8.25, is_available=true WHERE id=:id"), {"id": counter["item_id"]})
        token = self.tokens[int(self.fixture_accounts()[account_index]["id"])]
        stored = await request(self.host, self.port, "GET", f"/api/v1/orders/{order.get('id')}",
                               headers={"Authorization": f"Bearer {token}"}, ip=source_ip(account_index))
        statuses = []
        for status in ("IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED"):
            statuses.append((await self.status_change(counter, int(order["id"]), "closure-replay", status, 70)).get("status"))
        closed = await self.close_session(counter, ip_index=71)
        replay_closed = await self.one_order(account_index, counter, key=key)
        snapshot_items = (stored.get("body") or {}).get("items", []) if isinstance(stored.get("body"), dict) else []
        snapshot_valid = (len(snapshot_items) == 1 and str(snapshot_items[0].get("unit_price")) == "8.25"
                          and str(snapshot_items[0].get("subtotal")) == "8.25"
                          and str((stored.get("body") or {}).get("total_amount")) == str(order.get("total_amount")))
        result = {"create_status": created.get("status"), "replay_after_price_change_deactivation": replay_changed.get("status"),
                  "fetch_status": stored.get("status"), "historical_items": snapshot_items,
                  "historical_snapshot_preserved": snapshot_valid,
                  "fulfillment_statuses": statuses, "close_status": closed.get("status"),
                  "replay_after_close_status": replay_closed.get("status"), "same_order_id":
                  isinstance(replay_closed.get("body"), dict) and replay_closed["body"].get("id") == order.get("id"),
                  "valid": created.get("status") == 201 and replay_changed.get("status") == 200
                          and stored.get("status") == 200 and all(s == 200 for s in statuses)
                          and closed.get("status") == 200 and replay_closed.get("status") == 200
                          and isinstance(replay_closed.get("body"), dict)
                          and replay_closed["body"].get("id") == order.get("id") and snapshot_valid}
        result["integrity_valid"] = (await self.database_integrity())["valid"]
        result["valid"] = result["valid"] and result["integrity_valid"]
        self.save("idempotency-price-deactivation-closed-replay", result)
        return result

    async def session_state(self, counter: dict) -> dict:
        async with self.engine.connect() as db:
            row = (await db.execute(text("""
                SELECT s.id, s.status::text, s.last_token_number, s.current_serving_token,
                       COUNT(o.id) AS orders, COUNT(DISTINCT o.token_number) AS distinct_tokens,
                       COALESCE(MAX(o.token_number), 0) AS max_token
                  FROM service_sessions s LEFT JOIN orders o ON o.session_id=s.id
                 WHERE s.id=:sid GROUP BY s.id
            """), {"sid": counter["session_id"]})).mappings().one()
            return dict(row)

    async def queue_state(self, counters: list[dict]) -> dict:
        states = {}
        async with self.engine.connect() as db:
            for counter in counters:
                row = (await db.execute(text("""
                    SELECT s.id,s.last_token_number,s.current_serving_token,s.status::text,
                           COUNT(o.id) AS committed_orders,
                           COUNT(o.id) FILTER (WHERE o.status IN ('PENDING','PLACED','IN_PREPARATION','READY_FOR_PICKUP')) AS waiting_or_in_service
                      FROM service_sessions s LEFT JOIN orders o ON o.session_id=s.id
                     WHERE s.id=:sid GROUP BY s.id
                """), {"sid": counter["session_id"]})).mappings().one()
                states[str(counter["session_id"])] = dict(row)
        return states

    async def verify_stage_sessions(self) -> dict:
        checks = {}
        for name, counter in self.stage["counters"].items():
            state = await self.session_state(counter)
            checks[name] = {"last_token_number": state["last_token_number"], "current_serving_token": state["current_serving_token"],
                            "committed_orders": state["orders"], "distinct_tokens": state["distinct_tokens"],
                            "max_token": state["max_token"], "token_history_matches":
                            (state["orders"] == state["distinct_tokens"] and state["last_token_number"] == state["max_token"])}
        return {"checks": checks, "valid": all(item["token_history_matches"] for item in checks.values())}

    async def wait_for_query(self, pattern: str, timeout: float = 10.0) -> dict:
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            async with self.engine.connect() as db:
                row = (await db.execute(text("""
                    SELECT pid, state, wait_event_type, wait_event, query_start,
                           clock_timestamp() - query_start AS elapsed
                      FROM pg_stat_activity
                     WHERE datname=current_database() AND pid<>pg_backend_pid()
                       AND state='active' AND query ILIKE :pattern
                     ORDER BY query_start LIMIT 1
                """), {"pattern": f"%{pattern}%"})).mappings().first()
            if row:
                return {key: str(value) for key, value in row.items()}
            await asyncio.sleep(.025)
        raise TimeoutError(f"No active PostgreSQL statement matching '{pattern}' observed before timeout.")

    async def db_scalar(self, query: str, params: dict | None = None):
        async with self.engine.connect() as db:
            return (await db.execute(text(query), params or {})).scalar()

    async def save_baseline_db_snapshot(self, baseline_max_order_id: int | None = None) -> dict:
        snapshot = {}
        async with self.engine.connect() as db:
            snapshot["baseline_max_order_id"] = int(baseline_max_order_id if baseline_max_order_id is not None else
                (await db.execute(text("SELECT COALESCE(MAX(id),0) FROM orders"))).scalar())
            params = {"max_id": snapshot["baseline_max_order_id"]}
            snapshot["existing_order_count"] = int((await db.execute(text("SELECT COUNT(*) FROM orders WHERE id<=:max_id"), params)).scalar())
            snapshot["existing_item_count"] = int((await db.execute(text("SELECT COUNT(*) FROM order_items WHERE order_id<=:max_id"), params)).scalar())
            snapshot["existing_order_fingerprint"] = (await db.execute(text("""
                SELECT md5(COALESCE(string_agg(id::text || ':' || user_id::text || ':' || session_id::text || ':' ||
                    token_number::text || ':' || total_amount::text || ':' || idempotency_key || ':' || status::text,
                    ',' ORDER BY id), '')) FROM orders WHERE id<=:max_id
            """), params)).scalar()
            snapshot["existing_item_fingerprint"] = (await db.execute(text("""
                SELECT md5(COALESCE(string_agg(id::text || ':' || order_id::text || ':' || menu_item_id::text || ':' ||
                    item_name_snapshot || ':' || unit_price::text || ':' || quantity::text || ':' || subtotal::text,
                    ',' ORDER BY id), '')) FROM order_items WHERE order_id<=:max_id
            """), params)).scalar()
        return snapshot

    def save(self, name: str, value: dict) -> None:
        value.setdefault("recorded_at_utc", datetime.now(timezone.utc).isoformat())
        self.results_dir.mkdir(parents=True, exist_ok=True)
        (self.results_dir / f"{name}.json").write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")
        is_valid = value.get("valid", value.get("unexpected", 0) == 0)
        self.completed.append({"scenario": name, "status": "passed" if is_valid else "failed"})

    async def shared_ip_rate_limit(self) -> dict:
        accounts = self.fixture_accounts()[:6]
        specs = [{"method": "POST", "path": "/api/v1/auth/login",
                  "headers": {"Content-Type": "application/x-www-form-urlencoded"},
                  "body": form_login_body(account["email"], account["password"] + "-incorrect"),
                  "ip": source_ip(i, shared=True)} for i, account in enumerate(accounts)]
        started = time.time()
        rows, dispatch = await synchronized_requests(self.host, self.port, specs)
        result = summarized("rate-limit-shared-ip-auth", started, rows, dispatch)
        result["expected_unauthorized_401"] = sum(r.get("status") == 401 for r in rows)
        result["expected_rate_limited_429"] = sum(r.get("status") == 429 for r in rows)
        result["valid"] = result["expected_unauthorized_401"] == 5 and result["expected_rate_limited_429"] == 1
        self.save("rate-limit-shared-ip-auth", result)
        return result

    async def database_integrity(self) -> dict:
        stage_sessions = [int(value["session_id"]) for value in self.stage["counters"].values()]
        async with self.engine.connect() as db:
            integrity = {}
            integrity["duplicate_session_tokens"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM (SELECT session_id,token_number FROM orders
                GROUP BY session_id,token_number HAVING COUNT(*)>1) x
            """))).scalar())
            integrity["duplicate_idempotency_keys"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM (SELECT idempotency_key FROM orders GROUP BY idempotency_key HAVING COUNT(*)>1) x
            """))).scalar())
            integrity["orphaned_order_items"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM order_items i LEFT JOIN orders o ON o.id=i.order_id WHERE o.id IS NULL
            """))).scalar())
            integrity["order_total_mismatches"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM orders o LEFT JOIN (SELECT order_id,SUM(subtotal) amount FROM order_items GROUP BY order_id) i
                ON i.order_id=o.id WHERE COALESCE(i.amount,0)<>o.total_amount
            """))).scalar())
            integrity["item_snapshot_ownership_mismatches"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM order_items oi JOIN orders o ON o.id=oi.order_id
                JOIN menu_items mi ON mi.id=oi.menu_item_id JOIN service_sessions s ON s.id=o.session_id
                JOIN counters c ON c.id=s.counter_id
                WHERE mi.counter_id<>s.counter_id OR mi.canteen_id<>c.canteen_id
            """))).scalar())
            integrity["closed_sessions_with_unfinished_orders"] = int((await db.execute(text("""
                SELECT COUNT(*) FROM orders o JOIN service_sessions s ON s.id=o.session_id
                WHERE s.status='CLOSED' AND o.status IN ('PENDING','PLACED','IN_PREPARATION','READY_FOR_PICKUP')
            """))).scalar())
            params = {"ids": stage_sessions}
            integrity["stage_session_state"] = (await db.execute(text("""
                SELECT s.id,s.status::text,s.last_token_number,s.current_serving_token,
                       COUNT(o.id) AS orders,COUNT(DISTINCT o.token_number) AS distinct_tokens,
                       COALESCE(MAX(o.token_number),0) AS max_token,
                       COUNT(*) FILTER (WHERE o.status IN ('PENDING','PLACED','IN_PREPARATION','READY_FOR_PICKUP')
                                         AND s.status='CLOSED') AS unfinished_closed
                FROM service_sessions s LEFT JOIN orders o ON o.session_id=s.id
                WHERE s.id=ANY(:ids) GROUP BY s.id ORDER BY s.id
            """), params)).mappings().all()
            integrity["stage_sessions"] = [dict(row) for row in integrity["stage_session_state"]]
            integrity["stage_token_history_mismatches"] = sum(
                int(row["orders"] != row["distinct_tokens"] or row["last_token_number"] != row["max_token"])
                for row in integrity["stage_sessions"]
            )
            integrity["stage_unfinished_closed_orders"] = sum(int(row["unfinished_closed"]) for row in integrity["stage_sessions"])
        integrity["valid"] = all(value == 0 for key, value in integrity.items()
                                  if key not in {"stage_session_state", "stage_sessions", "valid"})
        integrity["valid"] = integrity["valid"] and integrity["stage_token_history_mismatches"] == 0 and integrity["stage_unfinished_closed_orders"] == 0
        return integrity

    async def closure_races(self) -> dict:
        order_counter = self.stage["counters"]["order-wins"]
        close_counter = self.stage["counters"]["closure-wins"]

        async def add_trigger(kind: str, session_id: int) -> tuple[str, str, str]:
            suffix = uuid.uuid4().hex[:10]
            fn, trigger = f"sqms_s112_{kind}_{suffix}", f"sqms_s112_{kind}_trg_{suffix}"
            if kind == "order_pause":
                table, event = "orders", "BEFORE INSERT"
                body = f"BEGIN IF NEW.session_id={int(session_id)} THEN PERFORM pg_sleep(2.0); END IF; RETURN NEW; END"
            else:
                table, event = "service_sessions", "BEFORE UPDATE OF status"
                body = f"BEGIN IF NEW.id={int(session_id)} AND NEW.status::text='CLOSED' THEN PERFORM pg_sleep(2.0); END IF; RETURN NEW; END"
            async with self.engine.begin() as db:
                await db.execute(text(f"CREATE FUNCTION public.{fn}() RETURNS trigger LANGUAGE plpgsql AS $$ {body} $$"))
                await db.execute(text(f"CREATE TRIGGER {trigger} {event} ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.{fn}()"))
            return table, trigger, fn

        async def remove_trigger(objects):
            table, trigger, fn = objects
            async with self.engine.begin() as db:
                await db.execute(text(f"DROP TRIGGER IF EXISTS {trigger} ON public.{table}"))
                await db.execute(text(f"DROP FUNCTION IF EXISTS public.{fn}()"))

        gate = await add_trigger("order_pause", order_counter["session_id"])
        spec = self.order_spec(20, order_counter, key=f"s112-order-wins-{uuid.uuid4().hex}")
        order_task = asyncio.create_task(request(self.host, self.port, "POST", spec["path"],
                                  headers=spec["headers"], body=spec["body"], ip=spec["ip"], timeout=30))
        try:
            observed_insert = await self.wait_for_query("INSERT INTO orders")
            close_task = asyncio.create_task(self.close_session(order_counter, ip_index=51))
            order_response, close_response = await asyncio.gather(order_task, close_task)
        finally:
            if not order_task.done():
                order_task.cancel()
            await remove_trigger(gate)
        body = order_response.get("body") if isinstance(order_response.get("body"), dict) else {}
        order_wins = {"postgres_insert_observation": observed_insert, "order_status": order_response.get("status"),
                      "close_conflict_status": close_response.get("status"), "valid":
                      order_response.get("status") == 201 and close_response.get("status") == 409
                      and observed_insert.get("wait_event") == "PgSleep"}
        if body.get("id"):
            for status in ("IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED"):
                progressed = await self.status_change(order_counter, int(body["id"]), "order-wins", status, 52)
                if progressed.get("status") != 200:
                    order_wins["fulfillment_error_status"] = progressed.get("status")
                    break
            order_wins["final_close_status"] = (await self.close_session(order_counter, ip_index=53)).get("status")
            order_wins["valid"] = order_wins["valid"] and order_wins["final_close_status"] == 200
        self.save("closure-race-order-wins", order_wins)

        gate = await add_trigger("close_pause", close_counter["session_id"])
        close_task = asyncio.create_task(self.close_session(close_counter, ip_index=60))
        try:
            observed_close = await self.wait_for_query("UPDATE service_sessions")
            rejected_order = await self.one_order(21, close_counter, key=f"s112-close-wins-{uuid.uuid4().hex}")
            close_response = await close_task
        finally:
            if not close_task.done():
                close_task.cancel()
            await remove_trigger(gate)
        close_wins = {"postgres_update_observation": observed_close, "close_status": close_response.get("status"),
                      "order_status_after_closed": rejected_order.get("status"),
                      "api_contract_expected_order_status": 409,
                      "implementation_order_status": 404,
                      "contract_status_discrepancy": rejected_order.get("status") == 404,
                      "valid": close_response.get("status") == 200 and rejected_order.get("status") in {404, 409}
                              and observed_close.get("wait_event") == "PgSleep"}
        close_wins["integrity_valid"] = (await self.database_integrity())["valid"]
        close_wins["valid"] = close_wins["valid"] and close_wins["integrity_valid"]
        self.save("closure-race-close-wins", close_wins)
        result = {"order_wins": order_wins, "closure_wins": close_wins,
                  "valid": order_wins["valid"] and close_wins["valid"]}
        self.save("closure-races", result)
        return result

    async def rollback_suite(self) -> dict:
        counter = self.stage["counters"]["rollback"]
        account_index = 23
        start_state = await self.session_state(counter)
        cases: list[dict] = []

        async def test_case(label: str, expected: set[int], *, item: dict | None = None):
            before = await self.session_state(counter)
            orders_before = int(before["orders"])
            response = await self.one_order(account_index, counter, key=f"s112-rollback-{label}-{uuid.uuid4().hex}", item=item)
            after = await self.session_state(counter)
            no_partial_order = int(after["orders"]) == orders_before
            valid = (response.get("status") in expected
                     and before["last_token_number"] == after["last_token_number"]
                     and no_partial_order)
            cases.append({"case": label, "http_status": response.get("status"),
                          "token_before": before["last_token_number"], "token_after": after["last_token_number"],
                          "orders_before": orders_before, "orders_after": int(after["orders"]),
                          "no_partial_order": no_partial_order, "valid": valid})

        await test_case("invalid-menu-item", {404}, item={"item_id": 2_000_000_000, "price": "8.25"})
        async with self.engine.begin() as db:
            await db.execute(text("UPDATE menu_items SET is_available=false WHERE id=:id"), {"id": counter["item_id"]})
        try:
            await test_case("unavailable-item", {409})
        finally:
            async with self.engine.begin() as db:
                await db.execute(text("UPDATE menu_items SET is_available=true WHERE id=:id"), {"id": counter["item_id"]})
        async with self.engine.begin() as db:
            await db.execute(text("UPDATE categories SET is_active=false WHERE id=:id"), {"id": self.stage["category_id"]})
        try:
            await test_case("inactive-category", {409})
        finally:
            async with self.engine.begin() as db:
                await db.execute(text("UPDATE categories SET is_active=true WHERE id=:id"), {"id": self.stage["category_id"]})
        await test_case("cross-counter-item", {400}, item=self.stage["counters"]["multi-counter-1"])

        closed = self.stage["counters"]["closure-wins"]
        before = await self.session_state(closed)
        response = await self.one_order(account_index, closed, key=f"s112-rollback-closed-{uuid.uuid4().hex}")
        after = await self.session_state(closed)
        closed_no_partial_order = int(before["orders"]) == int(after["orders"])
        cases.append({"case": "closed-session", "http_status": response.get("status"),
                      "token_unchanged": before["last_token_number"] == after["last_token_number"],
                      "orders_before": int(before["orders"]), "orders_after": int(after["orders"]),
                      "no_partial_order": closed_no_partial_order,
                      "api_contract_expected_status": 409,
                      "implementation_status": 404,
                      "contract_status_discrepancy": response.get("status") == 404,
                      "valid": response.get("status") in {404, 409} and before["last_token_number"] == after["last_token_number"]
                              and closed_no_partial_order})

        suffix = uuid.uuid4().hex[:10]
        fn, trigger = f"sqms_s112_fail_{suffix}", f"sqms_s112_fail_trg_{suffix}"
        body = f"BEGIN IF NEW.session_id={int(counter['session_id'])} THEN RAISE EXCEPTION 'controlled stage11_2 rollback'; END IF; RETURN NEW; END"
        async with self.engine.begin() as db:
            await db.execute(text(f"CREATE FUNCTION public.{fn}() RETURNS trigger LANGUAGE plpgsql AS $$ {body} $$"))
            await db.execute(text(f"CREATE TRIGGER {trigger} BEFORE INSERT ON public.orders FOR EACH ROW EXECUTE FUNCTION public.{fn}()"))
        forced_before = await self.session_state(counter)
        try:
            forced = await self.one_order(account_index + 1, counter, key=f"s112-forced-{uuid.uuid4().hex}")
        finally:
            async with self.engine.begin() as db:
                await db.execute(text(f"DROP TRIGGER IF EXISTS {trigger} ON public.orders"))
                await db.execute(text(f"DROP FUNCTION IF EXISTS public.{fn}()"))
        forced_after = await self.session_state(counter)
        forced_no_partial_order = int(forced_before["orders"]) == int(forced_after["orders"])
        cases.append({"case": "forced-failure-after-token-allocation", "http_status": forced.get("status"),
                      "token_before": forced_before["last_token_number"], "token_after": forced_after["last_token_number"],
                      "orders_before": int(forced_before["orders"]), "orders_after": int(forced_after["orders"]),
                      "no_partial_order": forced_no_partial_order,
                      "valid": forced.get("status") is not None and forced.get("status") >= 500
                               and forced_before["last_token_number"] == forced_after["last_token_number"]
                               and forced_no_partial_order})
        valid_order = await self.one_order(account_index + 1, counter, key=f"s112-after-rollback-{uuid.uuid4().hex}")
        end_state = await self.session_state(counter)
        cases.append({"case": "valid-order-after-rollback", "http_status": valid_order.get("status"),
                      "next_token": (valid_order.get("body") or {}).get("token_number") if isinstance(valid_order.get("body"), dict) else None,
                      "expected_token": forced_before["last_token_number"] + 1,
                      "valid": valid_order.get("status") == 201 and end_state["last_token_number"] == forced_before["last_token_number"] + 1})

        result = {"session_start_state": start_state, "cases": cases, "valid": all(case["valid"] for case in cases)}
        self.save("transaction-rollback", result)
        return result

    async def queue_activity_suite(self) -> dict:
        queue_counter = self.stage["counters"]["multi-counter-1"]
        queue_before = await self.session_state(queue_counter)
        order_specs = [self.order_spec(index, queue_counter, key=f"s112-queue-race-{uuid.uuid4().hex}")
                       for index in range(300, 350)]
        path = (f"/api/v1/canteens/{self.canteen_id}/counters/{queue_counter['id']}"
                f"/sessions/{queue_counter['session_id']}/serve-next")
        serve_spec = {"method": "POST", "path": path,
                      "headers": {"Authorization": f"Bearer {self.role_tokens['operator:multi-counter-1']}",
                                  "Content-Type": "application/json"},
                      "body": json_body({"expected_current_token": queue_before["current_serving_token"]}),
                      "ip": source_ip(101)}
        started = time.time()
        rows, dispatch = await synchronized_requests(self.host, self.port, order_specs + [serve_spec], timeout=25)
        order_rows, serve_response = rows[:-1], rows[-1]
        queue_after = await self.session_state(queue_counter)
        result = summarized("staff-queue-advance-during-order-burst", started, order_rows, dispatch)
        result["committed_orders"] = sum(row.get("status") == 201 for row in order_rows)
        result["serve_next_status"] = serve_response.get("status")
        result["serve_dispatch_offset_ms"] = serve_response.get("dispatch_offset_ms")
        result["serving_token_before"] = queue_before["current_serving_token"]
        result["serving_token_after"] = queue_after["current_serving_token"]
        result["serving_token_advance"] = queue_after["current_serving_token"] - queue_before["current_serving_token"]
        result["valid"] = (result["committed_orders"] == 50 and serve_response.get("status") == 200
                            and result["serving_token_advance"] == 1)
        result["integrity_valid"] = (await self.database_integrity())["valid"]
        result["valid"] = result["valid"] and result["integrity_valid"]
        self.save("staff-queue-advance-during-order-burst", result)
        return result

    async def staff_suite(self) -> dict:
        queue_activity = await self.queue_activity_suite()
        counter = self.stage["counters"]["staff-operations"]
        created = await asyncio.gather(*(
            self.one_order(index, counter, key=f"s112-staff-order-{uuid.uuid4().hex}") for index in range(30, 50)
        ))
        order_ids = [(row.get("body") or {}).get("id") for row in created if isinstance(row.get("body"), dict)]
        path = (f"/api/v1/canteens/{self.canteen_id}/counters/{counter['id']}"
                f"/sessions/{counter['session_id']}/serve-next")
        serve_started = time.time()
        serve_rows, serve_dispatch = await synchronized_requests(self.host, self.port, [
            {"method": "POST", "path": path,
             "headers": {"Authorization": f"Bearer {self.role_tokens['operator:staff-operations']}", "Content-Type": "application/json"},
             "body": json_body({"expected_current_token": 0}), "ip": source_ip(i)} for i in range(20)
        ])
        serve = summarized("staff-same-expected-token", serve_started, serve_rows, serve_dispatch)
        serve["success_responses"] = sum(row.get("status") == 200 for row in serve_rows)
        serve["stale_conflicts"] = sum(row.get("status") == 409 for row in serve_rows)
        serve["valid"] = serve["success_responses"] == 1 and serve["stale_conflicts"] == 19
        serve["integrity_valid"] = (await self.database_integrity())["valid"]
        serve["valid"] = serve["valid"] and serve["integrity_valid"]
        self.save("staff-same-expected-token", serve)

        same_order_id = order_ids[0] if order_ids else -1
        status_path = f"{path.rsplit('/serve-next', 1)[0]}/orders/{same_order_id}/status"
        status_started = time.time()
        status_rows, status_dispatch = await synchronized_requests(self.host, self.port, [
            {"method": "PATCH", "path": status_path,
             "headers": {"Authorization": f"Bearer {self.role_tokens['operator:staff-operations']}", "Content-Type": "application/json"},
             "body": json_body({"status": "IN_PREPARATION"}), "ip": source_ip(i + 20)} for i in range(10)
        ])
        status = summarized("staff-same-order-status-race", status_started, status_rows, status_dispatch)
        status["success_responses"] = sum(row.get("status") == 200 for row in status_rows)
        status["transition_conflicts"] = sum(row.get("status") in {400, 409} for row in status_rows)
        status["valid"] = status["success_responses"] == 1 and status["transition_conflicts"] == 9
        status["integrity_valid"] = (await self.database_integrity())["valid"]
        status["valid"] = status["valid"] and status["integrity_valid"]
        self.save("staff-same-order-status-race", status)

        cross_updates = []
        for i in range(1, 5):
            multi = self.stage["counters"][f"multi-counter-{i}"]
            order = await self.one_order(100 + i, multi, key=f"s112-counter-staff-{uuid.uuid4().hex}")
            order_id = (order.get("body") or {}).get("id") if isinstance(order.get("body"), dict) else None
            if order_id:
                updated = await self.status_change(multi, int(order_id), f"multi-counter-{i}", "IN_PREPARATION", 80 + i)
                updated_status = updated.get("status")
            else:
                updated_status = None
            cross_updates.append({"counter": i, "order_status": order.get("status"), "update_status": updated_status,
                                  "valid": order.get("status") == 201 and updated_status == 200})

        terminal_order = order_ids[1] if len(order_ids) > 1 else None
        terminal_statuses = []
        if terminal_order:
            for next_status in ("IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED"):
                response = await self.status_change(counter, int(terminal_order), "staff-operations", next_status, 90)
                terminal_statuses.append(response.get("status"))
            reopened = await self.status_change(counter, int(terminal_order), "staff-operations", "IN_PREPARATION", 91)
            terminal_reopen_status = reopened.get("status")
        else:
            terminal_reopen_status = None

        fulfillment_order = order_ids[2] if len(order_ids) > 2 else None
        if fulfillment_order:
            fulfillment_response, close_during_fulfillment = await asyncio.gather(
                self.status_change(counter, int(fulfillment_order), "staff-operations", "IN_PREPARATION", 92),
                self.close_session(counter, ip_index=93),
            )
            closure_fulfillment = {"status_update": fulfillment_response.get("status"),
                                   "close_status": close_during_fulfillment.get("status"),
                                   "session_state": await self.session_state(counter),
                                   "valid": fulfillment_response.get("status") == 200 and close_during_fulfillment.get("status") == 409}
        else:
            closure_fulfillment = {"valid": False, "reason": "no test order available"}

        cashier = self.stage["cashier"]
        cash_path = path
        before = await self.session_state(counter)
        unauthorized = await request(self.host, self.port, "POST", cash_path,
                     headers={"Authorization": f"Bearer {self.tokens[int(cashier['id'])]}", "Content-Type": "application/json"},
                     body=json_body({"expected_current_token": before["current_serving_token"]}), ip="127.0.0.254")
        after = await self.session_state(counter)
        cashier_result = {"http_status": unauthorized.get("status"),
                          "queue_token_unchanged": before["current_serving_token"] == after["current_serving_token"],
                          "valid": unauthorized.get("status") == 403 and before["current_serving_token"] == after["current_serving_token"]}

        result = {"queue_during_order_burst": queue_activity, "prepared_orders": len(order_ids), "same_expected_token": serve,
                  "same_order_status_race": status, "independent_counter_staff_updates": cross_updates,
                  "terminal_statuses": terminal_statuses, "terminal_reopen_status": terminal_reopen_status,
                  "close_during_fulfillment": closure_fulfillment,
                  "cashier_unauthorized": cashier_result,
                  "valid": queue_activity["valid"] and len(order_ids) == 20 and serve["valid"] and status["valid"]
                           and all(row["valid"] for row in cross_updates)
                           and terminal_statuses == [200, 200, 200] and terminal_reopen_status == 409
                           and closure_fulfillment["valid"]
                           and cashier_result["valid"]}
        self.save("staff-concurrency", result)
        return result
