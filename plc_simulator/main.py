"""
PLC Simulator – Mine Pump
=========================
A pymodbus 3.x async TCP server that simulates a mine-pump PLC with realistic
sensor drift, thermal inertia, and alarm logic.

Register map
------------
Holding registers (fx 3):
    0  pump_speed_rpm
    1  flow_rate_lpm
    2  pressure_kpa

Input registers (fx 4):
    0  motor_temp_c
    1  runtime_hours

Coils (fx 1):
    0  pump_enabled
    1  alarm_active

Discrete inputs (fx 2):
    0  emergency_stop
    1  low_flow_warning
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
import sys
import time
from typing import Any

from pymodbus.datastore import (
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSlaveContext,
)
from pymodbus.server import StartAsyncTcpServer

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
MODBUS_HOST: str = os.getenv("MODBUS_HOST", "0.0.0.0")
MODBUS_PORT: int = int(os.getenv("MODBUS_PORT", "5020"))
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

# ---------------------------------------------------------------------------
# Structured JSON logging
# ---------------------------------------------------------------------------

class _JsonFormatter(logging.Formatter):
    """Emit each log record as a single JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        log_obj: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_obj["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_obj)


def _configure_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(LOG_LEVEL)
    return logging.getLogger("plc_simulator")


logger = _configure_logging()

# ---------------------------------------------------------------------------
# Modbus function-code constants (pymodbus context keys)
# ---------------------------------------------------------------------------
FX_COILS: int = 1
FX_DISCRETE_INPUTS: int = 2
FX_HOLDING_REGISTERS: int = 3
FX_INPUT_REGISTERS: int = 4

# ---------------------------------------------------------------------------
# Simulation constants
# ---------------------------------------------------------------------------
TICK_INTERVAL: float = 1.0  # seconds

TARGET_SPEED_RPM: int = 1450
SPEED_RANDOM_WALK: int = 50
SPEED_MAX: int = 1500

FLOW_FACTOR: float = 0.12
PRESSURE_FACTOR: float = 2.8
NOISE_SCALE: float = 2.0

AMBIENT_TEMP_C: float = 25.0
THERMAL_INERTIA: float = 0.02

SPEED_DECAY_FACTOR: float = 0.7

ALARM_TEMP_THRESHOLD: float = 80.0
ALARM_PRESSURE_THRESHOLD: float = 500.0
LOW_FLOW_THRESHOLD: float = 50.0


# ---------------------------------------------------------------------------
# Datastore helpers
# ---------------------------------------------------------------------------

def _get(ctx: ModbusSlaveContext, fx: int, addr: int) -> int:
    """Read a single value from the datastore."""
    return ctx.getValues(fx, addr, count=1)[0]


def _set(ctx: ModbusSlaveContext, fx: int, addr: int, value: int | bool) -> None:
    """Write a single value to the datastore."""
    ctx.setValues(fx, addr, [int(value)])


# ---------------------------------------------------------------------------
# Simulation state (mutable floats for precision between ticks)
# ---------------------------------------------------------------------------

class SimulationState:
    """Holds floating-point simulation state between integer register writes."""

    def __init__(self) -> None:
        self.speed: float = 0.0
        self.flow: float = 0.0
        self.pressure: float = 0.0
        self.motor_temp: float = AMBIENT_TEMP_C
        self.runtime_hours: float = 0.0


# ---------------------------------------------------------------------------
# Simulation tick
# ---------------------------------------------------------------------------

def _simulation_tick(state: SimulationState, ctx: ModbusSlaveContext) -> None:
    """Advance the simulation by one tick and write values to the datastore."""

    # Read pump_enabled coil (set externally or by default)
    pump_enabled: bool = bool(_get(ctx, FX_COILS, 0))

    if pump_enabled:
        # Speed drifts toward TARGET_SPEED_RPM with random walk
        drift = random.randint(-SPEED_RANDOM_WALK, SPEED_RANDOM_WALK)
        state.speed += (TARGET_SPEED_RPM - state.speed) * 0.1 + drift
        state.speed = max(0.0, min(float(SPEED_MAX), state.speed))

        # Runtime
        state.runtime_hours += 1.0 / 3600.0

        # Target temperature based on speed ratio (65-85 °C)
        speed_ratio = state.speed / SPEED_MAX
        target_temp = 65.0 + speed_ratio * 20.0  # 65–85
        state.motor_temp += (target_temp - state.motor_temp) * THERMAL_INERTIA
    else:
        # Pump off – speed decays rapidly
        state.speed *= SPEED_DECAY_FACTOR
        if state.speed < 1.0:
            state.speed = 0.0

        # Cool down toward ambient
        state.motor_temp += (AMBIENT_TEMP_C - state.motor_temp) * THERMAL_INERTIA

    # Derived values
    state.flow = max(0.0, state.speed * FLOW_FACTOR + random.uniform(-NOISE_SCALE, NOISE_SCALE))
    state.pressure = max(0.0, state.flow * PRESSURE_FACTOR + random.uniform(-NOISE_SCALE, NOISE_SCALE))

    # --- Write to datastore (all as 16-bit unsigned integers) ---

    # Holding registers
    _set(ctx, FX_HOLDING_REGISTERS, 0, int(round(state.speed)))
    _set(ctx, FX_HOLDING_REGISTERS, 1, int(round(state.flow)))
    _set(ctx, FX_HOLDING_REGISTERS, 2, int(round(state.pressure)))

    # Input registers
    _set(ctx, FX_INPUT_REGISTERS, 0, int(round(state.motor_temp)))
    _set(ctx, FX_INPUT_REGISTERS, 1, int(round(state.runtime_hours)))

    # Alarm logic
    alarm_active: bool = state.motor_temp > ALARM_TEMP_THRESHOLD or state.pressure > ALARM_PRESSURE_THRESHOLD
    _set(ctx, FX_COILS, 1, alarm_active)

    # Discrete inputs
    _set(ctx, FX_DISCRETE_INPUTS, 0, False)  # emergency_stop stays False
    low_flow: bool = pump_enabled and state.flow < LOW_FLOW_THRESHOLD
    _set(ctx, FX_DISCRETE_INPUTS, 1, low_flow)

    logger.debug(
        "tick",
        extra={
            "pump_enabled": pump_enabled,
            "speed_rpm": round(state.speed, 1),
            "flow_lpm": round(state.flow, 1),
            "pressure_kpa": round(state.pressure, 1),
            "motor_temp_c": round(state.motor_temp, 1),
            "runtime_h": round(state.runtime_hours, 4),
            "alarm": alarm_active,
            "low_flow": low_flow,
        },
    )


# ---------------------------------------------------------------------------
# Async simulation loop
# ---------------------------------------------------------------------------

async def simulation_loop(
    context: ModbusServerContext,
    shutdown_event: asyncio.Event,
) -> None:
    """Run the simulation at a fixed tick rate until shutdown is requested."""

    slave_id: int = 1
    ctx: ModbusSlaveContext = context[slave_id]
    state = SimulationState()

    logger.info("Simulation loop started (tick=%.1fs)", TICK_INTERVAL)

    while not shutdown_event.is_set():
        _simulation_tick(state, ctx)
        try:
            await asyncio.wait_for(shutdown_event.wait(), timeout=TICK_INTERVAL)
        except asyncio.TimeoutError:
            pass  # normal – just means we tick again


# ---------------------------------------------------------------------------
# Server bootstrap
# ---------------------------------------------------------------------------

def _build_context() -> ModbusServerContext:
    """Create the Modbus datastore with zeroed blocks."""
    slave = ModbusSlaveContext(
        di=ModbusSequentialDataBlock(0, [0] * 100),  # discrete inputs
        co=ModbusSequentialDataBlock(0, [0] * 100),  # coils
        hr=ModbusSequentialDataBlock(0, [0] * 100),  # holding registers
        ir=ModbusSequentialDataBlock(0, [0] * 100),  # input registers
    )
    return ModbusServerContext(slaves=slave, single=True)


async def run_server() -> None:
    """Start the Modbus TCP server and the simulation loop."""

    context = _build_context()
    shutdown_event = asyncio.Event()

    # Graceful shutdown on SIGTERM / SIGINT
    loop = asyncio.get_running_loop()

    def _signal_handler() -> None:
        logger.info("Shutdown signal received")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _signal_handler)
        except NotImplementedError:
            # Windows does not support add_signal_handler; fall back
            signal.signal(sig, lambda s, f: _signal_handler())

    # Launch simulation as a background task
    sim_task = asyncio.create_task(simulation_loop(context, shutdown_event))

    logger.info(
        "Starting Modbus TCP server on %s:%d (unit_id=1)",
        MODBUS_HOST,
        MODBUS_PORT,
    )

    try:
        await StartAsyncTcpServer(
            context=context,
            address=(MODBUS_HOST, MODBUS_PORT),
        )
    except Exception:
        logger.exception("Server encountered an error")
        shutdown_event.set()
    finally:
        shutdown_event.set()
        await sim_task
        logger.info("Server shut down cleanly")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    try:
        asyncio.run(run_server())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
