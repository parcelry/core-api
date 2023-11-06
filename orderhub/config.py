import os


class Settings:
    db_host = os.environ.get("DB_HOST", "localhost")
    db_port = int(os.environ.get("DB_PORT", "5432"))
    db_name = os.environ.get("DB_NAME", "orderhub")
    db_user = os.environ.get("DB_USER", "orderhub")
    db_password = os.environ.get("DB_PASSWORD", "")
    jwt_secret = os.environ.get("JWT_SECRET", "")
    jwt_ttl_seconds = int(os.environ.get("JWT_TTL_SECONDS", str(8 * 3600)))
    log_level = os.environ.get("LOG_LEVEL", "INFO")

    @property
    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


settings = Settings()


def get_settings() -> Settings:
    return settings
