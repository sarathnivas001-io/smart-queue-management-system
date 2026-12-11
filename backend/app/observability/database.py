"""SQLAlchemy async engine instrumentation using sync-engine pool events."""

from __future__ import annotations

import time
import weakref

from sqlalchemy import event

from app.observability.metrics import (
    DB_POOL_CAPACITY,
    DB_POOL_CHECKED_OUT,
    DB_POOL_IDLE,
    DB_POOL_OVERFLOW_ACTIVE,
    DB_POOL_OVERFLOW_CAPACITY,
    DB_QUERY_DURATION,
    DB_QUERY_ERRORS,
    DB_TRANSACTION_DURATION,
    DB_TRANSACTIONS,
)

_instrumented_engines: weakref.WeakSet = weakref.WeakSet()
_primary_pool_bound = False


def instrument_engine(async_engine, *, pool_size: int, max_overflow: int) -> None:
    """Attach listeners exactly once; report measured pool state and configured limits separately."""
    global _primary_pool_bound
    if async_engine in _instrumented_engines:
        return
    _instrumented_engines.add(async_engine)
    sync_engine = async_engine.sync_engine
    pool = async_engine.pool

    if not _primary_pool_bound:
        DB_POOL_CHECKED_OUT.set_function(lambda: max(0, int(pool.checkedout())))
        DB_POOL_IDLE.set_function(lambda: max(0, int(pool.checkedin())))
        DB_POOL_OVERFLOW_ACTIVE.set_function(lambda: max(0, int(pool.overflow())))
        DB_POOL_CAPACITY.set(pool_size + max_overflow)
        DB_POOL_OVERFLOW_CAPACITY.set(max_overflow)
        _primary_pool_bound = True

    @event.listens_for(sync_engine, "before_cursor_execute")
    def query_started(_connection, _cursor, _statement, _parameters, context, _executemany):
        context._sqms_query_started = time.perf_counter()

    @event.listens_for(sync_engine, "after_cursor_execute")
    def query_completed(_connection, _cursor, _statement, _parameters, context, _executemany):
        started = getattr(context, "_sqms_query_started", None)
        if started is not None:
            DB_QUERY_DURATION.observe(time.perf_counter() - started)
            context._sqms_query_started = None

    @event.listens_for(sync_engine, "handle_error")
    def query_failed(exception_context):
        DB_QUERY_ERRORS.inc()
        context = exception_context.execution_context
        started = getattr(context, "_sqms_query_started", None) if context is not None else None
        if started is not None:
            DB_QUERY_DURATION.observe(time.perf_counter() - started)
            context._sqms_query_started = None

    @event.listens_for(sync_engine, "begin")
    def transaction_started(connection):
        connection.info["_sqms_transaction_started"] = time.perf_counter()

    def finish_transaction(connection, outcome: str) -> None:
        started = connection.info.pop("_sqms_transaction_started", None)
        if started is not None:
            DB_TRANSACTION_DURATION.observe(time.perf_counter() - started)
            DB_TRANSACTIONS.labels(outcome=outcome).inc()

    @event.listens_for(sync_engine, "commit")
    def transaction_committed(connection):
        finish_transaction(connection, "commit")

    @event.listens_for(sync_engine, "rollback")
    def transaction_rolled_back(connection):
        finish_transaction(connection, "rollback")
