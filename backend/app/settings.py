from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PRESALES_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://presales:presales@localhost:5432/presales"
    # Turn off only for plain-HTTP development on localhost.
    cookie_secure: bool = True
    session_hours: int = 12


@lru_cache
def get_settings() -> Settings:
    return Settings()
