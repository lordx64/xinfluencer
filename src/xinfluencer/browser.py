"""Playwright browser context wrapper — persistent so the user logs in once."""
from __future__ import annotations

import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from playwright.async_api import BrowserContext, Page, async_playwright

from xinfluencer.config import browser_data_dir


class BrowserBusy(RuntimeError):
    """Raised when the persistent profile is locked by a live Chromium."""

# A real-looking UA. Playwright's default screams "automation".
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@asynccontextmanager
async def open_browser(headless: bool = False) -> AsyncIterator[tuple[BrowserContext, Page]]:
    """Open a persistent Chromium context. Yields (context, page).

    If the user_data_dir is locked by stale Singleton* files from a previous
    crashed Chromium, clean them up and retry once. If the lock is held by
    a still-living Chromium, raise BrowserBusy with a clear message."""
    profile = browser_data_dir()

    async def _launch(pw):
        return await pw.chromium.launch_persistent_context(
            user_data_dir=str(profile),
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

    async with async_playwright() as pw:
        try:
            context = await _launch(pw)
        except Exception as e:
            msg = str(e)
            looks_locked = (
                "Opening in existing browser session" in msg
                or "already in use" in msg
                or "ProcessSingleton" in msg
                or "SingletonLock" in msg
            )
            if not looks_locked:
                raise
            cleaned = _cleanup_stale_chromium_locks(profile)
            if not cleaned:
                raise BrowserBusy(
                    f"chromium profile at {profile} is held by a live process. "
                    f"close any other xinfluencer or chromium window using that "
                    f"profile, then try again. (or wipe with /logout to start fresh.)"
                ) from e
            # Retry exactly once after cleaning.
            context = await _launch(pw)

        # Belt-and-braces: hide the navigator.webdriver flag on every page.
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            yield context, page
        finally:
            try:
                await context.close()
            except Exception:
                pass


def _cleanup_stale_chromium_locks(profile_dir: Path) -> bool:
    """Remove SingletonLock/Socket/Cookie if the PID inside SingletonLock is
    NOT a live process. Returns True if anything was actually removed."""
    lock = profile_dir / "SingletonLock"
    if not lock.is_symlink() and not lock.exists():
        # Sometimes only Socket/Cookie linger. Remove both if no lock exists.
        socket = profile_dir / "SingletonSocket"
        cookie = profile_dir / "SingletonCookie"
        removed_any = False
        for p in (socket, cookie):
            if p.exists() or p.is_symlink():
                try:
                    p.unlink()
                    removed_any = True
                except OSError:
                    pass
        return removed_any

    # SingletonLock is a symlink whose target is "PID@hostname".
    pid: int | None = None
    if lock.is_symlink():
        try:
            target = os.readlink(lock)
            pid_part = target.split("@", 1)[0].strip()
            pid = int(pid_part)
        except (OSError, ValueError):
            pid = None

    if pid is None:
        # Can't read PID — assume stale, clean it.
        alive = False
    else:
        alive = _pid_is_alive(pid)

    if alive:
        return False

    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        p = profile_dir / name
        try:
            if p.is_symlink() or p.exists():
                p.unlink()
        except OSError:
            pass
    return True


def _pid_is_alive(pid: int) -> bool:
    """True if a process with this PID exists. signal 0 is a no-op probe."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # PID exists but isn't ours. Conservative: treat as alive.
        return True
    except OSError:
        return False


def wipe_browser_state() -> None:
    """Delete the saved browser profile. User will need to log in again."""
    p = browser_data_dir()
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True, exist_ok=True)
