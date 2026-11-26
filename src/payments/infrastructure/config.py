from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    rabbitmq_url: str
    api_key: SecretStr
    outbox_poll_interval: float = 0.5
    outbox_batch_size: int = 100
    max_attempts: int = Field(default=3, ge=1)
    retry_base_delay: float = 1.0
    gateway_min_delay: float = 2.0
    gateway_max_delay: float = 5.0
    gateway_success_rate: float = Field(default=0.9, ge=0, le=1)
    webhook_timeout: float = 5.0
