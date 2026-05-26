"""Mine-Modbus Bridge – FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import asyncpg
from fastapi import FastAPI

from config import settings
from db import init_db, insert_reading
from modbus_client import ModbusClientWrapper
from routes import router

# ---------------------------------------------------------------------------
# Structured JSON logging
# ---------------------------------------------------------------------------


def _configure_logging() -> None:
    """Set up structured JSON-ish logging to stdout."""

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt=(
                '{"ts":"%(asctime)s","level":"%(levelname)s",'
                '"logger":"%(name)s","msg":"%(message)s"}'
            ),
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.LOG_LEVEL.upper())


# ---------------------------------------------------------------------------
# Background polling task
# ---------------------------------------------------------------------------


async def _poll_loop(app: FastAPI) -> None:
    """Continuously read Modbus registers and persist to Postgres."""

    logger = logging.getLogger("poll_loop")
    while True:
        try:
            data = await app.state.modbus_client.read_pump_status()
            await insert_reading(app.state.db_pool, data)
            app.state.last_poll_ts = datetime.now(timezone.utc)
            logger.debug("Poll OK – speed=%s rpm", data.get("pump_speed_rpm"))
        except Exception:
            logger.exception("Polling error")

        await asyncio.sleep(settings.POLL_INTERVAL_SECONDS)


# ---------------------------------------------------------------------------
# Lifespan (startup / shutdown)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage DB pool, Modbus connection, and background poller."""

    _configure_logging()
    logger = logging.getLogger("lifespan")

    # ---- Database --------------------------------------------------------
    logger.info("Connecting to Postgres …")
    db_pool: asyncpg.Pool = await asyncpg.create_pool(dsn=settings.POSTGRES_DSN)
    await init_db(db_pool)
    logger.info("Database ready")

    # ---- Modbus ----------------------------------------------------------
    modbus = ModbusClientWrapper(settings.MODBUS_HOST, settings.MODBUS_PORT)

    max_retries = 30
    for attempt in range(1, max_retries + 1):
        try:
            await modbus.connect()
            break
        except Exception as exc:
            wait = min(attempt * 2, 10)
            logger.warning(
                "Modbus connect attempt %d/%d failed (%s) – retrying in %ds …",
                attempt,
                max_retries,
                exc,
                wait,
            )
            await asyncio.sleep(wait)
    else:
        logger.error("Could not connect to Modbus after %d attempts", max_retries)
        raise RuntimeError("Modbus connection failed")

    # ---- App state -------------------------------------------------------
    app.state.db_pool = db_pool
    app.state.modbus_client = modbus
    app.state.start_time = time.monotonic()
    app.state.last_poll_ts = None

    # ---- Background poller -----------------------------------------------
    poll_task = asyncio.create_task(_poll_loop(app))
    logger.info(
        "Bridge running – polling every %.1fs", settings.POLL_INTERVAL_SECONDS
    )

    yield

    # ---- Shutdown --------------------------------------------------------
    logger.info("Shutting down …")
    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass

    await modbus.disconnect()
    await db_pool.close()
    logger.info("Shutdown complete")


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Mine Modbus Bridge",
    description="REST API bridge for Modbus TCP pump telemetry",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(router)
