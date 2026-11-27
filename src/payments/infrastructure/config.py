from datetime import timedelta
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"
    ordering_key_pointer: str | None = Field(default=None, pattern=r"^/")
    database_url: str = "postgresql+asyncpg://payments:payments@localhost:55432/payments"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    api_key: SecretStr = SecretStr("dev-secret")
    outbox_poll_interval: float = Field(default=0.5, gt=0)
    outbox_batch_size: int = Field(default=100, ge=1)
    outbox_publish_timeout: float = Field(default=5.0, gt=0)
    outbox_retention: timedelta = Field(default=timedelta(days=7), gt=timedelta(0))
    max_attempts: int = Field(default=3, ge=1)
    retry_base_delay: float = 1.0
    consumer_prefetch: int = Field(default=10, ge=1)
    gateway_min_delay: float = 2.0
    gateway_max_delay: float = 5.0
    gateway_success_rate: float = Field(default=0.9, ge=0, le=1)
    webhook_timeout: float = 5.0
