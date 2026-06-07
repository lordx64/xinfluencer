from __future__ import annotations

import asyncio
import sys
from typing import Optional

import typer
from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.table import Table

from xinfluencer import __version__
from xinfluencer.config import (
    DEFAULT_MODEL,
    Config,
    config_path,
    load_config,
    save_config,
)
from xinfluencer.interests import Interests, load_interests, save_interests
from xinfluencer.splash import print_mini_banner, print_splash

app = typer.Typer(
    name="xinfluencer",
    help="AI agent that re-trains your X/Twitter For-You algorithm.",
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
def _root(
    ctx: typer.Context,
    version: Optional[bool] = typer.Option(
        None, "--version", "-V", callback=_version_callback, is_eager=True, help="Show version and exit."
    ),
) -> None:
    """xinfluencer — your For-You feed, retrained."""
    if ctx.invoked_subcommand is None:
        # No subcommand → drop into the interactive menu
        print_splash(console)
        _interactive_menu()


# ───────────────────────────── init ─────────────────────────────


@app.command()
def init() -> None:
    """Configure your Claude API key and model preference."""
    print_splash(console)
    print_mini_banner(console, "first-time setup")

    cfg = load_config() or Config(anthropic_api_key="", model=DEFAULT_MODEL)
    existing = cfg.anthropic_api_key
    if existing:
        masked = existing[:7] + "…" + existing[-4:]
        console.print(f"[dim]A key is already configured: {masked}[/]")
        if not Confirm.ask("Replace it?", default=False):
            console.print("[green]Keeping existing key.[/]")
        else:
            existing = ""

    if not existing:
        key = Prompt.ask(
            "Paste your [bold cyan]ANTHROPIC_API_KEY[/]",
            password=True,
        ).strip()
        if not key.startswith("sk-ant-"):
            console.print("[yellow]warning:[/] that doesn't look like an Anthropic key — saving anyway.")
        cfg.anthropic_api_key = key

    model = Prompt.ask(
        "Model to use",
        default=cfg.model or DEFAULT_MODEL,
    ).strip()
    cfg.model = model

    save_config(cfg)
    console.print(f"\n[green]✓[/] Saved to [dim]{config_path()}[/]")
    console.print("\nNext: [bold cyan]xinfluencer login[/] to connect your X account.")


# ───────────────────────────── login ─────────────────────────────


@app.command()
def login() -> None:
    """Open a Chromium window so you can log into X. The session is saved locally."""
    from xinfluencer.auth import run_login_flow

    print_splash(console)
    print_mini_banner(console, "x / twitter login")
    console.print(
        "We will open a Chromium window. Log into your X account, then come back here.\n"
        "[dim]Your password is never read or stored by xinfluencer — only the resulting session cookie, which lives in ~/.xinfluencer/browser_data/.[/]\n"
    )
    if not Confirm.ask("Open the browser now?", default=True):
        raise typer.Exit(0)

    asyncio.run(run_login_flow(console))


@app.command()
def logout() -> None:
    """Delete the saved X browser session."""
    from xinfluencer.browser import wipe_browser_state

    if Confirm.ask("[red]Wipe the saved X session?[/]", default=False):
        wipe_browser_state()
        console.print("[green]✓[/] Session wiped.")


# ───────────────────────────── interests ─────────────────────────────


@app.command()
def interests() -> None:
    """Edit the topics you want more of, and the topics you want less of."""
    print_splash(console)
    print_mini_banner(console, "your interests")

    ints = load_interests() or Interests()

    console.print("[bold green]Topics you want MORE of[/] (one per line, empty line to finish):")
    if ints.likes:
        for t in ints.likes:
            console.print(f"  [green]+[/] {t}")
        if Confirm.ask("Clear and start over?", default=False):
            ints.likes = []
    new_likes = _read_lines("  + ")
    ints.likes.extend(new_likes)

    console.print("\n[bold red]Topics you want LESS of[/] (one per line, empty line to finish):")
    if ints.dislikes:
        for t in ints.dislikes:
            console.print(f"  [red]-[/] {t}")
        if Confirm.ask("Clear and start over?", default=False):
            ints.dislikes = []
    new_dislikes = _read_lines("  - ")
    ints.dislikes.extend(new_dislikes)

    notes = Prompt.ask(
        "\nAny extra notes for the agent? (free-text, e.g. 'I'm a backend engineer based in Berlin')",
        default=ints.notes or "",
    ).strip()
    ints.notes = notes or None

    save_interests(ints)
    console.print("\n[green]✓[/] Interests saved.")
    _print_interests(ints)


def _read_lines(prompt: str) -> list[str]:
    out: list[str] = []
    while True:
        try:
            line = console.input(prompt).strip()
        except EOFError:
            break
        if not line:
            break
        out.append(line)
    return out


def _print_interests(ints: Interests) -> None:
    t = Table(show_header=False, box=None, padding=(0, 2))
    t.add_row("[green]likes[/]", ", ".join(ints.likes) if ints.likes else "[dim](none)[/]")
    t.add_row("[red]dislikes[/]", ", ".join(ints.dislikes) if ints.dislikes else "[dim](none)[/]")
    if ints.notes:
        t.add_row("[cyan]notes[/]", ints.notes)
    console.print(t)


# ───────────────────────────── start ─────────────────────────────


@app.command()
def start(
    duration: Optional[str] = typer.Option(
        None,
        "--duration",
        "-d",
        help="How long to run. Examples: 30m, 4h, 2d, infinite. If omitted, you'll be asked interactively.",
    ),
    headless: bool = typer.Option(
        False,
        "--headless",
        help="Run the browser in the background. Not recommended — X is more likely to flag headless sessions.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Log every decision but don't actually click anything.",
    ),
) -> None:
    """Begin a re-training session."""
    from xinfluencer.interactive import run_session

    print_splash(console)
    cfg = load_config()
    if not cfg or not cfg.anthropic_api_key:
        console.print("[red]No API key configured.[/] Run [bold]xinfluencer init[/] first.")
        raise typer.Exit(1)

    ints = load_interests()
    if not ints or (not ints.likes and not ints.dislikes):
        console.print("[red]No interests configured.[/] Run [bold]xinfluencer interests[/] first.")
        raise typer.Exit(1)

    asyncio.run(
        run_session(
            console=console,
            config=cfg,
            interests=ints,
            duration=duration,
            headless=headless,
            dry_run=dry_run,
        )
    )


# ───────────────────────────── status ─────────────────────────────


@app.command()
def status() -> None:
    """Show config + last session stats + follow suggestions."""
    print_splash(console)
    cfg = load_config()
    ints = load_interests()

    table = Table(title="xinfluencer status", title_style="bold magenta", show_header=False, box=None)
    table.add_column(style="cyan", no_wrap=True)
    table.add_column()
    table.add_row("config file", str(config_path()))
    table.add_row("api key", "[green]configured[/]" if (cfg and cfg.anthropic_api_key) else "[red]missing[/]")
    table.add_row("model", (cfg.model if cfg else DEFAULT_MODEL) or DEFAULT_MODEL)
    if ints:
        table.add_row("likes", ", ".join(ints.likes) or "[dim](none)[/]")
        table.add_row("dislikes", ", ".join(ints.dislikes) or "[dim](none)[/]")
    console.print(table)

    from xinfluencer.config import load_suggestions

    suggestions = load_suggestions()
    if suggestions:
        console.print("\n[bold]Follow suggestions[/] (the agent thinks you might like these accounts):")
        for s in suggestions:
            console.print(f"  • [cyan]@{s['handle']}[/] — {s.get('reason', '')}")
    else:
        console.print("\n[dim]No follow suggestions yet. Run a session to gather some.[/]")


# ───────────────────────────── interactive menu ─────────────────────────────


def _interactive_menu() -> None:
    cfg = load_config()
    ints = load_interests()

    while True:
        console.print("\n[bold]What do you want to do?[/]")
        options = [
            ("1", "init", "Set up your Claude API key", cfg and cfg.anthropic_api_key),
            ("2", "login", "Log into X (one-time)", None),
            ("3", "interests", "Edit your interests", ints and (ints.likes or ints.dislikes)),
            ("4", "start", "Start re-training your feed", None),
            ("5", "status", "Show status", None),
            ("q", "quit", "Quit", None),
        ]
        for key, _name, desc, done in options:
            mark = " [green]✓[/]" if done else ""
            console.print(f"  [bold cyan]{key}[/]) {desc}{mark}")

        choice = Prompt.ask("\n>", choices=["1", "2", "3", "4", "5", "q"], default="4").strip()
        if choice == "q":
            console.print("[dim]bye 👋[/]")
            return
        action = {"1": init, "2": login, "3": interests, "4": start, "5": status}[choice]
        try:
            action()
        except typer.Exit:
            pass
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/]")


if __name__ == "__main__":
    app()
