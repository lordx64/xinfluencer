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
        self.stats = AgentStats()
        self._on_search_batches = 0
        self._max_search_batches = 4

    # ─────────────────────── main loop ───────────────────────

    async def run(self, deadline_ts: float | None) -> None:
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
                try:
                    await scroll_feed(self.page, screens=1.0)
                except Exception:
                    pass

    # ─────────────────────── batches ───────────────────────

    async def _run_one_batch(self, deadline_ts: float | None) -> None:
        snaps = await read_visible_tweets(self.page, limit=8)
        self.stats.batches += 1
        self.stats.tweets_seen += len(snaps)

        if not snaps:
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

        # System prompt is rebuilt every batch so an updated MEMORY.md is
        # reflected immediately.
        system = build_system_prompt(self.interests, chat_mode=False)
        actions, summary, pivot = await asyncio.to_thread(
            self._claude_turn, system, user_msg
        )

        if summary:
            self.stats.last_summary = summary

        await self._execute_actions(actions, snaps)

        # Next-navigation decision: pivot search > scroll > occasionally home.
        if pivot:
            await search(self.page, pivot)
            self.stats.searches += 1
            self._on_search_batches += 1
            self.stats.push_action(f"[search] {pivot}")
        else:
            if self._on_search_batches >= self._max_search_batches:
                await goto_home(self.page)
                await ensure_for_you_tab(self.page)
                self._on_search_batches = 0
                self.stats.push_action("[nav] back to For-You")
            await scroll_feed(self.page, screens=1.1)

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
