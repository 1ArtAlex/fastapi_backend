from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "approval-service"
    environment: str = "local"
    database_url: str = "sqlite:///./approval.db"
    sql_echo: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="APPROVAL_",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
