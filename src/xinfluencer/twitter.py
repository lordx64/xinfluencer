"""All X-specific DOM interactions live here. Selectors prefer [data-testid]
because those break less often than class names. If X changes things, fix here."""
from __future__ import annotations

import asyncio
import random
import re
from dataclasses import dataclass, field

from playwright.async_api import Page, TimeoutError as PWTimeoutError

X_HOME = "https://x.com/home"
X_EXPLORE = "https://x.com/explore"
X_SEARCH = "https://x.com/search?q={q}&src=typed_query&f=live"


@dataclass
class TweetSnapshot:
    """A snapshot of one visible tweet, with everything Claude needs to decide."""

    index: int                       # 0-based index among visible tweets at scan time
    tweet_id: str | None             # status id from the permalink, if found
    author_handle: str | None
    author_display: str | None
    text: str
    is_promoted: bool = False
    is_reposted: bool = False
    media_kinds: list[str] = field(default_factory=list)  # ["image", "video", ...]
    already_liked: bool = False

    def short(self) -> str:
        head = f"@{self.author_handle}" if self.author_handle else "(unknown)"
        flag = " [AD]" if self.is_promoted else ""
        return f"#{self.index} {head}{flag}: {self.text[:200]}"


# ─────────────────────── helpers ───────────────────────


async def human_pause(min_s: float = 0.4, max_s: float = 1.6) -> None:
    """Pause for a randomized human-ish amount of time."""
    await asyncio.sleep(random.uniform(min_s, max_s))


async def goto_home(page: Page) -> None:
    if "/home" not in page.url:
        await page.goto(X_HOME, wait_until="domcontentloaded")
    await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=20_000)
    await human_pause(1.0, 2.5)


async def ensure_for_you_tab(page: Page) -> None:
    """Click 'For you' if we're not on it. Best-effort — failure is non-fatal."""
    try:
        for_you = page.get_by_role("tab", name="For you")
        if await for_you.count() > 0:
            await for_you.first.click()
            await human_pause(0.6, 1.4)
    except Exception:
        pass


# ─────────────────────── reading the feed ───────────────────────


async def read_visible_tweets(page: Page, limit: int = 8) -> list[TweetSnapshot]:
    """Pull the currently visible tweets out of the DOM."""
    # Wait for at least one tweet article.
    try:
        await page.wait_for_selector('article[data-testid="tweet"]', timeout=10_000)
    except PWTimeoutError:
        return []

    raw = await page.evaluate(
        """(limit) => {
            const out = [];
            const arts = document.querySelectorAll('article[data-testid="tweet"]');
            for (let i = 0; i < arts.length && out.length < limit; i++) {
                const a = arts[i];
                const rect = a.getBoundingClientRect();
                // Only consider tweets actually in or near viewport.
                if (rect.bottom < -200 || rect.top > window.innerHeight + 200) continue;

                const textEl = a.querySelector('[data-testid="tweetText"]');
                const text = textEl ? textEl.innerText : '';

                // Author handle lives in a link like <a href="/handle">
                let handle = null, display = null;
                const userBlock = a.querySelector('[data-testid="User-Name"]');
                if (userBlock) {
                    const links = userBlock.querySelectorAll('a[href^="/"]');
                    for (const l of links) {
                        const h = l.getAttribute('href');
                        if (h && /^\\/[A-Za-z0-9_]+$/.test(h)) {
                            handle = h.slice(1);
                            const span = l.querySelector('span');
                            display = span ? span.innerText : null;
                            break;
                        }
                    }
                }

                // Status (tweet) id from the permalink on the timestamp.
                let tweetId = null;
                const timeLink = a.querySelector('a[href*="/status/"] time')?.parentElement;
                if (timeLink) {
                    const m = timeLink.getAttribute('href').match(/\\/status\\/(\\d+)/);
                    if (m) tweetId = m[1];
                }

                // Promoted?
                const isPromoted = !!a.innerText.match(/^\\s*Ad\\s*$/m)
                    || a.innerText.includes('Promoted');

                // Reposted by?
                const isReposted = !!a.innerText.match(/repost(ed)?/i);

                // Already liked?
                const alreadyLiked = !!a.querySelector('[data-testid="unlike"]');

                // Media kinds.
                const media = [];
                if (a.querySelector('[data-testid="tweetPhoto"]')) media.push('image');
                if (a.querySelector('video')) media.push('video');
                if (a.querySelector('[data-testid="card.wrapper"]')) media.push('link_card');

                out.push({
                    tweetId, handle, display, text,
                    isPromoted, isReposted, mediaKinds: media, alreadyLiked,
                });
            }
            return out;
        }""",
        limit,
    )
    snaps: list[TweetSnapshot] = []
    for i, t in enumerate(raw):
        snaps.append(
            TweetSnapshot(
                index=i,
                tweet_id=t.get("tweetId"),
                author_handle=t.get("handle"),
                author_display=t.get("display"),
                text=(t.get("text") or "").strip(),
                is_promoted=bool(t.get("isPromoted")),
                is_reposted=bool(t.get("isReposted")),
                media_kinds=list(t.get("mediaKinds") or []),
                already_liked=bool(t.get("alreadyLiked")),
            )
        )
    return snaps


async def _locate_tweet(page: Page, snap: TweetSnapshot):
    """Return a Playwright Locator for the given tweet, preferring tweet_id."""
    if snap.tweet_id:
        loc = page.locator(f'article[data-testid="tweet"]:has(a[href*="/status/{snap.tweet_id}"])')
        if await loc.count() > 0:
            return loc.first
    # Fallback: nth visible article. Less reliable if the feed shifted.
    return page.locator('article[data-testid="tweet"]').nth(snap.index)


# ─────────────────────── actions ───────────────────────


async def like_tweet(page: Page, snap: TweetSnapshot) -> bool:
    tweet = await _locate_tweet(page, snap)
    try:
        await tweet.scroll_into_view_if_needed(timeout=4_000)
        await human_pause(0.3, 0.9)
        like_btn = tweet.locator('[data-testid="like"]').first
        if await like_btn.count() == 0:
            return False  # already liked, or not visible
        await like_btn.click()
        await human_pause(0.5, 1.2)
        return True
    except Exception:
        return False


async def mark_not_interested(page: Page, snap: TweetSnapshot) -> bool:
    """Open the caret menu and click 'Not interested in this post'."""
    tweet = await _locate_tweet(page, snap)
    try:
        await tweet.scroll_into_view_if_needed(timeout=4_000)
        await human_pause(0.3, 0.9)
        caret = tweet.locator('[data-testid="caret"]').first
        if await caret.count() == 0:
            return False
        await caret.click()
        await human_pause(0.3, 0.8)
        # The menu is rendered at the document root, not inside the article.
        menu_item = page.get_by_role("menuitem", name=re.compile(r"not interested", re.I)).first
        if await menu_item.count() == 0:
            menu_item = page.locator('div[role="menuitem"]:has-text("Not interested")').first
        await menu_item.click(timeout=4_000)
        await human_pause(0.5, 1.2)
        # X often shows a confirmation toast — close any open menu.
        await page.keyboard.press("Escape")
        return True
    except Exception:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return False


async def scroll_feed(page: Page, screens: float = 1.0) -> None:
    """Scroll the feed down by `screens` viewport-heights, with human-like motion."""
    height = await page.evaluate("() => window.innerHeight")
    total = int(height * screens)
    step = random.randint(140, 260)
    moved = 0
    while moved < total:
        delta = min(step, total - moved)
        await page.mouse.wheel(0, delta)
        moved += delta
        await asyncio.sleep(random.uniform(0.08, 0.22))
    await human_pause(0.8, 2.2)


async def search(page: Page, query: str) -> None:
    """Run a 'Latest' search for the query."""
    await page.goto(X_SEARCH.format(q=_url_encode(query)), wait_until="domcontentloaded")
    await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=20_000)
    await human_pause(1.0, 2.5)


def _url_encode(q: str) -> str:
    from urllib.parse import quote_plus

    return quote_plus(q)
