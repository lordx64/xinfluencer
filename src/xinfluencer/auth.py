"""First-time X/Twitter login. Opens a real browser, waits for the user to log in,
saves nothing extra — Playwright's persistent context handles cookies."""
from __future__ import annotations

import asyncio

from rich.console import Console

from xinfluencer.browser import open_browser

X_HOME = "https://x.com/home"
X_LOGIN = "https://x.com/login"


async def run_login_flow(console: Console) -> None:
    """Open Chromium pointed at x.com/login and wait until the user lands on /home."""
    console.print("[cyan]opening chromium…[/]")
    async with open_browser(headless=False) as (_ctx, page):
        await page.goto(X_LOGIN, wait_until="domcontentloaded")
        console.print(
            "\n[bold]A Chromium window just opened.[/]\n"
            "  1. Log into your X account (use 2FA if you have it).\n"
            "  2. Once you see your home feed, come back here.\n"
        )
        console.print("[dim]Waiting for you to reach the home feed… (Ctrl-C to abort)[/]")

        try:
            await _wait_for_home(page)
        except asyncio.CancelledError:
            console.print("[yellow]Login cancelled.[/]")
            return

        # Try to read the logged-in handle for a nice confirmation.
        handle = await _read_handle(page)
        if handle:
            console.print(f"\n[green]✓ Logged in as[/] [bold cyan]@{handle}[/]")
        else:
            console.print("\n[green]✓ Login detected.[/]")
        console.print("Session saved. You can close any extra tabs. Next: [bold]xinfluencer interests[/]\n")


async def _wait_for_home(page, timeout_s: int = 600) -> None:
    """Block until the URL looks like the logged-in home feed."""
    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        url = page.url
        if "/home" in url:
            # Wait for the primary column to render so we know we're really in.
            try:
                await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=5_000)
                return
            except Exception:
                pass
        await asyncio.sleep(1.0)
    raise TimeoutError("Did not reach /home in time.")


async def _read_handle(page) -> str | None:
    try:
        # The "post" button area carries the AccountSwitcher link with the user's handle.
        await page.wait_for_selector('[data-testid="AppTabBar_Profile_Link"]', timeout=5_000)
        href = await page.eval_on_selector(
            '[data-testid="AppTabBar_Profile_Link"]', "el => el.getAttribute('href')"
        )
        if href and href.startswith("/"):
            return href.strip("/").split("/")[0]
    except Exception:
        return None
    return None
