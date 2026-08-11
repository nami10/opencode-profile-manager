# OPM — OpenCode Profiles Manager

`opm` keeps separate OpenCode environments for work, personal projects, experiments, or clients. A profile contains OpenCode's data, cache, configuration, and Oh My OpenAgent (OMO) configuration.

The live OpenCode paths always remain normal directories. You can edit `~/.config/opencode` or `~/.omo` normally; `opm sync` copies those changes into the active profile, and `opm use` syncs automatically before switching.

## Managed paths

| Resource | Live path | Profile path |
| --- | --- | --- |
| OpenCode data | `~/.local/share/opencode` | `~/.config/opm/profiles/<name>/data` |
| OpenCode cache | `~/.cache/opencode` | `~/.config/opm/profiles/<name>/cache` |
| OpenCode config | `~/.config/opencode` | `~/.config/opm/profiles/<name>/config` |
| Oh My OpenAgent config | `~/.omo` | `~/.config/opm/profiles/<name>/omo` |

XDG environment variables are respected. Set `OPM_HOME` to override OPM's own storage directory.

## Install

### uv

```console
uv tool install git+https://github.com/nami10/opencode-profile-manager.git
```

Upgrade later with:

```console
uv tool upgrade opencode-profile-manager
```

### pipx

```console
pipx install git+https://github.com/YOUR_GITHUB_USERNAME/opencode-profile-manager.git
```

The package installs the `opm` executable. No repository checkout is required.

## Quick start

Stop OpenCode before switching or synchronizing profiles so it cannot write while files are being copied.

```console
# Capture the current OpenCode setup. The first profile becomes active.
opm create personal

# Create another profile from the current files.
opm create work

# Save personal, then replace the live directories with work's files.
opm use work

# Edit ~/.config/opencode or ~/.omo normally, then save those changes.
opm sync

opm list
opm current
```

`opm create` never converts live paths to symlinks. The first profile created from current files adopts those files as its active state without moving them.

## Commands

| Command | Purpose |
| --- | --- |
| `opm create NAME` | Copy the current live directories into a new profile |
| `opm create NAME --from OTHER` | Clone an existing profile |
| `opm create NAME --empty` | Create a profile with four empty directories |
| `opm create NAME --activate` | Create and immediately activate the profile |
| `opm use NAME` | Sync the active profile, then switch |
| `opm use NAME --discard-changes` | Switch without saving current live files |
| `opm sync` | Copy live files into the active profile |
| `opm list` | List profiles and synchronization times |
| `opm current` | Print only the active profile name |
| `opm rename OLD NEW` | Rename a profile |
| `opm delete NAME` | Delete an inactive profile |
| `opm path NAME` | Print a profile's storage path |
| `opm doctor` | Check state, paths, and interrupted operations |

Run `opm COMMAND --help` for all options.

## Switching and data safety

A normal switch performs these operations under an inter-process lock:

1. Copy all four live directories to temporary directories.
2. Atomically replace each active profile directory with its new copy.
3. Copy the selected profile to temporary directories beside the live paths.
4. Replace the live directories, rolling back already-swapped paths if an operation fails.
5. Update OPM's state file atomically.

Nested symlinks are preserved, but the four managed live roots remain real directories. Missing live directories are treated as empty directories.

If profiles exist but no profile tracks the current live files, OPM refuses to overwrite them. Capture them first with `opm create NAME`. Use `--discard-changes` only when losing the current live state is intentional.

The cache directory can be large. Because switching uses safe staged copies, enough free disk space is required for a temporary second copy of each managed directory.

## Development

```console
uv sync
uv run opm --help
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Build installable artifacts with:

```console
uv build
```

## License

MIT
