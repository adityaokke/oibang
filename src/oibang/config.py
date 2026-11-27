"""Loads and validates `config.toml`."""

from __future__ import annotations

import os
import sys
import tomllib
from datetime import time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BrainConfig(_Section):
    auth: Literal["subscription", "api_key"] = "subscription"
    model: str = "claude-haiku-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    max_turns: int = Field(8, ge=1, le=50)
    session_max_turns: int = Field(30, ge=1)
    persona_file: str = "prompts/persona.md"


class RemindersConfig(_Section):
    default_lead_minutes: int = Field(10, ge=0)
    snooze_minutes: int = Field(10, ge=1)
    missed_grace_hours: float = Field(12, ge=0)


class NotifyConfig(_Section):
    sound: bool = True
    volume: float = Field(0.8, ge=0, le=1)
    quiet_hours_start: time | None = time(22, 0)
    quiet_hours_end: time | None = time(7, 0)

    @field_validator("quiet_hours_start", "quiet_hours_end", mode="before")
    @classmethod
    def _parse_time(cls, v):
        if v in ("", None):
            return None
        if isinstance(v, str):
            return time.fromisoformat(v)
        return v


class AppConfig(_Section):
    timezone: str = "Asia/Jakarta"
    data_dir: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    brain: BrainConfig = BrainConfig()
    reminders: RemindersConfig = RemindersConfig()
    notify: NotifyConfig = NotifyConfig()

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, v: str) -> str:
        ZoneInfo(v)  # raises if unknown
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def data_path(self) -> Path:
        if self.data_dir:
            p = Path(os.path.expandvars(self.data_dir)).expanduser()
        elif sys.platform == "win32":
            p = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Oibang"
        elif sys.platform == "darwin":
            p = Path.home() / "Library" / "Application Support" / "Oibang"
        else:
            p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "oibang"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data_path / "oibang.db"

    def resolve(self, relative: str) -> Path:
        """Resolve a path from the config relative to the project folder."""
        p = Path(relative).expanduser()
        return p if p.is_absolute() else PROJECT_ROOT / p


def config_path() -> Path:
    env = os.environ.get("OIBANG_CONFIG")
    return Path(env) if env else PROJECT_ROOT / "config.toml"


def load_config(path: Path | None = None) -> AppConfig:
    path = path or config_path()
    if not path.exists():
        return AppConfig()
    # utf-8-sig: Notepad / PowerShell may save the file with a BOM, which tomllib rejects.
    return AppConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8-sig")))
