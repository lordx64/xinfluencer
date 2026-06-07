"""Interactive session runner: parse duration, confirm, launch, dashboard."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Optional

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from xinfluencer.agent import AgentStats, XInfluencerAgent
from xinfluencer.browser import open_browser
from xinfluencer.config import Config
from xinfluencer.interests import Interests
from xinfluencer.splash import (
    VEX_DRY_RUN_NOTE,
    print_mini_banner,
    print_vex_says,
    vex_farewell,
    vex_greeting,
)


# ─────────────────────── duration parsing ───────────────────────


_DURATION_RE = re.compile(r"^\s*(\d+)\s*([smhd])\s*$", re.I)


def parse_duration(s: str | None) -> int | None:
    """Return seconds, or None for infinite. Raises ValueError on bad input."""
    if s is None:
        return None
    s = s.strip().lower()
    if s in {"inf", "infinite", "forever", "0"}:
        return None
    m = _DURATION_RE.match(s)
    if not m:
        raise ValueError(f"can't parse duration {s!r} — try '30m', '4h', '2d', or 'infinite'")
    n = int(m.group(1))
    unit = m.group(2)
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return n * mult


def _format_remaining(seconds: int | None) -> str:
    if seconds is None:
        return "∞"
    if seconds < 0:
        seconds = 0
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


# ─────────────────────── pre-flight ───────────────────────


async def _preflight(console: Console, ints: Interests, duration_s: int | None, dry_run: bool) -> bool:
    print_mini_banner(console, "session pre-flight")
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_row("[green]likes[/]", ", ".join(ints.likes) or "[dim](none)[/]")
    table.add_row("[red]dislikes[/]", ", ".join(ints.dislikes) or "[dim](none)[/]")
    if ints.notes:
        table.add_row("[cyan]notes[/]", ints.notes)
    table.add_row("[yellow]duration[/]", _format_remaining(duration_s) if duration_s else "infinite")
    table.add_row("[yellow]mode[/]", "DRY RUN (no clicks)" if dry_run else "live")
    console.print(table)
    return Confirm.ask("\n[bold]Begin session?[/]", default=True)


# ─────────────────────── live dashboard ───────────────────────


def _render_dashboard(stats: AgentStats, started: float, deadline: float | None) -> Panel:
    elapsed = int(time.time() - started)
    remaining = None if deadline is None else int(deadline - time.time())

    top = Table.grid(padding=(0, 3))
    top.add_column(justify="left")
    top.add_column(justify="left")
    top.add_column(justify="left")
    top.add_column(justify="left")
    top.add_row(
        Text.assemble(("elapsed   ", "dim"), (_format_remaining(elapsed), "bold")),
        Text.assemble(("remaining ", "dim"), (_format_remaining(remaining), "bold yellow")),
        Text.assemble(("batches   ", "dim"), (str(stats.batches), "bold")),
        Text.assemble(("tweets    ", "dim"), (str(stats.tweets_seen), "bold")),
    )
    top.add_row(
        Text.assemble(("liked     ", "dim"), (str(stats.likes), "bold green")),
        Text.assemble(("not-int.  ", "dim"), (str(stats.not_interested), "bold red")),
        Text.assemble(("follow-sug", "dim"), (str(stats.follow_suggestions), "bold cyan")),
        Text.assemble(("searches  ", "dim"), (str(stats.searches), "bold magenta")),
    )

    actions = Table(show_header=False, box=None, padding=(0, 1))
    actions.add_column(overflow="fold")
    if stats.recent_actions:
        for line in stats.recent_actions[-10:]:
            style = "white"
            if line.startswith("[like"):
                style = "green"
            elif line.startswith("[ni"):
                style = "red"
            elif line.startswith("[suggest"):
                style = "cyan"
            elif line.startswith("[search"):
                style = "magenta"
            elif line.startswith("[nav"):
                style = "yellow"
            elif line.startswith("[err"):
                style = "bold red"
            actions.add_row(Text(line, style=style))
    else:
        actions.add_row(Text("(waiting for first batch…)", style="dim"))

    summary = stats.last_summary or "vex › (warming up — first batch incoming)"
    if stats.last_summary:
        summary = f"vex › {stats.last_summary}"

    body = Group(
        top,
        Text(""),
        Panel(actions, title="recent actions", border_style="dim", padding=(0, 1)),
        Panel(Text(summary, style="italic magenta"), title="vex says", border_style="magenta", padding=(0, 1)),
    )
    return Panel(body, title="[bold magenta]xinfluencer — vex is on shift[/]", border_style="magenta")


# ─────────────────────── main entry ───────────────────────


async def run_session(
    *,
    console: Console,
    config: Config,
    interests: Interests,
    duration: Optional[str],
    headless: bool,
    dry_run: bool,
) -> None:
    # Resolve duration — prompt if missing.
    if duration is None:
        console.print("\n[bold]How long should the agent run?[/]")
        console.print("[dim]Examples: 30m, 4h, 2d, infinite[/]")
        while True:
            raw = Prompt.ask("duration", default="2h")
            try:
                duration_s = parse_duration(raw)
                break
            except ValueError as e:
                console.print(f"[red]{e}[/]")
    else:
        duration_s = parse_duration(duration)

    if not await _preflight(console, interests, duration_s, dry_run):
        console.print("[dim]aborted.[/]")
        return

    print_vex_says(console, vex_greeting())
    if dry_run:
        print_vex_says(console, VEX_DRY_RUN_NOTE)
    console.print("\n[cyan]launching browser…[/]  [dim](headless={})[/]".format(headless))

    started = time.time()
    deadline = (started + duration_s) if duration_s is not None else None

    async with open_browser(headless=headless) as (_ctx, page):
        # Sanity check: are we logged in?
        await page.goto("https://x.com/home", wait_until="domcontentloaded")
        try:
            await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=15_000)
        except Exception:
            console.print(
                "[red]Could not reach the X home feed.[/] "
                "You probably need to run [bold]xinfluencer login[/] first."
            )
            return
        if "/login" in page.url or "/i/flow/login" in page.url:
            console.print(
                "[red]X is asking you to log in.[/] "
                "Run [bold]xinfluencer login[/] first."
            )
            return

        agent = XInfluencerAgent(config=config, interests=interests, page=page, dry_run=dry_run)

        # Run the agent loop, with a parallel coroutine that updates the dashboard.
        stop_event = asyncio.Event()

        async def observer(_stats: AgentStats) -> None:
            return None

        with Live(
            _render_dashboard(agent.stats, started, deadline),
            console=console,
            refresh_per_second=4,
            screen=False,
        ) as live:

            async def repaint_loop():
                while not stop_event.is_set():
                    try:
                        live.update(_render_dashboard(agent.stats, started, deadline))
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)

            paint_task = asyncio.create_task(repaint_loop())
            try:
                await agent.run(deadline_ts=deadline, observer=observer)
            except KeyboardInterrupt:
                console.print("\n[yellow]Stopping…[/]")
            finally:
                stop_event.set()
                await asyncio.sleep(0.1)
                paint_task.cancel()
                try:
                    await paint_task
                except (asyncio.CancelledError, Exception):
                    pass
                # final paint
                live.update(_render_dashboard(agent.stats, started, deadline))

    # Post-session summary.
    print_mini_banner(console, "session complete")
    summary = Table(show_header=False, box=None, padding=(0, 2))
    summary.add_row("batches", str(agent.stats.batches))
    summary.add_row("tweets seen", str(agent.stats.tweets_seen))
    summary.add_row("[green]liked[/]", str(agent.stats.likes))
    summary.add_row("[red]not interested[/]", str(agent.stats.not_interested))
    summary.add_row("[cyan]follow suggestions[/]", str(agent.stats.follow_suggestions))
    summary.add_row("searches", str(agent.stats.searches))
    summary.add_row("errors", str(agent.stats.errors))
    console.print(summary)
    if agent.stats.suggested_handles:
        console.print(
            "\n[bold]Suggested accounts to follow[/] (run [cyan]xinfluencer status[/] anytime to review):"
        )
        for h in agent.stats.suggested_handles:
            console.print(f"  • [cyan]@{h}[/]")

    console.print()
    print_vex_says(console, vex_farewell())
