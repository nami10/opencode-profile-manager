from __future__ import annotations

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from opm import __version__
from opm.manager import OpmError, ProfileManager

app = typer.Typer(
    name="opm",
    help="Manage isolated OpenCode and Oh My OpenAgent profiles.",
    no_args_is_help=True,
    rich_markup_mode="rich",
    add_completion=True,
)
console = Console()
error_console = Console(stderr=True)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"opm {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = None,
) -> None:
    """Manage isolated OpenCode and Oh My OpenAgent profiles."""


@app.command()
def create(
    name: Annotated[str, typer.Argument(help="Name of the new profile.")],
    from_profile: Annotated[
        str | None,
        typer.Option("--from", help="Copy an existing profile instead of current files."),
    ] = None,
    empty: Annotated[
        bool,
        typer.Option("--empty", help="Create empty data, cache, config and OMO directories."),
    ] = False,
    activate: Annotated[
        bool,
        typer.Option("--activate", "-a", help="Activate the profile immediately."),
    ] = False,
) -> None:
    """Create a profile from the current OpenCode files."""
    try:
        result = ProfileManager().create(
            name,
            from_profile=from_profile,
            empty=empty,
            activate=activate,
        )
    except OpmError as error:
        _fail(error)

    console.print(f"[bold green]Created[/] profile [bold]{result.profile.name}[/]")
    if result.adopted:
        console.print("Current directories are now tracked by this profile; no files were moved.")
    elif result.activated:
        console.print(f"[green]Active profile:[/] {result.profile.name}")


@app.command("use")
def use_profile(
    name: Annotated[str, typer.Argument(help="Profile to activate.")],
    discard_changes: Annotated[
        bool,
        typer.Option(
            "--discard-changes",
            help="Do not sync current files before switching (destructive).",
        ),
    ] = False,
) -> None:
    """Sync the current profile, then activate another profile."""
    try:
        previous, active = ProfileManager().use(name, discard_current=discard_changes)
    except OpmError as error:
        _fail(error)

    if previous == active and not discard_changes:
        console.print(f"[green]Synced[/] active profile [bold]{active}[/]")
    else:
        console.print(f"[bold green]Active profile:[/] {active}")
        if previous and not discard_changes:
            console.print(f"Saved current files to profile {previous} before switching.")


@app.command()
def sync() -> None:
    """Save current OpenCode files to the active profile."""
    try:
        active = ProfileManager().sync()
    except OpmError as error:
        _fail(error)
    console.print(f"[bold green]Synced[/] current files to profile [bold]{active}[/]")


@app.command("list")
def list_profiles() -> None:
    """List all profiles and show which one is active."""
    manager = ProfileManager()
    try:
        profiles = manager.profiles()
        active = manager.current()
    except OpmError as error:
        _fail(error)

    if not profiles:
        console.print("No profiles yet. Create one with [bold]opm create <name>[/].")
        return

    table = Table(title="OpenCode profiles", header_style="bold cyan", box=None)
    table.add_column("Profile", style="bold")
    table.add_column("Status")
    table.add_column("Created")
    table.add_column("Last synced")
    table.add_column("Source")
    for profile in profiles:
        table.add_row(
            profile.name,
            "[green]active[/]" if profile.name == active else "",
            _display_time(profile.created_at),
            _display_time(profile.last_synced_at),
            profile.source,
        )
    console.print(table)


@app.command()
def current() -> None:
    """Print the active profile name."""
    try:
        active = ProfileManager().current()
    except OpmError as error:
        _fail(error)
    if active is None:
        _fail(OpmError("No active profile"))
    console.print(active, markup=False)


@app.command()
def rename(
    old: Annotated[str, typer.Argument(help="Existing profile name.")],
    new: Annotated[str, typer.Argument(help="New profile name.")],
) -> None:
    """Rename a profile."""
    try:
        ProfileManager().rename(old, new)
    except OpmError as error:
        _fail(error)
    console.print(f"[bold green]Renamed[/] profile [bold]{old}[/] to [bold]{new}[/]")


@app.command()
def delete(
    name: Annotated[str, typer.Argument(help="Profile to delete.")],
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Delete without prompting."),
    ] = False,
) -> None:
    """Delete an inactive profile."""
    if not force and not typer.confirm(f"Delete profile '{name}' permanently?"):
        raise typer.Abort()
    try:
        ProfileManager().delete(name)
    except OpmError as error:
        _fail(error)
    console.print(f"[bold green]Deleted[/] profile [bold]{name}[/]")


@app.command()
def path(
    name: Annotated[str, typer.Argument(help="Profile whose path to print.")],
) -> None:
    """Print a profile's storage path."""
    try:
        profile_path = ProfileManager().profile_path(name)
    except OpmError as error:
        _fail(error)
    console.print(str(profile_path), markup=False)


@app.command()
def doctor() -> None:
    """Check profile state and managed filesystem paths."""
    checks = ProfileManager().checks()
    table = Table(title="OPM health", header_style="bold cyan", box=None)
    table.add_column("Status")
    table.add_column("Check", style="bold")
    table.add_column("Detail")
    styles = {"ok": "green", "warning": "yellow", "error": "red"}
    for check in checks:
        style = styles[check.level]
        table.add_row(f"[{style}]{check.level}[/]", check.label, check.detail)
    console.print(table)
    if any(check.level == "error" for check in checks):
        raise typer.Exit(1)


def _display_time(value: str | None) -> str:
    if not value:
        return "never"
    return value.replace("T", " ").removesuffix("+00:00")


def _fail(error: OpmError) -> None:
    error_console.print(f"[bold red]Error:[/] {error}")
    raise typer.Exit(1)
