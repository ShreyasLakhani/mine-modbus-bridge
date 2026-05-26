"""FastAPI REST endpoints for the Modbus bridge."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from db import get_recent_readings
from models import (
    CommandResponse,
    HealthResponse,
    PumpStatus,
    TelemetryReading,
    TelemetryResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    """Return Modbus connection status and service uptime."""

    try:
        modbus = request.app.state.modbus_client
        connected = await modbus.is_connected()
        uptime = time.monotonic() - request.app.state.start_time
        last_poll: datetime | None = request.app.state.last_poll_ts

        return HealthResponse(
            connected=connected,
            uptime_seconds=round(uptime, 2),
            last_poll_ts=last_poll,
        )
    except Exception as exc:
        logger.exception("Health check failed")
        return JSONResponse(
            status_code=503,
            content={"detail": f"Health check error: {exc}"},
        )


# ---------------------------------------------------------------------------
# Pump status (live from PLC)
# ---------------------------------------------------------------------------


@router.get("/pump/status", response_model=PumpStatus)
async def pump_status(request: Request) -> PumpStatus | JSONResponse:
    """Read all registers from the PLC and return current pump state."""

    try:
        modbus = request.app.state.modbus_client
        data = await modbus.read_pump_status()
        return PumpStatus(**data)
    except Exception as exc:
        logger.exception("Failed to read pump status")
        return JSONResponse(
            status_code=502,
            content={"detail": f"Modbus read error: {exc}"},
        )


# ---------------------------------------------------------------------------
# Telemetry (historical from Postgres)
# ---------------------------------------------------------------------------


@router.get("/pump/telemetry", response_model=TelemetryResponse)
async def pump_telemetry(
    request: Request, limit: int = 100
) -> TelemetryResponse | JSONResponse:
    """Return recent telemetry readings from the database."""

    try:
        pool = request.app.state.db_pool
        rows = await get_recent_readings(pool, limit=limit)
        readings = [TelemetryReading(**r) for r in rows]
        return TelemetryResponse(count=len(readings), readings=readings)
    except Exception as exc:
        logger.exception("Failed to fetch telemetry")
        return JSONResponse(
            status_code=500,
            content={"detail": f"Database error: {exc}"},
        )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@router.post("/pump/enable", response_model=CommandResponse)
async def pump_enable(request: Request) -> CommandResponse | JSONResponse:
    """Enable the pump via Modbus coil write."""

    try:
        modbus = request.app.state.modbus_client
        await modbus.write_pump_enable(True)
        data = await modbus.read_pump_status()
        return CommandResponse(
            success=True,
            message="Pump enabled",
            status=PumpStatus(**data),
        )
    except Exception as exc:
        logger.exception("Failed to enable pump")
        return JSONResponse(
            status_code=502,
            content={"detail": f"Modbus write error: {exc}"},
        )


@router.post("/pump/disable", response_model=CommandResponse)
async def pump_disable(request: Request) -> CommandResponse | JSONResponse:
    """Disable the pump via Modbus coil write."""

    try:
        modbus = request.app.state.modbus_client
        await modbus.write_pump_enable(False)
        data = await modbus.read_pump_status()
        return CommandResponse(
            success=True,
            message="Pump disabled",
            status=PumpStatus(**data),
        )
    except Exception as exc:
        logger.exception("Failed to disable pump")
        return JSONResponse(
            status_code=502,
            content={"detail": f"Modbus write error: {exc}"},
        )
