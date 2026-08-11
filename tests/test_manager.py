from __future__ import annotations

import os
from pathlib import Path

import pytest

import opm.manager as manager_module
from opm.manager import OpmError, ProfileManager
from opm.paths import RESOURCE_NAMES, AppPaths


def make_manager(tmp_path: Path) -> ProfileManager:
    paths = AppPaths(
        home=tmp_path,
        manager_home=tmp_path / ".config" / "opm",
        data=tmp_path / ".local" / "share" / "opencode",
        cache=tmp_path / ".cache" / "opencode",
        config=tmp_path / ".config" / "opencode",
        omo=tmp_path / ".omo",
    )
    return ProfileManager(paths)


def seed_live_files(manager: ProfileManager, suffix: str) -> None:
    for resource, directory in manager.paths.sources().items():
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "value.txt").write_text(f"{resource}-{suffix}", encoding="utf-8")


def test_create_sync_and_switch_keep_live_paths_as_directories(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    seed_live_files(manager, "personal")

    result = manager.create("personal")

    assert result.adopted
    assert manager.current() == "personal"
    assert manager.create("work", empty=True).profile.name == "work"

    (manager.paths.config / "value.txt").write_text("config-personal-edited", encoding="utf-8")
    manager.use("work")

    saved = manager.paths.profile("personal") / "config" / "value.txt"
    assert saved.read_text(encoding="utf-8") == "config-personal-edited"
    for live_path in manager.paths.sources().values():
        assert live_path.is_dir()
        assert not live_path.is_symlink()
        assert list(live_path.iterdir()) == []

    (manager.paths.config / "value.txt").write_text("config-work", encoding="utf-8")
    manager.sync()
    manager.use("personal")
    assert (manager.paths.config / "value.txt").read_text() == "config-personal-edited"

    manager.use("work")
    assert (manager.paths.config / "value.txt").read_text() == "config-work"


def test_use_refuses_to_overwrite_untracked_live_files(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    seed_live_files(manager, "untracked")
    manager.create("empty", empty=True)

    with pytest.raises(OpmError, match="not tracked"):
        manager.use("empty")

    manager.use("empty", discard_current=True)
    assert manager.current() == "empty"
    assert all(path.is_dir() and not path.is_symlink() for path in manager.paths.sources().values())


def test_create_does_not_discard_untracked_files_during_activation(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    seed_live_files(manager, "untracked")

    with pytest.raises(OpmError, match="not tracked"):
        manager.create("empty", empty=True, activate=True)

    assert not manager.paths.profile("empty").exists()
    for resource, live_path in manager.paths.sources().items():
        assert (live_path / "value.txt").read_text() == f"{resource}-untracked"


def test_rename_updates_active_state_and_active_delete_is_blocked(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    seed_live_files(manager, "original")
    manager.create("before")

    manager.rename("before", "after")

    assert manager.current() == "after"
    assert manager.profile_path("after").is_dir()
    with pytest.raises(OpmError, match="active profile"):
        manager.delete("after")


def test_failed_multi_directory_sync_rolls_profile_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = make_manager(tmp_path)
    seed_live_files(manager, "original")
    manager.create("personal")
    manager.create("work", empty=True)
    seed_live_files(manager, "edited")

    real_replace = os.replace
    failed = False
    profile_cache = manager.paths.profile("personal") / "cache"

    def fail_during_cache_swap(source: str | Path, destination: str | Path) -> None:
        nonlocal failed
        source_path = Path(source)
        destination_path = Path(destination)
        if (
            not failed
            and source_path.name.startswith(".opm-stage-")
            and destination_path == profile_cache
        ):
            failed = True
            raise OSError("simulated swap failure")
        real_replace(source, destination)

    monkeypatch.setattr(manager_module.os, "replace", fail_during_cache_swap)

    with pytest.raises(OpmError, match="rolled back"):
        manager.use("work")

    assert failed
    assert manager.current() == "personal"
    for resource in RESOURCE_NAMES:
        live_value = manager.paths.sources()[resource] / "value.txt"
        profile_value = manager.paths.profile("personal") / resource / "value.txt"
        assert live_value.read_text() == f"{resource}-edited"
        assert profile_value.read_text() == f"{resource}-original"
