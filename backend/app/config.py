"""Runtime settings, read from environment variables prefixed ``TACTOVYN_``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TACTOVYN_", env_file=".env", extra="ignore")

    market_data_dir: Path = _REPO_ROOT / "data" / "market"
    # Directory of the built SPA; served by the API when it exists (single-origin deploy).
    frontend_dist_dir: Path = _REPO_ROOT / "frontend" / "dist"
    # M0 prototype only: unauthenticated read-only bar endpoint for the chart POC.
    # Removed once session-scoped, cursor-limited bar access lands (M1/M2).
    enable_poc_api: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
