"""Database health checking.

``check_health`` runs the minimal, business-logic-free connectivity
probe every infrastructure layer in this project exposes (compare
``BaseProvider.health_check`` and ``BaseStorage.health_check``): a
single ``SELECT 1``. This is not a "query" in the business sense — it
touches no table this application defines — it exists purely to prove
the engine can round-trip a statement and to measure latency and pool
pressure while doing so.
"""

from __future__ import annotations

import time

from sqlalchemy import text

from app.database.connection import DatabaseConnection
from app.database.types import DatabaseHealth, DatabaseHealthStatus


async def check_health(connection: DatabaseConnection) -> DatabaseHealth:
    """Check whether a database connection is currently usable.

    Args:
        connection: The connection to check. Must already be
            connected (see
            :meth:`~app.database.connection.DatabaseConnection.connect`);
            an unconnected connection is reported as ``UNKNOWN`` rather
            than raising, since "not yet initialized" is a distinct
            condition from "unhealthy".

    Returns:
        The current health status, including latency and pool
        utilization when the check could be performed.
    """
    if not connection.is_connected:
        return DatabaseHealth(
            status=DatabaseHealthStatus.UNKNOWN,
            connection_info=connection.get_connection_info(),
            detail="Connection has not been established yet.",
        )

    started = time.perf_counter()
    try:
        async with connection.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - reported as health status, not raised
        latency_ms = (time.perf_counter() - started) * 1000
        return DatabaseHealth(
            status=DatabaseHealthStatus.UNHEALTHY,
            connection_info=connection.get_connection_info(),
            latency_ms=latency_ms,
            detail=str(exc),
        )

    latency_ms = (time.perf_counter() - started) * 1000
    pool_info = connection.get_pool_info()
    status = (
        DatabaseHealthStatus.DEGRADED
        if pool_info.checked_out >= pool_info.pool_size + pool_info.max_overflow
        else DatabaseHealthStatus.HEALTHY
    )
    return DatabaseHealth(
        status=status,
        connection_info=connection.get_connection_info(),
        latency_ms=latency_ms,
        pool_info=pool_info,
    )
