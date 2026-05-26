"""Database layer – asyncpg helpers for telemetry persistence."""

from __future__ import annotations

import asyncpg


async def init_db(pool: asyncpg.Pool) -> None:
    """Create the telemetry table and index if they do not exist."""

    async with pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id            BIGSERIAL PRIMARY KEY,
                ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
                pump_enabled  BOOLEAN,
                pump_speed    INTEGER,
                flow_rate     INTEGER,
                pressure      INTEGER,
                motor_temp    INTEGER,
                runtime_hours INTEGER,
                alarm_active  BOOLEAN
            );
            """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_telemetry_ts
            ON telemetry (ts DESC);
            """
        )


async def insert_reading(pool: asyncpg.Pool, reading: dict) -> None:
    """Insert a single telemetry reading into the database."""

    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO telemetry
                (pump_enabled, pump_speed, flow_rate, pressure,
                 motor_temp, runtime_hours, alarm_active)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            reading["pump_enabled"],
            reading["pump_speed_rpm"],
            reading["flow_rate_lpm"],
            reading["pressure_kpa"],
            reading["motor_temp_c"],
            reading["runtime_hours"],
            reading["alarm_active"],
        )


async def get_recent_readings(pool: asyncpg.Pool, limit: int = 100) -> list[dict]:
    """Return the most recent *limit* telemetry rows, newest first."""

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, ts, pump_enabled, pump_speed, flow_rate,
                   pressure, motor_temp, runtime_hours, alarm_active
            FROM telemetry
            ORDER BY ts DESC
            LIMIT $1
            """,
            limit,
        )

    return [
        {
            "id": r["id"],
            "ts": r["ts"],
            "pump_enabled": r["pump_enabled"],
            "pump_speed_rpm": r["pump_speed"],
            "flow_rate_lpm": r["flow_rate"],
            "pressure_kpa": r["pressure"],
            "motor_temp_c": r["motor_temp"],
            "runtime_hours": r["runtime_hours"],
            "alarm_active": r["alarm_active"],
        }
        for r in rows
    ]
