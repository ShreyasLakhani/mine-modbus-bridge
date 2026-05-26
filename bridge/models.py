"""Pydantic response models for the bridge REST API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Health-check payload."""

    connected: bool
    uptime_seconds: float
    last_poll_ts: datetime | None


class PumpStatus(BaseModel):
    """Real-time pump register snapshot."""

    pump_enabled: bool
    pump_speed_rpm: int
    flow_rate_lpm: int
    pressure_kpa: int
    motor_temp_c: int
    runtime_hours: int
    alarm_active: bool
    emergency_stop: bool
    low_flow_warning: bool


class TelemetryReading(BaseModel):
    """Single historical telemetry row."""

    id: int
    ts: datetime
    pump_enabled: bool
    pump_speed_rpm: int
    flow_rate_lpm: int
    pressure_kpa: int
    motor_temp_c: int
    runtime_hours: int
    alarm_active: bool


class TelemetryResponse(BaseModel):
    """Paginated telemetry result."""

    count: int
    readings: list[TelemetryReading]


class CommandResponse(BaseModel):
    """Result of a write command to the PLC."""

    success: bool
    message: str
    status: PumpStatus | None = None
