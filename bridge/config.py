"""Bridge service configuration via environment variables."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    MODBUS_HOST: str = "plc-simulator"
    MODBUS_PORT: int = 5020
    POSTGRES_DSN: str = "postgresql://modbus:modbus@postgres:5432/modbus"
    POLL_INTERVAL_SECONDS: float = 2.0
    LOG_LEVEL: str = "INFO"

    model_config = {"env_prefix": ""}


settings = Settings()
