"""The Claude agent loop. Reads visible tweets, asks Claude to decide,
executes the decisions in the browser, then advances the feed."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from anthropic import Anthropic
from playwright.async_api import Page

from xinfluencer.config import Config, add_suggestion
from xinfluencer.interests import Interests
from xinfluencer.prompts import build_batch_user_message, build_system_prompt
from xinfluencer.tools import TOOLS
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


@dataclass
class AgentStats:
    batches: int = 0
    tweets_seen: int = 0
    likes: int = 0
    not_interested: int = 0
    follow_suggestions: int = 0
    searches: int = 0
    errors: int = 0
    last_summary: str = ""
    suggested_handles: set[str] = field(default_factory=set)
    recent_actions: list[str] = field(default_factory=list)  # short log lines for the dashboard

    def push_action(self, line: str, cap: int = 12) -> None:
        self.recent_actions.append(line)
        if len(self.recent_actions) > cap:
            self.recent_actions = self.recent_actions[-cap:]


ObserverFn = Callable[[AgentStats], Awaitable[None]] | None


class XInfluencerAgent:
    def __init__(
        self,
        config: Config,
        interests: Interests,
        page: Page,
        *,
        dry_run: bool = False,
    ):
        self.config = config
        self.interests = interests
        self.page = page
        self.dry_run = dry_run
        self.client = Anthropic(api_key=config.anthropic_api_key)
        self.system_prompt = build_system_prompt(interests)
        self.stats = AgentStats()
        # Force a pivot back home after this many consecutive search batches.
        self._on_search_batches = 0
        self._max_search_batches = 4

    # ─────────────────────── main loop ───────────────────────

    async def run(
        self,
        deadline_ts: float | None,
        observer: ObserverFn = None,
    ) -> None:
        await goto_home(self.page)
        await ensure_for_you_tab(self.page)

        while True:
            if deadline_ts is not None and time.time() > deadline_ts:
                return

            try:
                await self._run_one_batch(deadline_ts)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                self.stats.errors += 1
                self.stats.push_action(f"[err] {type(e).__name__}: {e}")
                # Recover by scrolling a bit and continuing.
                try:
                    await scroll_feed(self.page, screens=1.0)
                except Exception:
                    pass

            if observer:
                await observer(self.stats)

    # ─────────────────────── batches ───────────────────────

    async def _run_one_batch(self, deadline_ts: float | None) -> None:
        snaps = await read_visible_tweets(self.page, limit=8)
        self.stats.batches += 1
        self.stats.tweets_seen += len(snaps)

        if not snaps:
            # Nothing to look at — scroll and try again.
            await scroll_feed(self.page, screens=1.2)
            return

        seconds_remaining = int(deadline_ts - time.time()) if deadline_ts is not None else None
        user_msg = build_batch_user_message(
            snapshots=snaps,
            suggested_handles=self.stats.suggested_handles,
            seconds_remaining=seconds_remaining,
            session_likes=self.stats.likes,
            session_not_interested=self.stats.not_interested,
        )

        decisions = await asyncio.to_thread(self._ask_claude, user_msg)
        await self._execute(decisions, snaps)

        # After acting, decide where to go next.
        if decisions.pivot_search_query:
            await search(self.page, decisions.pivot_search_query)
            self.stats.searches += 1
            self._on_search_batches += 1
            self.stats.push_action(f"[search] {decisions.pivot_search_query}")
        else:
            if self._on_search_batches >= self._max_search_batches:
                # We've been scrolling search results — return to the For-You
                # feed so we keep training the actual home ranker.
                await goto_home(self.page)
                await ensure_for_you_tab(self.page)
                self._on_search_batches = 0
                self.stats.push_action("[nav] back to For-You")
            await scroll_feed(self.page, screens=1.1)

        if decisions.summary:
            self.stats.last_summary = decisions.summary

    # ─────────────────────── claude call ───────────────────────

    def _ask_claude(self, user_msg: str) -> "BatchDecisions":
        resp = self.client.messages.create(
            model=self.config.model,
            max_tokens=2048,
            system=self.system_prompt,
            tools=TOOLS,
            messages=[{"role": "user", "content": user_msg}],
        )
        return BatchDecisions.from_response(resp)

    # ─────────────────────── execution ───────────────────────

    async def _execute(self, decisions: "BatchDecisions", snaps: list[TweetSnapshot]) -> None:
        by_index = {s.index: s for s in snaps}

        for call in decisions.calls:
            if call.name == "like_tweet":
                idx = int(call.input.get("tweet_index", -1))
                snap = by_index.get(idx)
                if not snap or snap.already_liked:
                    continue
                if self.dry_run:
                    self.stats.likes += 1
                    self.stats.push_action(f"[like!dry] @{snap.author_handle}: {call.input.get('reason','')[:60]}")
                    continue
                ok = await like_tweet(self.page, snap)
                if ok:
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
                ok = await mark_not_interested(self.page, snap)
                if ok:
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

            elif call.name == "pivot_search":
                # Handled by the runner after execution — recorded here only.
                pass


# ─────────────────────── response parsing ───────────────────────


@dataclass
class ToolCall:
    name: str
    input: dict


@dataclass
class BatchDecisions:
    calls: list[ToolCall] = field(default_factory=list)
    summary: str = ""
    pivot_search_query: str | None = None

    @classmethod
    def from_response(cls, resp) -> "BatchDecisions":
        calls: list[ToolCall] = []
        texts: list[str] = []
        pivot: str | None = None
        for block in resp.content:
            btype = getattr(block, "type", None)
            if btype == "tool_use":
                calls.append(ToolCall(name=block.name, input=dict(block.input)))
                if block.name == "pivot_search":
                    q = str(block.input.get("query", "")).strip()
                    if q:
                        pivot = q
            elif btype == "text":
                t = (block.text or "").strip()
                if t:
                    texts.append(t)
        return cls(calls=calls, summary=" ".join(texts)[:240], pivot_search_query=pivot)
