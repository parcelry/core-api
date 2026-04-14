from functools import lru_cache
from urllib.parse import quote

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAME = "core-api"
JWT_ISSUER = "parcelry-core"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str | None = None
    # Pre-DATABASE_URL deployments configure the connection piecewise.
    db_host: str | None = None
    db_port: int = 5432
    db_name: str = "orderhub"
    db_user: str = "orderhub"
    db_password: str = ""
    db_pool_size: int = 5

    amqp_url: str = "amqp://guest:guest@localhost:5672/%2F"

    jwt_secret: str
    jwt_ttl_seconds: int = 8 * 3600
    service_auth_secret: str
    internal_api_token: str = ""

    inventory_url: str = "http://inventory:8080"
    shipping_url: str = "http://shipping-api:3000"
    http_timeout_seconds: float = 5.0

    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    log_level: str = "INFO"

    default_currency: str = "EUR"
    idempotency_key_ttl_hours: int = 24
    on_hold_max_hours: int = 72

    outbox_poll_seconds: float = 1.0
    outbox_batch_size: int = 100
    outbox_retention_days: int = 7
    reservation_retry_seconds: int = 30
    reservation_retry_min_age_seconds: int = 15
    cleanup_interval_seconds: int = 3600
    consumer_max_deliveries: int = 5
    worker_heartbeat_file: str = "/tmp/orderhub-worker.heartbeat"

    enable_split_shipments: bool = False

    @model_validator(mode="after")
    def _resolve_database_url(self) -> "Settings":
        if not self.database_url:
            if not self.db_host:
                raise ValueError("DATABASE_URL (or DB_HOST/DB_USER/...) must be set")
            self.database_url = (
                f"postgresql://{quote(self.db_user)}:{quote(self.db_password)}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        return self

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url or ""
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
