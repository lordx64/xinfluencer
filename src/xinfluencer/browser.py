"""Playwright browser context wrapper — persistent so the user logs in once."""
from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from typing import AsyncIterator

from playwright.async_api import BrowserContext, Page, async_playwright

from xinfluencer.config import browser_data_dir

# A real-looking UA. Playwright's default screams "automation".
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@asynccontextmanager
async def open_browser(headless: bool = False) -> AsyncIterator[tuple[BrowserContext, Page]]:
    """Open a persistent Chromium context. Yields (context, page)."""
    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(browser_data_dir()),
            headless=headless,
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            timezone_id="Europe/London",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-default-browser-check",
                "--no-first-run",
            ],
        )
        # Belt-and-braces: hide the navigator.webdriver flag on every page.
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            yield context, page
        finally:
            await context.close()


def wipe_browser_state() -> None:
    """Delete the saved browser profile. User will need to log in again."""
    p = browser_data_dir()
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True, exist_ok=True)
