"""Trade-manager configuration.

R per account is read from the R-CONFIG table in PREFERENCES.md, the single source of truth
("Do NOT hard-code R values anywhere else"). Everything else lives in ~/.tm/config.toml with
safe defaults. live_enabled defaults to false and the constitution forbids LIVE scripting;
turning it on is an operator act, never a default.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PREFERENCES = Path.home() / ".claude/LifeOS/USER/SKILLCUSTOMIZATIONS/Trading/PREFERENCES.md"
HOME = Path.home() / ".tm"


class ConfigError(RuntimeError):
    pass


def r_from_preferences(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for acct in ("LIVE", "SIM"):
        m = re.search(r"^\|\s*\*\*" + acct + r"\b[^|]*\|\s*\*\*\$(\d+(?:\.\d+)?)\*\*", text, re.M)
        if m:
            out[acct] = float(m[1])
    if set(out) != {"LIVE", "SIM"}:
        raise ConfigError("R-CONFIG table not found in PREFERENCES.md (need LIVE and SIM rows)")
    return out


@dataclass(frozen=True)
class Config:
    r: dict
    min_shares: int = 3
    daily_max_r: float = 3.0
    max_round_trips: int = 10
    live_enabled: bool = False
    poll_s: float = 2.0
    bar_poll_s: float = 15.0


def load() -> Config:
    if not PREFERENCES.exists():
        raise ConfigError(f"{PREFERENCES} missing: R cannot be read")
    r = r_from_preferences(PREFERENCES.read_text())
    extra = {}
    f = HOME / "config.toml"
    if f.exists():
        extra = tomllib.loads(f.read_text())
    allowed = {"min_shares", "daily_max_r", "max_round_trips", "live_enabled", "poll_s", "bar_poll_s"}
    bad = set(extra) - allowed
    if bad:
        raise ConfigError(f"unknown keys in {f}: {sorted(bad)} (R is never set here)")
    return Config(r=r, **extra)
