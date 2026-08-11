from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from opm.paths import RESOURCE_NAMES, AppPaths

PROFILE_FORMAT = 1
_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class OpmError(RuntimeError):
    """An expected, user-facing OPM failure."""


@dataclass(frozen=True, slots=True)
class Profile:
    name: str
    created_at: str
    last_synced_at: str | None
    source: str


@dataclass(frozen=True, slots=True)
class CreateResult:
    profile: Profile
    adopted: bool
    activated: bool


@dataclass(frozen=True, slots=True)
class Check:
    level: str
    label: str
    detail: str


class ProfileManager:
    """Manage real OpenCode directories and synchronized profile snapshots."""

    def __init__(self, paths: AppPaths | None = None) -> None:
        self.paths = paths or AppPaths.from_environment()

    def create(
        self,
        name: str,
        *,
        from_profile: str | None = None,
        empty: bool = False,
        activate: bool = False,
    ) -> CreateResult:
        name = validate_name(name)
        if from_profile is not None:
            from_profile = validate_name(from_profile)
        if empty and from_profile:
            raise OpmError("--empty and --from cannot be used together")

        with self._lock():
            destination = self.paths.profile(name)
            if destination.exists():
                raise OpmError(f"Profile '{name}' already exists")
            if from_profile and not self._profile_exists(from_profile):
                raise OpmError(f"Profile '{from_profile}' does not exist")
            active = self._active_name()
            if activate and active is None and (empty or from_profile) and self._has_live_files():
                raise OpmError(
                    "Current files are not tracked by a profile. Create one from the current "
                    "files before activating a different profile"
                )

            self.paths.profiles_root.mkdir(parents=True, exist_ok=True)
            stage = self.paths.profiles_root / f".opm-stage-{uuid.uuid4().hex}"
            stage.mkdir()
            now = _now()
            try:
                for resource in RESOURCE_NAMES:
                    target = stage / resource
                    if empty:
                        target.mkdir()
                    else:
                        source = (
                            self.paths.profile(from_profile) / resource
                            if from_profile
                            else self.paths.sources()[resource]
                        )
                        _copy_tree(source, target)
                source_label = from_profile or ("empty" if empty else "current")
                _write_json(
                    stage / "profile.json",
                    {
                        "format": PROFILE_FORMAT,
                        "name": name,
                        "created_at": now,
                        "last_synced_at": None,
                        "source": source_label,
                    },
                )
                os.replace(stage, destination)
            except Exception:
                _remove_path(stage)
                raise

            adopted = active is None and not empty and from_profile is None
            if adopted:
                self._write_state(name)
            if activate and not adopted:
                self._use(name, discard_current=False)

            return CreateResult(
                profile=self._load_profile(name),
                adopted=adopted,
                activated=activate or adopted,
            )

    def profiles(self) -> list[Profile]:
        if not self.paths.profiles_root.exists():
            return []
        profiles = []
        for child in sorted(self.paths.profiles_root.iterdir(), key=lambda path: path.name.lower()):
            if child.is_dir() and not child.name.startswith(".opm-"):
                try:
                    profiles.append(self._load_profile(child.name))
                except OpmError:
                    continue
        return profiles

    def current(self) -> str | None:
        return self._active_name()

    def sync(self) -> str:
        with self._lock():
            active = self._active_name()
            if active is None:
                raise OpmError("No active profile. Create one from the current files first")
            if not self._profile_exists(active):
                raise OpmError(f"Active profile '{active}' is missing")
            self._sync(active)
            return active

    def use(self, name: str, *, discard_current: bool = False) -> tuple[str | None, str]:
        name = validate_name(name)
        with self._lock():
            previous = self._active_name()
            self._use(name, discard_current=discard_current)
            return previous, name

    def delete(self, name: str) -> None:
        name = validate_name(name)
        with self._lock():
            if not self._profile_exists(name):
                raise OpmError(f"Profile '{name}' does not exist")
            if self._active_name() == name:
                raise OpmError("Cannot delete the active profile. Switch to another profile first")
            shutil.rmtree(self.paths.profile(name))

    def rename(self, old: str, new: str) -> None:
        old = validate_name(old)
        new = validate_name(new)
        with self._lock():
            if not self._profile_exists(old):
                raise OpmError(f"Profile '{old}' does not exist")
            if self.paths.profile(new).exists():
                raise OpmError(f"Profile '{new}' already exists")

            os.replace(self.paths.profile(old), self.paths.profile(new))
            profile = self._read_manifest(new)
            profile["name"] = new
            _write_json(self.paths.profile(new) / "profile.json", profile)
            if self._active_name() == old:
                self._write_state(new)

    def profile_path(self, name: str) -> Path:
        name = validate_name(name)
        if not self._profile_exists(name):
            raise OpmError(f"Profile '{name}' does not exist")
        return self.paths.profile(name)

    def checks(self) -> list[Check]:
        checks: list[Check] = []
        active: str | None = None
        try:
            active = self._active_name()
            checks.append(Check("ok", "State", f"active profile: {active or 'none'}"))
        except OpmError as error:
            checks.append(Check("error", "State", str(error)))

        profiles = self.profiles()
        checks.append(Check("ok", "Profiles", f"{len(profiles)} profile(s) found"))
        if active and not self._profile_exists(active):
            checks.append(Check("error", "Active profile", f"'{active}' is missing"))

        for resource, source in self.paths.sources().items():
            if source.is_symlink():
                checks.append(
                    Check(
                        "warning", resource, f"{source} is a symlink; OPM expects a real directory"
                    )
                )
            elif source.exists() and not source.is_dir():
                checks.append(Check("error", resource, f"{source} is not a directory"))
            elif source.is_dir():
                checks.append(Check("ok", resource, str(source)))
            else:
                checks.append(Check("warning", resource, f"{source} does not exist yet"))

        leftovers = list(
            self.paths.profiles_root.glob(".opm-*") if self.paths.profiles_root.exists() else []
        )
        if leftovers:
            checks.append(
                Check("warning", "Interrupted operation", f"{len(leftovers)} staging path(s) found")
            )
        return checks

    def _use(self, name: str, *, discard_current: bool) -> None:
        if not self._profile_exists(name):
            raise OpmError(f"Profile '{name}' does not exist")

        active = self._active_name()
        if active and not self._profile_exists(active):
            if not discard_current:
                raise OpmError(
                    f"Active profile '{active}' is missing; use --discard-changes to recover"
                )
            active = None

        if active == name and not discard_current:
            self._sync(name)
            return

        if active and not discard_current:
            self._sync(active)
        elif active is None and not discard_current and self._has_live_files():
            raise OpmError(
                "Current files are not tracked by a profile. Run 'opm create <name>' first, "
                "or pass --discard-changes"
            )

        sources = {resource: self.paths.profile(name) / resource for resource in RESOURCE_NAMES}
        _replace_trees(sources, self.paths.sources())
        self._write_state(name)

    def _sync(self, name: str) -> None:
        destinations = {
            resource: self.paths.profile(name) / resource for resource in RESOURCE_NAMES
        }
        _replace_trees(self.paths.sources(), destinations)
        manifest = self._read_manifest(name)
        manifest["last_synced_at"] = _now()
        _write_json(self.paths.profile(name) / "profile.json", manifest)
        self._write_state(name)

    def _has_live_files(self) -> bool:
        return any(path.exists() or path.is_symlink() for path in self.paths.sources().values())

    def _active_name(self) -> str | None:
        if not self.paths.state_file.exists():
            return None
        try:
            state = json.loads(self.paths.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise OpmError(f"Cannot read state file: {error}") from error
        active = state.get("active_profile")
        if active is None:
            return None
        try:
            return validate_name(active)
        except OpmError as error:
            raise OpmError("State file contains an invalid active profile") from error

    def _write_state(self, active: str) -> None:
        _write_json(
            self.paths.state_file,
            {"format": PROFILE_FORMAT, "active_profile": active, "updated_at": _now()},
        )

    def _profile_exists(self, name: str) -> bool:
        path = self.paths.profile(name)
        return path.is_dir() and (path / "profile.json").is_file()

    def _read_manifest(self, name: str) -> dict[str, Any]:
        path = self.paths.profile(name) / "profile.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise OpmError(f"Profile '{name}' has an invalid manifest: {error}") from error
        if manifest.get("format") != PROFILE_FORMAT:
            raise OpmError(f"Profile '{name}' uses an unsupported format")
        return manifest

    def _load_profile(self, name: str) -> Profile:
        manifest = self._read_manifest(name)
        return Profile(
            name=name,
            created_at=str(manifest.get("created_at", "unknown")),
            last_synced_at=manifest.get("last_synced_at"),
            source=str(manifest.get("source", "unknown")),
        )

    @contextmanager
    def _lock(self) -> Iterator[None]:
        self.paths.manager_home.mkdir(parents=True, exist_ok=True)
        lock = FileLock(self.paths.lock_file, timeout=10)
        try:
            with lock:
                yield
        except Timeout as error:
            raise OpmError("Another OPM operation is still running") from error


def validate_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_PATTERN.fullmatch(name) or name in {".", ".."}:
        raise OpmError(
            "Profile names must be 1-64 characters using letters, numbers, '.', '_' or '-'"
        )
    return name


def _replace_trees(sources: dict[str, Path], destinations: dict[str, Path]) -> None:
    stages: dict[str, Path] = {}
    swapped: list[tuple[Path, Path | None]] = []
    operation_id = uuid.uuid4().hex
    try:
        for resource in RESOURCE_NAMES:
            destination = destinations[resource]
            destination.parent.mkdir(parents=True, exist_ok=True)
            stage = destination.parent / f".opm-stage-{operation_id}-{destination.name}"
            stages[resource] = stage
            _copy_tree(sources[resource], stage)

        for resource in RESOURCE_NAMES:
            destination = destinations[resource]
            stage = stages[resource]
            rollback: Path | None = None
            if destination.exists() or destination.is_symlink():
                rollback = destination.parent / f".opm-rollback-{operation_id}-{destination.name}"
                os.replace(destination, rollback)
            try:
                os.replace(stage, destination)
            except Exception:
                if rollback is not None:
                    os.replace(rollback, destination)
                raise
            swapped.append((destination, rollback))

    except Exception as error:
        for destination, rollback in reversed(swapped):
            _remove_path(destination)
            if rollback is not None and (rollback.exists() or rollback.is_symlink()):
                os.replace(rollback, destination)
        raise OpmError(f"Filesystem update failed and was rolled back: {error}") from error
    else:
        for _, rollback in swapped:
            if rollback is not None:
                # The new trees are already committed. Preserve an old tree rather
                # than turning a cleanup failure into destructive rollback.
                with suppress(OSError):
                    _remove_path(rollback)
    finally:
        for stage in stages.values():
            with suppress(OSError):
                _remove_path(stage)


def _copy_tree(source: Path, destination: Path) -> None:
    if source.is_symlink() and not source.exists():
        raise OpmError(f"Cannot copy broken symlink: {source}")
    if source.exists() and not source.is_dir():
        raise OpmError(f"Expected a directory: {source}")
    if source.exists():
        shutil.copytree(source, destination, symlinks=True)
    else:
        destination.mkdir(parents=True)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        _remove_path(temporary)


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
