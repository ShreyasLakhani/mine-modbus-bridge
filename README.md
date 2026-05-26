# mine-modbus-bridge

Modbus TCP → REST bridge for mine pump PLC telemetry.

---

## Architecture

```
┌─────────────────┐     Modbus TCP     ┌─────────────────┐     SQL      ┌──────────────┐
│  plc-simulator  │◄──────────────────►│     bridge      │────────────►│   postgres   │
│  (pymodbus 3.x) │     port 5020      │   (FastAPI)     │  port 5432  │  (16-alpine) │
│                 │                     │   port 8000     │             │              │
└─────────────────┘                     └─────────────────┘             └──────────────┘
                                              ▲
                                              │ REST API
                                              │
                                         curl / browser
```

Three Docker Compose services on a shared `bridge` network:

| Service | Role | Port |
|---------|------|------|
| **plc-simulator** | pymodbus 3.x Modbus TCP server emulating a mine pump PLC | 5020 |
| **bridge** | FastAPI app that polls the simulator and exposes a REST API | 8000 |
| **postgres** | PostgreSQL 16 for historical telemetry storage | 5432 |

---

## Modbus Protocol Primer

### What is Modbus?

Modbus is a serial/TCP communication protocol originally published by Modicon in **1979**. Despite its age, it remains the most widely deployed protocol in industrial automation, SCADA, and IIoT systems. It follows a **master/slave** (client/server) model: the master device polls data by reading and writing **registers** on one or more slave devices. Each slave is identified by a unit address (1–247).

The protocol is simple by design — there is no authentication, no encryption, and no session management. A request frame contains a function code and a register address; the slave responds with the requested data or an exception code.

### Register Types

Modbus defines four distinct data tables. Each table serves a different purpose, reflecting the physical I/O of a PLC:

| Type | Access | Size | Function Codes | Use Case |
|------|--------|------|----------------|----------|
| **Coils** | Read/Write | 1 bit | FC 01 (read), FC 05 (write single), FC 15 (write multiple) | Digital outputs — switches, enables |
| **Discrete Inputs** | Read Only | 1 bit | FC 02 (read) | Digital inputs — sensors, buttons |
| **Holding Registers** | Read/Write | 16 bit (0–65535) | FC 03 (read), FC 06 (write single), FC 16 (write multiple) | Setpoints, measured values |
| **Input Registers** | Read Only | 16 bit (0–65535) | FC 04 (read) | Sensor readings, counters |

### Why Four Types?

The separation reflects physical PLC I/O architecture:

- **Coils** map to **relay outputs** — things the master can switch on/off (e.g., pump enable).
- **Discrete Inputs** map to **limit switches, buttons, and binary sensors** — read-only digital signals.
- **Holding Registers** store **operator setpoints and read/write analog values** — the master can both read and write these.
- **Input Registers** represent **sensor ADC values and counters** — read-only analog data from the field.

This design means a master can never accidentally overwrite a sensor reading (input register) or a physical switch state (discrete input). Write access is explicitly limited to coils and holding registers.

### Modbus TCP vs RTU

| | RTU | TCP |
|-|-----|-----|
| **Transport** | Serial (RS-485 / RS-232) | TCP/IP (Ethernet) |
| **Framing** | Address + PDU + CRC-16 | MBAP header + PDU |
| **Addressing** | Unit ID (1–247) | IP address + Unit ID |
| **Error Check** | CRC-16 in frame | TCP checksums |
| **Typical Use** | Field buses, legacy wiring | Modern plants, Docker/cloud |

The **PDU** (Protocol Data Unit) is identical in both modes — same function codes, same register addressing. TCP simply wraps the PDU in a **MBAP header** (transaction ID, protocol ID, length, unit ID) and sends it over a TCP socket.

This project uses **Modbus TCP** on port **5020** since we're running in Docker containers.

---

## Register Map for This Simulator

### Holding Registers (FC 03 / FC 06 — Read/Write)

| Address | Name | Unit | Description |
|---------|------|------|-------------|
| 0 | `pump_speed_rpm` | RPM | Current pump speed (0–1500) |
| 1 | `flow_rate_lpm` | L/min | Discharge flow rate |
| 2 | `pressure_kpa` | kPa | Discharge pressure |

### Input Registers (FC 04 — Read Only)

| Address | Name | Unit | Description |
|---------|------|------|-------------|
| 0 | `motor_temp_c` | °C | Motor winding temperature |
| 1 | `runtime_hours` | hours | Cumulative pump runtime |

### Coils (FC 01 / FC 05 — Read/Write)

| Address | Name | Description |
|---------|------|-------------|
| 0 | `pump_enabled` | Pump enable — ON (1) = running, OFF (0) = stopped |
| 1 | `alarm_active` | Set by simulator when temp > 80 °C or pressure > 500 kPa |

### Discrete Inputs (FC 02 — Read Only)

| Address | Name | Description |
|---------|------|-------------|
| 0 | `emergency_stop` | Always False in simulation (physical e-stop) |
| 1 | `low_flow_warning` | True when pump is enabled but flow < 50 L/min |

---

## Quick Start

```bash
git clone <repo>
cd mine-modbus-bridge
docker compose up --build
```

Wait for all three containers to start, then verify:

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{
  "connected": true,
  "uptime_seconds": 12.34,
  "last_poll_ts": "2026-05-25T22:00:00Z"
}
```

---

## API Reference

### `GET /health`

Health check endpoint. Returns Modbus connection status and service uptime.

```
GET http://localhost:8000/health
```

**Response** `200 OK`:
```json
{
  "connected": true,
  "uptime_seconds": 42.17,
  "last_poll_ts": "2026-05-25T22:00:00Z"
}
```

---

### `GET /pump/status`

Returns the current pump state read live from Modbus registers.

```
GET http://localhost:8000/pump/status
```

**Response** `200 OK`:
```json
{
  "pump_enabled": true,
  "pump_speed_rpm": 1437,
  "flow_rate_lpm": 174,
  "pressure_kpa": 489,
  "motor_temp_c": 72,
  "runtime_hours": 3,
  "alarm_active": false,
  "emergency_stop": false,
  "low_flow_warning": false
}
```

---

### `GET /pump/telemetry`

Returns historical telemetry records from PostgreSQL, newest first.

```
GET http://localhost:8000/pump/telemetry
GET http://localhost:8000/pump/telemetry?limit=50
```

**Response** `200 OK`:
```json
{
  "count": 2,
  "readings": [
    {
      "id": 42,
      "ts": "2026-05-25T22:00:04Z",
      "pump_enabled": true,
      "pump_speed_rpm": 1437,
      "flow_rate_lpm": 174,
      "pressure_kpa": 489,
      "motor_temp_c": 72,
      "runtime_hours": 3,
      "alarm_active": false
    },
    {
      "id": 41,
      "ts": "2026-05-25T22:00:02Z",
      "pump_enabled": true,
      "pump_speed_rpm": 1422,
      "flow_rate_lpm": 171,
      "pressure_kpa": 481,
      "motor_temp_c": 71,
      "runtime_hours": 3,
      "alarm_active": false
    }
  ]
}
```

---

### `POST /pump/enable`

Writes to pump enable coil (address 0) to start the pump.

```
POST http://localhost:8000/pump/enable
```

**Response** `200 OK`:
```json
{
  "success": true,
  "message": "Pump enabled",
  "status": {
    "pump_enabled": true,
    "pump_speed_rpm": 0,
    "flow_rate_lpm": 0,
    "pressure_kpa": 0,
    "motor_temp_c": 25,
    "runtime_hours": 0,
    "alarm_active": false,
    "emergency_stop": false,
    "low_flow_warning": true
  }
}
```

---

### `POST /pump/disable`

Writes to pump enable coil (address 0) to stop the pump.

```
POST http://localhost:8000/pump/disable
```

**Response** `200 OK`:
```json
{
  "success": true,
  "message": "Pump disabled",
  "status": {
    "pump_enabled": false,
    "pump_speed_rpm": 1024,
    "flow_rate_lpm": 123,
    "pressure_kpa": 346,
    "motor_temp_c": 68,
    "runtime_hours": 3,
    "alarm_active": false,
    "emergency_stop": false,
    "low_flow_warning": false
  }
}
```

---

## Tech Stack

| Component | Technology |
|-----------|------------|
| Language | Python 3.11 |
| Modbus Library | pymodbus 3.7 |
| Web Framework | FastAPI |
| Database Driver | asyncpg |
| Database | PostgreSQL 16 |
| Orchestration | Docker Compose |
| Logging | Structured JSON logging |

---

## Honest Scope & Limitations

This is a **portfolio proof-of-concept**, not production software. Known limitations:

- **Single PLC, single pump** — real mine sites have hundreds of devices on multiple Modbus networks.
- **No authentication or TLS** on the REST API or Modbus TCP connection. Production deployments require API keys, OAuth2, and VPN/TLS tunnels.
- **No Modbus exception handling for split registers** — 32-bit float/integer values require reading two consecutive 16-bit registers and combining them. This project uses single 16-bit registers only.
- **No SCADA/HMI frontend** — a real system would have an operator dashboard with real-time charts, alarm management, and historical trending.
- **No message broker** — production IIoT architectures typically include MQTT or Kafka for decoupled, event-driven telemetry pipelines.
- **Simulation only** — no real PLC hardware is involved. The simulator generates synthetic data with realistic drift and thermal inertia.

