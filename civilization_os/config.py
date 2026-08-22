"""Central configuration for Civilization OS, loaded from environment variables.

Nothing in this module talks to Devin directly -- it just defines the knobs
that core/devin_client.py and brains/devin_brain.py read so the whole system
can be tuned (or run fully offline in mock mode) without touching code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # pragma: no cover - dotenv is a declared dependency
    pass


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    val = os.getenv(name)
    try:
        return int(val) if val else default
    except ValueError:
        return default


def _csv(name: str, default: str) -> set:
    val = os.getenv(name, default)
    return {x.strip().lower() for x in val.split(",") if x.strip()}


@dataclass(frozen=True)
class Settings:
    devin_api_key: str = field(default_factory=lambda: os.getenv("DEVIN_API_KEY", "").strip())
    devin_base_url: str = field(default_factory=lambda: os.getenv("DEVIN_BASE_URL", "https://api.devin.ai/v1"))
    devin_target_repo: Optional[str] = field(default_factory=lambda: os.getenv("DEVIN_TARGET_REPO", "").strip() or None)
    devin_backed_levels: frozenset = field(
        default_factory=lambda: frozenset(_csv("DEVIN_BACKED_LEVELS", "global,institution"))
    )
    devin_max_acu_limit: int = field(default_factory=lambda: _int("DEVIN_MAX_ACU_LIMIT", 2))
    devin_max_concurrent_sessions: int = field(
        default_factory=lambda: _int("DEVIN_MAX_CONCURRENT_SESSIONS", 4)
    )
    devin_poll_interval: float = field(default_factory=lambda: float(_int("DEVIN_POLL_INTERVAL", 3)))
    devin_timeout_seconds: float = field(
        default_factory=lambda: float(_int("DEVIN_TIMEOUT_SECONDS", 180))
    )
    host: str = field(default_factory=lambda: os.getenv("HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: _int("PORT", 8000))
    simulation_tick_interval: float = field(
        default_factory=lambda: float(_int("SIMULATION_TICK_INTERVAL", 5))
    )

    @property
    def devin_live(self) -> bool:
        """True when a real Devin API key is configured."""
        return bool(self.devin_api_key)

    def is_level_devin_backed(self, level: str) -> bool:
        levels = self.devin_backed_levels
        if not self.devin_live:
            return False
        if "none" in levels:
            return False
        if "all" in levels:
            return True
        return level.lower() in levels


settings = Settings()
