"""xinfluencer CLI entry point.

Design: this is a Claude-Code-style wrapper. Run `xinfluencer` (no args) and
you get the splash + an interactive session with Vex. Everything the agent
can do — login, set interests, kick off autonomous mode, check status — is a
slash command inside the session, not a subcommand of the shell.

We keep a single `--duration` / `--dry-run` / `--headless` set of flags on
the entrypoint as conveniences for power users who want to bypass the chat
boot and jump straight into autonomous mode.
"""
from __future__ import annotations

import asyncio
from typing import Optional

import typer
from rich.console import Console

from xinfluencer import __version__
from xinfluencer.config import load_config
from xinfluencer.interests import load_interests
from xinfluencer.splash import print_splash

app = typer.Typer(
    name="xinfluencer",
    help="An AI agent that re-trains your X/Twitter For-You feed. Run it with no args to start.",
    add_completion=False,
    no_args_is_help=False,
    rich_markup_mode="rich",
)
console = Console()


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"xinfluencer v{__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Optional[bool] = typer.Option(
        None, "--version", "-V", callback=_version_callback, is_eager=True, help="Show version and exit."
    ),
    autorun: Optional[str] = typer.Option(
        None,
        "--autorun",
        "-a",
        help="Skip the chat and jump straight into autonomous mode for this duration (e.g. 30m, 4h, infinite).",
    ),
    headless: bool = typer.Option(
        False, "--headless", help="Run the browser in the background (not recommended)."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Log decisions without clicking anything."),
) -> None:
    """Drop into an interactive session with Vex."""
    if ctx.invoked_subcommand is not None:
        return  # user explicitly invoked a subcommand below

    print_splash(console)

    # ── power-user shortcut: --autorun jumps to autonomous mode ──
    if autorun:
        cfg = load_config()
        ints = load_interests()
        if not cfg or not cfg.anthropic_api_key:
            console.print("[red]no API key configured.[/] start [bold]xinfluencer[/] and use [bold]/init[/].")
            raise typer.Exit(1)
        if not ints or (not ints.likes and not ints.dislikes):
            console.print("[red]no interests configured.[/] start [bold]xinfluencer[/] and use [bold]/interests[/].")
            raise typer.Exit(1)
        from xinfluencer.interactive import run_session as run_autonomous
        asyncio.run(
            run_autonomous(
                console=console,
                config=cfg,
                interests=ints,
                duration=autorun,
                headless=headless,
                dry_run=dry_run,
            )
        )
        return

    # ── normal path: unified Vex session ──
    # /start is now handled in-session as a background task that shares the
    # same browser, so we just enter the chat loop once.
    cfg = load_config()
    ints = load_interests()
    from xinfluencer.chat import run_session as run_chat_session

    asyncio.run(
        run_chat_session(console=console, config=cfg, interests=ints, headless=headless)
    )


# ───────────────────────────── hidden power-user subcommands ─────────────────────────────
# These exist so power users / CI / scripts can call specific actions directly.
# The primary UX is the unified session above — see the README. They're
# intentionally undocumented in --help output by setting hidden=True.


@app.command(hidden=True)
def autonomous(
    duration: str = typer.Option(..., "--duration", "-d"),
    headless: bool = typer.Option(False, "--headless"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Hidden: launch autonomous mode directly."""
    cfg = load_config()
    ints = load_interests()
    if not cfg or not cfg.anthropic_api_key or not ints:
        console.print("[red]missing config — run `xinfluencer` and use /init and /interests first.[/]")
        raise typer.Exit(1)
    from xinfluencer.interactive import run_session as run_autonomous_session
    asyncio.run(
        run_autonomous_session(
            console=console,
            config=cfg,
            interests=ints,
            duration=duration,
            headless=headless,
            dry_run=dry_run,
        )
    )


if __name__ == "__main__":
    app()
