from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

RESOURCE_NAMES = ("data", "cache", "config", "omo")


@dataclass(frozen=True, slots=True)
class AppPaths:
    """All filesystem locations used by OPM."""

    home: Path
    manager_home: Path
    data: Path
    cache: Path
    config: Path
    omo: Path

    @classmethod
    def from_environment(cls) -> AppPaths:
        home = Path(os.environ.get("HOME", Path.home())).expanduser().resolve()
        data_home = _environment_path("XDG_DATA_HOME", home / ".local" / "share")
        cache_home = _environment_path("XDG_CACHE_HOME", home / ".cache")
        config_home = _environment_path("XDG_CONFIG_HOME", home / ".config")
        manager_home = _environment_path("OPM_HOME", config_home / "opm")
        return cls(
            home=home,
            manager_home=manager_home,
            data=data_home / "opencode",
            cache=cache_home / "opencode",
            config=config_home / "opencode",
            omo=home / ".omo",
        )

    @property
    def profiles_root(self) -> Path:
        return self.manager_home / "profiles"

    @property
    def state_file(self) -> Path:
        return self.manager_home / "state.json"

    @property
    def lock_file(self) -> Path:
        return self.manager_home / ".lock"

    def sources(self) -> dict[str, Path]:
        return {
            "data": self.data,
            "cache": self.cache,
            "config": self.config,
            "omo": self.omo,
        }

    def profile(self, name: str) -> Path:
        return self.profiles_root / name


def _environment_path(variable: str, default: Path) -> Path:
    value = os.environ.get(variable)
    path = Path(value).expanduser() if value else default
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()
