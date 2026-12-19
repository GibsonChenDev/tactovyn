"""Runtime settings, read from environment variables prefixed ``TACTOVYN_``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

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
    # Desktop: look for a newer release when the program starts. The address is GitHub's
    # "latest release" of the repository named in the build; update_url replaces it.
    update_check: bool = True
    update_url: str = ""
    # "desktop": backtests on this computer, no sign-in. "cloud": the report service, which
    # only stores and shows reports uploaded from desktop programs and requires sign-in.
    mode: Literal["desktop", "cloud"] = "desktop"
    # Cloud: the sign-in cookie is only sent over HTTPS. Turn off for local testing only.
    cookie_secure: bool = True
    # Cloud: created at start-up when no such account exists (hosts without a shell).
    admin_username: str = ""
    admin_password: str = ""
    # Refuse to start without database_url. Set where the local disk does not survive a
    # restart (the cloud image), so reports are never written to a throw-away SQLite file.
    require_database_url: bool = False

    @property
    def is_cloud(self) -> bool:
        return self.mode == "cloud"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            # Hosting providers hand out postgres:// or postgresql:// URLs.
            for prefix in ("postgres://", "postgresql://"):
                if self.database_url.startswith(prefix):
                    return "postgresql+psycopg://" + self.database_url[len(prefix) :]
            return self.database_url
        if self.require_database_url:
            raise RuntimeError(
                "TACTOVYN_DATABASE_URL is not set. The cloud service needs a PostgreSQL "
                "database (for example a free Neon project); see docs/DEPLOYMENT.md."
            )
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'tactovyn.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
