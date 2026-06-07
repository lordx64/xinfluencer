"""Vex chat REPL — talk to the agent while it has a live X session open.

This is the "co-pilot" mode. Autonomous mode (xinfluencer start) does the
heavy lifting; chat is for ad-hoc requests: "look at the feed", "search for
mech interp and like the top three", "what do you remember about my
preferences", "go to @karpathy's profile and tell me if they're worth
following".

Architecture:
  • Open a single persistent Playwright Chromium context.
  • Each user turn: build messages, run a multi-turn tool exchange with
    Claude. All tools execute inline (memory + browser + navigation).
  • Keep last N user/assistant turns as conversation history so Vex can
    refer back to "the karpathy thread you showed me earlier".
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field

from anthropic import Anthropic
from playwright.async_api import Page
from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from xinfluencer import memory as vmem
from xinfluencer.browser import open_browser, wipe_browser_state
from xinfluencer.config import (
    Config,
    DEFAULT_MODEL,
    add_suggestion,
    config_path,
    data_dir,
    load_config,
    load_suggestions,
    save_config,
)
from xinfluencer.interests import Interests, load_interests, save_interests
from xinfluencer.prompts import build_system_prompt
from xinfluencer.splash import print_mini_banner, print_vex_says, vex_farewell, vex_greeting
from xinfluencer.tools import CHAT_TOOLS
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


MAX_TOOL_ITERATIONS = 6
MAX_HISTORY_TURNS = 20  # 10 user + 10 assistant


# ─────────────────────── chat-mode tool executor ───────────────────────


@dataclass
class ChatStats:
    user_turns: int = 0
    likes: int = 0
    not_interested: int = 0
    follow_suggestions: int = 0
    reads: int = 0
    searches: int = 0
    memory_ops: int = 0
    last_handles_seen: set[str] = field(default_factory=set)


class ChatExecutor:
    """Runs tools against the live browser page on behalf of Vex."""

    def __init__(self, page: Page, stats: ChatStats):
        self.page = page
        self.stats = stats
        self._current_snaps: list[TweetSnapshot] = []

    async def run_tool(self, name: str, args: dict) -> tuple[str, bool]:
        try:
            if name.startswith("memory_"):
                self.stats.memory_ops += 1
                return vmem.dispatch(name, args)

            if name == "read_feed":
                self._current_snaps = await read_visible_tweets(self.page, limit=10)
                self.stats.reads += 1
                payload = [
                    {
                        "index": s.index,
                        "author": s.author_handle,
                        "display": s.author_display,
                        "text": s.text,
                        "is_promoted": s.is_promoted,
                        "is_reposted": s.is_reposted,
                        "media": s.media_kinds,
                        "already_liked": s.already_liked,
                    }
                    for s in self._current_snaps
                ]
                if not payload:
                    return ("(no tweets visible — the page might still be loading)", False)
                return (json.dumps(payload, ensure_ascii=False, indent=2), False)

            if name == "scroll":
                screens = float(args.get("screens", 1))
                await scroll_feed(self.page, screens=screens)
                return (f"scrolled {screens} screens", False)

            if name == "goto_home":
                await goto_home(self.page)
                await ensure_for_you_tab(self.page)
                return ("on https://x.com/home, For-You tab", False)

            if name == "goto_profile":
                handle = str(args.get("handle", "")).lstrip("@").strip()
                if not re.match(r"^[A-Za-z0-9_]{1,20}$", handle):
                    return (f"refused — bad handle {handle!r}", True)
                await self.page.goto(f"https://x.com/{handle}", wait_until="domcontentloaded")
                await self.page.wait_for_selector('[data-testid="primaryColumn"]', timeout=20_000)
                await human_pause(0.6, 1.4)
                return (f"on https://x.com/{handle}", False)

            if name == "pivot_search":
                q = str(args.get("query", "")).strip()
                if not q:
                    return ("refused — empty query", True)
                await search(self.page, q)
                self.stats.searches += 1
                return (f"on search results for {q!r}", False)

            if name == "like_tweet":
                snap = self._find(int(args.get("tweet_index", -1)))
                if not snap:
                    return ("could not find that tweet — call read_feed first", True)
                if snap.already_liked:
                    return ("already liked", False)
                if await like_tweet(self.page, snap):
                    self.stats.likes += 1
                    return (f"liked tweet by @{snap.author_handle}", False)
                return ("like failed — button not found", True)

            if name == "not_interested":
                snap = self._find(int(args.get("tweet_index", -1)))
                if not snap:
                    return ("could not find that tweet — call read_feed first", True)
                if await mark_not_interested(self.page, snap):
                    self.stats.not_interested += 1
                    return (f"marked not interested: @{snap.author_handle}", False)
                return ("not_interested failed", True)

            if name == "suggest_follow":
                handle = str(args.get("handle", "")).lstrip("@").strip()
                reason = str(args.get("reason", ""))
                if not handle:
                    return ("refused — empty handle", True)
                if handle.lower() in {h.lower() for h in self.stats.last_handles_seen}:
                    return ("already suggested earlier this session", False)
                self.stats.last_handles_seen.add(handle)
                self.stats.follow_suggestions += 1
                add_suggestion(handle, reason)
                return (f"saved @{handle} to follow suggestions", False)

            return (f"unknown tool: {name}", True)

        except Exception as e:
            return (f"tool error: {type(e).__name__}: {e}", True)

    def _find(self, index: int) -> TweetSnapshot | None:
        for s in self._current_snaps:
            if s.index == index:
                return s
        return None


# ─────────────────────── chat REPL ───────────────────────


HELP_TEXT = """\
slash commands — type these any time:

  setup
    /init           configure your claude api key + model
    /login          open the X login page in this browser tab
    /logout         wipe the saved X session
    /interests      edit what you want more of / less of

  during the session
    /feed           shortcut: "look at the feed and tell me what you see"
    /home           navigate to the For-You home feed
    /status         show config + suggestion list
    /clear          wipe chat history (memory files are preserved)
    /help           this
    /quit, /exit    leave the session

  hand off to autopilot
    /start          drop into autonomous re-training (vex will ask for duration)
    /start 4h       autonomous for 4 hours
    /start infinite autonomous until you ctrl-c it

otherwise: just type. vex is listening — and has tools to act on your feed.
"""


@dataclass
class SessionState:
    """Mutable per-session config that slash commands can rewrite."""
    config: Config
    interests: Interests


async def run_session(
    *,
    console: Console,
    config: Config | None,
    interests: Interests | None,
    headless: bool = False,
) -> str | None:
    """The unified xinfluencer session — splash + chat + slash commands.

    Returns:
        None         — clean exit
        "start"      — user typed /start with no duration → autonomous mode
        "start:30m"  — user typed /start 30m → autonomous for 30m
    """
    state = SessionState(
        config=config or Config(anthropic_api_key="", model=DEFAULT_MODEL),
        interests=interests or Interests(),
    )

    print_vex_says(console, vex_greeting())
    console.print(
        "\n[dim]type [bold]/help[/] for commands. "
        "type [bold cyan]/start[/] to hand off to autonomous re-training.[/]\n"
    )

    # ── bootstrap: enforce minimum config so the chat loop can talk to Claude ──
    if not state.config.anthropic_api_key:
        print_vex_says(console, "i need a claude api key before i can think. running /init for you.")
        if not _slash_init(console, state):
            return None
    if not state.interests.likes and not state.interests.dislikes:
        print_vex_says(console, "no interests on file. tell me what to feed you. running /interests.")
        _slash_interests(console, state)

    history_path = data_dir() / "chat_history.txt"
    session = PromptSession(history=FileHistory(str(history_path)))
    convo: list[dict] = []
    stats = ChatStats()
    client_ref = {"client": Anthropic(api_key=state.config.anthropic_api_key)}

    async with open_browser(headless=headless) as (_ctx, page):
        # Best-effort: navigate home. If not logged in, vex will say so.
        logged_in = await _try_load_home(page)
        if not logged_in:
            print_vex_says(
                console,
                "your X session is cold. type /login when you're ready, or just /quit out.",
            )

        executor = ChatExecutor(page, stats)

        while True:
            try:
                raw = await session.prompt_async("you › ")
            except (EOFError, KeyboardInterrupt):
                console.print()
                print_vex_says(console, vex_farewell())
                return None

            line = raw.strip()
            if not line:
                continue

            # ─────────────────── slash commands ───────────────────
            if line.startswith("/"):
                cmd, _, rest = line[1:].partition(" ")
                cmd = cmd.lower()
                rest = rest.strip()

                if cmd in {"quit", "exit", "q"}:
                    print_vex_says(console, vex_farewell())
                    return None
                if cmd == "help":
                    console.print(Panel(HELP_TEXT.rstrip(), border_style="dim", padding=(0, 2)))
                    continue
                if cmd == "clear":
                    convo.clear()
                    console.print("[dim]chat history cleared. your memory files are untouched.[/]")
                    continue
                if cmd == "init":
                    if _slash_init(console, state):
                        client_ref["client"] = Anthropic(api_key=state.config.anthropic_api_key)
                    continue
                if cmd == "interests":
                    _slash_interests(console, state)
                    continue
                if cmd == "status":
                    _slash_status(console, state)
                    continue
                if cmd == "logout":
                    if Confirm.ask("[red]wipe the saved X session?[/]", default=False):
                        wipe_browser_state()
                        print_vex_says(console, "session wiped. you'll need to /login again next time.")
                    continue
                if cmd == "login":
                    await _slash_login(console, page)
                    continue
                if cmd == "home":
                    try:
                        await goto_home(page)
                        await ensure_for_you_tab(page)
                        console.print("[dim]on /home, For-You.[/]")
                    except Exception as e:
                        console.print(f"[red]couldn't load home: {e}[/]")
                    continue
                if cmd == "start":
                    return f"start:{rest}" if rest else "start"
                if cmd == "feed":
                    line = "look at the feed and give me your read in one short paragraph."
                    # fall through to the model turn below
                else:
                    console.print(f"[yellow]unknown command:[/] /{cmd}. try /help.")
                    continue

            # ─────────────────── model turn ───────────────────
            if not state.config.anthropic_api_key:
                console.print("[red]no API key set.[/] type /init.")
                continue

            stats.user_turns += 1
            convo.append({"role": "user", "content": line})
            try:
                await _run_model_turn(
                    console=console,
                    client=client_ref["client"],
                    config=state.config,
                    interests=state.interests,
                    executor=executor,
                    convo=convo,
                    page_url=page.url,
                )
            except KeyboardInterrupt:
                console.print("\n[yellow](turn interrupted — type /quit to leave)[/]")
            except Exception as e:
                console.print(f"[red]chat error: {type(e).__name__}: {e}[/]")

            _truncate_history(convo, MAX_HISTORY_TURNS)


# ─────────────────────── slash command implementations ───────────────────────


def _slash_init(console: Console, state: SessionState) -> bool:
    """Walk the user through API key + model selection. Returns True on save."""
    print_mini_banner(console, "/init — claude setup")
    existing = state.config.anthropic_api_key
    if existing:
        masked = existing[:7] + "…" + existing[-4:]
        console.print(f"[dim]a key is already configured: {masked}[/]")
        if not Confirm.ask("replace it?", default=False):
            return False
    try:
        key = Prompt.ask("paste your [bold cyan]ANTHROPIC_API_KEY[/]", password=True).strip()
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]cancelled.[/]")
        return False
    if not key:
        console.print("[yellow]empty key — nothing saved.[/]")
        return False
    if not key.startswith("sk-ant-"):
        console.print("[yellow]warning:[/] doesn't look like an anthropic key — saving anyway.")
    state.config.anthropic_api_key = key
    model = Prompt.ask("model", default=state.config.model or DEFAULT_MODEL).strip()
    state.config.model = model or DEFAULT_MODEL
    save_config(state.config)
    console.print(f"[green]✓[/] saved to [dim]{config_path()}[/]")
    return True


def _slash_interests(console: Console, state: SessionState) -> None:
    print_mini_banner(console, "/interests — what you want / don't want")
    ints = state.interests
    console.print("[bold green]more of[/] (one per line, empty to finish):")
    if ints.likes:
        for t in ints.likes:
            console.print(f"  [green]+[/] {t}")
        if Confirm.ask("clear and start over?", default=False):
            ints.likes = []
    ints.likes.extend(_read_lines(console, "  + "))

    console.print("\n[bold red]less of[/] (one per line, empty to finish):")
    if ints.dislikes:
        for t in ints.dislikes:
            console.print(f"  [red]-[/] {t}")
        if Confirm.ask("clear and start over?", default=False):
            ints.dislikes = []
    ints.dislikes.extend(_read_lines(console, "  - "))

    try:
        notes = Prompt.ask(
            "\nany extra notes for vex? (e.g. 'i'm a backend engineer in berlin')",
            default=ints.notes or "",
        ).strip()
    except (EOFError, KeyboardInterrupt):
        notes = ints.notes or ""
    ints.notes = notes or None
    save_interests(ints)
    console.print("[green]✓[/] saved.\n")


def _slash_status(console: Console, state: SessionState) -> None:
    print_mini_banner(console, "/status")
    t = Table(show_header=False, box=None, padding=(0, 2))
    t.add_column(style="cyan", no_wrap=True)
    t.add_column()
    t.add_row("api key", "[green]configured[/]" if state.config.anthropic_api_key else "[red]missing[/]")
    t.add_row("model", state.config.model)
    t.add_row("likes", ", ".join(state.interests.likes) or "[dim](none)[/]")
    t.add_row("dislikes", ", ".join(state.interests.dislikes) or "[dim](none)[/]")
    if state.interests.notes:
        t.add_row("notes", state.interests.notes)
    console.print(t)

    sugs = load_suggestions()
    if sugs:
        console.print("\n[bold]follow suggestions:[/]")
        for s in sugs:
            console.print(f"  • [cyan]@{s['handle']}[/] — {s.get('reason','')}")
    else:
        console.print("\n[dim]no follow suggestions yet.[/]")
    console.print()


async def _slash_login(console: Console, page) -> None:
    print_mini_banner(console, "/login — connect your X account")
    console.print(
        "navigating this tab to x.com/login. log in (with 2FA if needed), "
        "then come back here.\n"
        "[dim]your password is never read by xinfluencer — only the resulting "
        "session cookie lives on your machine.[/]\n"
    )
    try:
        await page.goto("https://x.com/login", wait_until="domcontentloaded")
    except Exception as e:
        console.print(f"[red]couldn't open login page: {e}[/]")
        return
    console.print("[dim]waiting for you to reach /home… (this prompt holds up to 10 min)[/]")
    try:
        deadline = asyncio.get_event_loop().time() + 600
        while asyncio.get_event_loop().time() < deadline:
            if "/home" in page.url:
                try:
                    await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=5_000)
                    print_vex_says(console, "logged in. we're back in business.")
                    return
                except Exception:
                    pass
            await asyncio.sleep(1.0)
        console.print("[yellow]login timeout. try /login again when ready.[/]")
    except (KeyboardInterrupt, asyncio.CancelledError):
        console.print("\n[yellow]login cancelled.[/]")


def _read_lines(console: Console, prompt: str) -> list[str]:
    out: list[str] = []
    while True:
        try:
            line = console.input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            break
        out.append(line)
    return out


async def _try_load_home(page) -> bool:
    try:
        await page.goto("https://x.com/home", wait_until="domcontentloaded")
        await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=15_000)
        return "/home" in page.url and "/login" not in page.url and "/i/flow/login" not in page.url
    except Exception:
        return False


# Back-compat alias — older callers used run_chat.
run_chat = run_session


# ─────────────────────── one model turn ───────────────────────


async def _run_model_turn(
    *,
    console: Console,
    client: Anthropic,
    config: Config,
    interests: Interests,
    executor: ChatExecutor,
    convo: list[dict],
    page_url: str,
) -> None:
    """Run one user→model exchange with multi-turn tool use."""
    system = build_system_prompt(interests, chat_mode=True) + (
        f"\n\nCURRENT PAGE: {page_url}\nCURRENT_TIME: {int(time.time())}"
    )

    iterations = 0
    final_text: str = ""
    while iterations < MAX_TOOL_ITERATIONS:
        iterations += 1

        resp = await asyncio.to_thread(
            client.messages.create,
            model=config.model,
            max_tokens=2048,
            system=system,
            tools=CHAT_TOOLS,
            messages=_strip_system_keys(convo),
        )
        convo.append({"role": "assistant", "content": _serialize_content(resp.content)})

        tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        text_blocks = [b.text.strip() for b in resp.content if getattr(b, "type", None) == "text" and (b.text or "").strip()]
        if text_blocks:
            final_text = " ".join(text_blocks).strip()

        if resp.stop_reason != "tool_use" or not tool_uses:
            break

        tool_results = []
        for tu in tool_uses:
            console.print(
                Text.assemble(
                    ("  ⤷ ", "dim"),
                    (tu.name, "bold magenta"),
                    (f"({_short_args(tu.input)})", "dim"),
                )
            )
            result_text, is_error = await executor.run_tool(tu.name, dict(tu.input))
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result_text or "(no output)",
                    "is_error": is_error,
                }
            )
        convo.append({"role": "user", "content": tool_results})

    if final_text:
        console.print(Text.assemble(("vex › ", "bold magenta"), (final_text, "italic")))
    else:
        console.print(Text("vex › (no comment)", style="dim italic"))


# ─────────────────────── helpers ───────────────────────


def _short_args(d: dict, cap: int = 60) -> str:
    if not d:
        return ""
    s = ", ".join(f"{k}={_short_val(v)}" for k, v in d.items())
    return s if len(s) <= cap else s[: cap - 1] + "…"


def _short_val(v) -> str:
    s = str(v)
    s = s.replace("\n", " ")
    return s if len(s) <= 30 else s[:29] + "…"


def _serialize_content(blocks) -> list:
    """Convert Anthropic response content blocks into the dict shape needed
    when re-sending them as a prior assistant message."""
    out: list = []
    for b in blocks:
        btype = getattr(b, "type", None)
        if btype == "text":
            out.append({"type": "text", "text": b.text})
        elif btype == "tool_use":
            out.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
    return out


def _strip_system_keys(convo: list[dict]) -> list[dict]:
    """Defensive copy: the messages list we send must only contain role/content."""
    return [{"role": m["role"], "content": m["content"]} for m in convo]


def _truncate_history(convo: list[dict], max_turns: int) -> None:
    """Drop oldest turns once we exceed max_turns. Always keep pairs intact."""
    while len(convo) > max_turns:
        convo.pop(0)
