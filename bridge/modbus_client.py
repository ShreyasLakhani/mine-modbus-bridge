"""Async Modbus TCP client wrapper around pymodbus 3.x."""

from __future__ import annotations

import logging

from pymodbus.client import AsyncModbusTcpClient

logger = logging.getLogger(__name__)

SLAVE_ID = 1


class ModbusClientWrapper:
    """Thin convenience layer over AsyncModbusTcpClient."""

    def __init__(self, host: str, port: int) -> None:
        self._host = host
        self._port = port
        self._client: AsyncModbusTcpClient | None = None

    async def connect(self) -> None:
        """Create the underlying client and open the TCP connection."""

        self._client = AsyncModbusTcpClient(
            host=self._host,
            port=self._port,
        )
        connected = await self._client.connect()
        if connected:
            logger.info("Modbus TCP connected to %s:%s", self._host, self._port)
        else:
            raise ConnectionError(
                f"Failed to connect to Modbus at {self._host}:{self._port}"
            )

    async def disconnect(self) -> None:
        """Gracefully close the TCP connection."""

        if self._client is not None:
            self._client.close()
            logger.info("Modbus TCP connection closed")

    async def is_connected(self) -> bool:
        """Return True when the underlying transport is alive."""

        if self._client is None:
            return False
        return self._client.connected

    async def read_pump_status(self) -> dict:
        """Read all pump-related registers and return a unified dict.

        Register map (must match plc-simulator):
            Holding registers 0-2 : speed_rpm, flow_rate_lpm, pressure_kpa
            Input registers  0-1 : motor_temp_c, runtime_hours
            Coils            0-1 : pump_enabled, alarm_active
            Discrete inputs  0-1 : emergency_stop, low_flow_warning
        """

        if self._client is None or not self._client.connected:
            raise ConnectionError("Modbus client is not connected")

        # --- Holding registers (read/write analogue) ---
        hr = await self._client.read_holding_registers(
            address=0, count=3, slave=SLAVE_ID
        )
        if hr.isError():
            raise IOError(f"Holding-register read failed: {hr}")

        # --- Input registers (read-only analogue) ---
        ir = await self._client.read_input_registers(
            address=0, count=2, slave=SLAVE_ID
        )
        if ir.isError():
            raise IOError(f"Input-register read failed: {ir}")

        # --- Coils (read/write boolean) ---
        co = await self._client.read_coils(address=0, count=2, slave=SLAVE_ID)
        if co.isError():
            raise IOError(f"Coil read failed: {co}")

        # --- Discrete inputs (read-only boolean) ---
        di = await self._client.read_discrete_inputs(
            address=0, count=2, slave=SLAVE_ID
        )
        if di.isError():
            raise IOError(f"Discrete-input read failed: {di}")

        return {
            "pump_speed_rpm": hr.registers[0],
            "flow_rate_lpm": hr.registers[1],
            "pressure_kpa": hr.registers[2],
            "motor_temp_c": ir.registers[0],
            "runtime_hours": ir.registers[1],
            "pump_enabled": bool(co.bits[0]),
            "alarm_active": bool(co.bits[1]),
            "emergency_stop": bool(di.bits[0]),
            "low_flow_warning": bool(di.bits[1]),
        }

    async def write_pump_enable(self, enabled: bool) -> None:
        """Write the pump-enable coil (address 0)."""

        if self._client is None or not self._client.connected:
            raise ConnectionError("Modbus client is not connected")

        result = await self._client.write_coil(
            address=0, value=enabled, slave=SLAVE_ID
        )
        if result.isError():
            raise IOError(f"Coil write failed: {result}")

        logger.info("Pump enable coil set to %s", enabled)
