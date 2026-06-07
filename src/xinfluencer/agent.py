"""The Claude agent loop. Reads visible tweets, asks Claude to decide,
executes the decisions in the browser, then advances the feed.

Each batch is a multi-turn tool-use loop with Claude:
  • Vex can call memory_* tools (resolved inline, results returned to model).
  • Vex can call action tools (like_tweet, not_interested, suggest_follow,
    pivot_search) — these are queued and acknowledged immediately, and
    actually executed against the browser after the model is done thinking.
This keeps the network-bound work (clicks) sequential while letting Vex
gather memory context however it needs to.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from anthropic import Anthropic
from playwright.async_api import Page

from xinfluencer import memory as vmem
from xinfluencer.config import Config, add_suggestion
from xinfluencer.interests import Interests
from xinfluencer.prompts import build_batch_user_message, build_system_prompt
from xinfluencer.tools import AUTONOMOUS_TOOLS
from xinfluencer.twitter import (
    TweetSnapshot,
    ensure_for_you_tab,
    goto_home,
    human_pause,
    like_tweet,
    mark_not_interested,
    read_visible_tweets,
    scroll_feed,
    search,
)


MAX_TOOL_ITERATIONS = 5


@dataclass
class AgentStats:
    batches: int = 0
    tweets_seen: int = 0
    likes: int = 0
    not_interested: int = 0
    follow_suggestions: int = 0
    searches: int = 0
    memory_reads: int = 0
    memory_writes: int = 0
    errors: int = 0
    last_summary: str = ""
    suggested_handles: set[str] = field(default_factory=set)
    recent_actions: list[str] = field(default_factory=list)

    def push_action(self, line: str, cap: int = 12) -> None:
        self.recent_actions.append(line)
        if len(self.recent_actions) > cap:
            self.recent_actions = self.recent_actions[-cap:]


@dataclass
class ActionCall:
    name: str
    input: dict


class _NullAsyncCM:
    """`async with` no-op for the case where there is no shared lock."""

    async def __aenter__(self):
        return None

    async def __aexit__(self, *exc):
        return False


class XInfluencerAgent:
    def __init__(
        self,
        config: Config,
        interests: Interests,
        page: Page,
        *,
        dry_run: bool = False,
        browser_lock: asyncio.Lock | None = None,
        observer: Callable[[str], Awaitable[None]] | None = None,
    ):
        self.config = config
        self.interests = interests
        self.page = page
        self.dry_run = dry_run
        # When running in parallel with chat mode, we share the browser page
        # with the chat executor. The lock makes sure only one of us touches
        # the DOM at a time. In standalone autonomous mode (--autorun) the
        # lock is None and we never wait.
        self.browser_lock = browser_lock
        # Optional callback that gets one short string per noteworthy event.
        # The chat REPL uses it to interleave autonomous status into the
        # conversation; the standalone dashboard ignores it.
        self.observer = observer
        self.client = Anthropic(api_key=config.anthropic_api_key)
        self.stats = AgentStats()
        self._on_search_batches = 0
        self._max_search_batches = 4
        # Batches spent NOT on a search results page. When this gets high,
        # we nudge Vex to pivot_search so the algorithm gets fresh input
        # signal — not just home-feed reaction.
        self._batches_since_search = 0
        self._search_nudge_after = 4
        self._force_search_after = 8

    # ─────────────────────── lock helper ───────────────────────

    def _browser(self):
        """Returns an async context manager — the lock if shared, else a no-op."""
        if self.browser_lock is not None:
            return self.browser_lock
        return _NullAsyncCM()

    async def _emit(self, line: str) -> None:
        if self.observer is not None:
            try:
                await self.observer(line)
            except Exception:
                pass

    # ─────────────────────── main loop ───────────────────────

    async def run(self, deadline_ts: float | None) -> None:
        async with self._browser():
            await goto_home(self.page)
            await ensure_for_you_tab(self.page)
        await self._emit("autonomous started")

        while True:
            if deadline_ts is not None and time.time() > deadline_ts:
                await self._emit("autonomous finished (duration elapsed)")
                return
            try:
                await self._run_one_batch(deadline_ts)
            except (KeyboardInterrupt, asyncio.CancelledError):
                await self._emit("autonomous cancelled")
                raise
            except Exception as e:
                self.stats.errors += 1
                self.stats.push_action(f"[err] {type(e).__name__}: {e}")
                await self._emit(f"err: {type(e).__name__}: {e}")
                try:
                    async with self._browser():
                        await scroll_feed(self.page, screens=1.0)
                except Exception:
                    pass

    # ─────────────────────── batches ───────────────────────

    async def _run_one_batch(self, deadline_ts: float | None) -> None:
        # Browser read — hold the lock just for this.
        async with self._browser():
            snaps = await read_visible_tweets(self.page, limit=8)
            page_url = self.page.url
        self.stats.batches += 1
        self.stats.tweets_seen += len(snaps)

        if not snaps:
            async with self._browser():
                await scroll_feed(self.page, screens=1.2)
            return

        seconds_remaining = int(deadline_ts - time.time()) if deadline_ts is not None else None
        on_search_page = "/search" in (page_url or "")
        user_msg = build_batch_user_message(
            snapshots=snaps,
            suggested_handles=self.stats.suggested_handles,
            seconds_remaining=seconds_remaining,
            session_likes=self.stats.likes,
            session_not_interested=self.stats.not_interested,
            current_page=page_url,
            batches_since_search=self._batches_since_search,
            search_nudge_after=self._search_nudge_after,
            force_search_after=self._force_search_after,
        )

        # System prompt is rebuilt every batch so an updated MEMORY.md is
        # reflected immediately. The Claude call doesn't touch the browser —
        # we deliberately don't hold the lock during it, so chat can act.
        system = build_system_prompt(self.interests, chat_mode=False)
        actions, summary, pivot = await asyncio.to_thread(
            self._claude_turn, system, user_msg
        )

        if summary:
            self.stats.last_summary = summary

        async with self._browser():
            await self._execute_actions(actions, snaps)

            # Hard fallback — Claude declined to search even though it's been a
            # long time. Pick a query from the user's likes and force one in.
            forced = False
            if not pivot and self._batches_since_search >= self._force_search_after:
                pivot = self._fallback_query()
                forced = pivot is not None

            if pivot:
                await search(self.page, pivot)
                self.stats.searches += 1
                self._on_search_batches += 1
                self._batches_since_search = 0
                tag = "[search!forced]" if forced else "[search]"
                self.stats.push_action(f"{tag} {pivot}")
                await self._emit(f"batch {self.stats.batches}: pivot search → {pivot}")
            else:
                self._batches_since_search += 1
                if self._on_search_batches >= self._max_search_batches:
                    await goto_home(self.page)
                    await ensure_for_you_tab(self.page)
                    self._on_search_batches = 0
                    self.stats.push_action("[nav] back to For-You")
                    await self._emit(f"batch {self.stats.batches}: back to /home")
                await scroll_feed(self.page, screens=1.1)

        # One compact status emission per batch.
        await self._emit(
            f"batch {self.stats.batches}: "
            f"likes={self.stats.likes} ni={self.stats.not_interested} "
            f"sug={self.stats.follow_suggestions} searches={self.stats.searches}"
        )

    def _fallback_query(self) -> str | None:
        """Pick a deterministic-ish search query from the user's likes when
        Vex keeps forgetting to search. Rotates by session counters so we don't
        hit the same query every time."""
        likes = [t for t in (self.interests.likes or []) if t.strip()]
        if not likes:
            return None
        return likes[self.stats.searches % len(likes)]

    # ─────────────────────── one multi-turn Claude exchange ───────────────────────

    def _claude_turn(
        self, system: str, user_msg: str
    ) -> tuple[list[ActionCall], str, str | None]:
        """Run a multi-turn tool exchange. Memory tools execute inline; action
        tools are queued and ack'd. Returns (action_queue, final_text_summary,
        pivot_search_query)."""
        messages: list[dict] = [{"role": "user", "content": user_msg}]
        action_queue: list[ActionCall] = []
        text_blocks: list[str] = []
        pivot: str | None = None

        for _iter in range(MAX_TOOL_ITERATIONS):
            resp = self.client.messages.create(
                model=self.config.model,
                max_tokens=2048,
                system=system,
                tools=AUTONOMOUS_TOOLS,
                messages=messages,
            )
            messages.append({"role": "assistant", "content": resp.content})

            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            for b in resp.content:
                if getattr(b, "type", None) == "text" and (b.text or "").strip():
                    text_blocks.append(b.text.strip())

            if resp.stop_reason != "tool_use" or not tool_uses:
                break

            tool_results = []
            for tu in tool_uses:
                if tu.name.startswith("memory_"):
                    text, is_error = vmem.dispatch(tu.name, dict(tu.input))
                    if tu.name in {"memory_read", "memory_list"}:
                        self.stats.memory_reads += 1
                    else:
                        self.stats.memory_writes += 1
                        self.stats.push_action(f"[mem] {tu.name} {tu.input.get('name','')}")
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": text,
                            "is_error": is_error,
                        }
                    )
                else:
                    # Action tool — queue for later execution against browser.
                    action_queue.append(ActionCall(name=tu.name, input=dict(tu.input)))
                    if tu.name == "pivot_search":
                        q = str(tu.input.get("query", "")).strip()
                        if q:
                            pivot = q
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": "queued — will execute after this turn",
                        }
                    )

            messages.append({"role": "user", "content": tool_results})

        return action_queue, (" ".join(text_blocks))[:240], pivot

    # ─────────────────────── action execution ───────────────────────

    async def _execute_actions(self, actions: list[ActionCall], snaps: list[TweetSnapshot]) -> None:
        by_index = {s.index: s for s in snaps}
        for call in actions:
            if call.name == "like_tweet":
                idx = int(call.input.get("tweet_index", -1))
                snap = by_index.get(idx)
                if not snap or snap.already_liked:
                    continue
                if self.dry_run:
                    self.stats.likes += 1
                    self.stats.push_action(f"[like!dry] @{snap.author_handle}: {call.input.get('reason','')[:60]}")
                    continue
                if await like_tweet(self.page, snap):
                    self.stats.likes += 1
                    self.stats.push_action(f"[like] @{snap.author_handle}: {call.input.get('reason','')[:60]}")
                await human_pause(0.8, 2.2)

            elif call.name == "not_interested":
                idx = int(call.input.get("tweet_index", -1))
                snap = by_index.get(idx)
                if not snap:
                    continue
                if self.dry_run:
                    self.stats.not_interested += 1
                    self.stats.push_action(f"[ni!dry] @{snap.author_handle}: {call.input.get('reason','')[:60]}")
                    continue
                if await mark_not_interested(self.page, snap):
                    self.stats.not_interested += 1
                    self.stats.push_action(f"[ni] @{snap.author_handle}: {call.input.get('reason','')[:60]}")
                await human_pause(1.0, 2.5)

            elif call.name == "suggest_follow":
                handle = str(call.input.get("handle", "")).lstrip("@").strip()
                reason = str(call.input.get("reason", ""))
                if not handle or handle.lower() in {h.lower() for h in self.stats.suggested_handles}:
                    continue
                self.stats.suggested_handles.add(handle)
                self.stats.follow_suggestions += 1
                if not self.dry_run:
                    add_suggestion(handle, reason)
                self.stats.push_action(f"[suggest] @{handle}: {reason[:60]}")

            # pivot_search is handled by the main loop's navigation step.
