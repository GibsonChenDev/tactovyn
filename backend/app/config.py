"""Runtime settings, read from environment variables prefixed ``TACTOVYN_``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.paths import default_data_dir, default_frontend_dist


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TACTOVYN_", env_file=".env", extra="ignore")

    # Local application data: the SQLite database lives here on desktop installs.
    data_dir: Path = Field(default_factory=default_data_dir)
    market_data_dir: Path = Field(default_factory=lambda: default_data_dir() / "market")
    # Empty means SQLite at <data_dir>/tactovyn.db. Cloud deployments set a PostgreSQL URL.
    database_url: str = ""
    # Directory of the built SPA; served by the API when it exists (single-origin deploy).
    frontend_dist_dir: Path = Field(default_factory=default_frontend_dist)
    # Run queued automatic backtests inside this process. A deployment with a separate
    # worker process (`tactovyn worker`) turns this off for the API.
    auto_worker: bool = True
    # Let the user download Exness tick history from inside the application. The cloud
    # report service holds no market data and turns this off.
    data_download: bool = True

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'tactovyn.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
