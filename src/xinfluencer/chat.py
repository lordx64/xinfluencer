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
import os
import re
import time
from dataclasses import dataclass, field

from anthropic import AsyncAnthropic
from playwright.async_api import Page
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import FileHistory
from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from xinfluencer import memory as vmem
from xinfluencer.browser import BrowserBusy, open_browser, wipe_browser_state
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

# Typewriter speed for streamed text output. Smaller = faster.
# 0 disables the per-character delay (still streams in chunks).
TYPING_MS = max(0, int(os.environ.get("XINFLUENCER_TYPING_MS", "8")))

# Extended-thinking budget in tokens. 0 disables thinking.
THINKING_BUDGET = max(0, int(os.environ.get("XINFLUENCER_THINKING_TOKENS", "1500")))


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
    """Runs tools against the live browser page on behalf of Vex.

    When an autonomous task is running in the background, both that task and
    this executor share the same Playwright page. The lock ensures only one
    of them touches the DOM at a time.
    """

    def __init__(self, page: Page, stats: ChatStats, browser_lock: asyncio.Lock):
        self.page = page
        self.stats = stats
        self.browser_lock = browser_lock
        self._current_snaps: list[TweetSnapshot] = []

    async def run_tool(self, name: str, args: dict) -> tuple[str, bool]:
        # Memory tools touch no browser state → never wait on the lock.
        if name.startswith("memory_"):
            self.stats.memory_ops += 1
            return vmem.dispatch(name, args)
        async with self.browser_lock:
            return await self._run_browser_tool(name, args)

    async def _run_browser_tool(self, name: str, args: dict) -> tuple[str, bool]:
        try:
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


# ─────────────────────── slash command catalog (single source of truth) ───────────────────────

SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/help",       "show available commands"),
    ("/init",       "configure your claude api key"),
    ("/models",     "list available claude models and pick one"),
    ("/login",      "open the X login page in this browser tab"),
    ("/logout",     "wipe the saved X session"),
    ("/interests",  "edit what you want more of / less of"),
    ("/feed",       "shortcut: 'look at the feed and tell me what you see'"),
    ("/home",       "navigate to the For-You home feed"),
    ("/status",     "show config + suggestion list + autonomous state"),
    ("/start",      "start autonomous re-training in the background (optional: /start 4h)"),
    ("/stop",       "stop the running autonomous task"),
    ("/clear",      "wipe chat history (memory files are preserved)"),
    ("/quit",       "leave the session"),
    ("/exit",       "leave the session"),
]


class SlashCompleter(Completer):
    """Pops up the slash-command menu as soon as the user types `/`.

    Behaviour:
      • Inactive when input doesn't start with `/`.
      • As the user types `/in`, the menu narrows to commands prefixed with `/in`.
      • Each entry shows the command itself and a short description in
        prompt_toolkit's display_meta column. Arrow keys / page-up / page-down
        navigate; Tab or Enter inserts.
    """

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        # Only complete the slash-command token, not subsequent arguments.
        head = text.split(" ", 1)[0]
        for cmd, desc in SLASH_COMMANDS:
            if cmd.startswith(head):
                yield Completion(
                    cmd,
                    start_position=-len(head),
                    display=cmd,
                    display_meta=desc,
                )


HELP_TEXT = """\
slash commands — type these any time:

  setup
    /init           configure your claude api key
    /models         list available claude models and pick one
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

env knobs:
  XINFLUENCER_TYPING_MS=8       per-char delay on streamed text (0 disables)
  XINFLUENCER_THINKING_TOKENS=1500   extended-thinking budget (0 disables)
  XINFLUENCER_MODEL=...         override the configured model for this run

otherwise: just type. vex is listening — and has tools to act on your feed.
"""


@dataclass
class SessionState:
    """Mutable per-session config that slash commands can rewrite."""
    config: Config
    interests: Interests


@dataclass
class AutoTask:
    """Tracks an in-flight autonomous run that's living alongside chat."""
    task: asyncio.Task
    agent: object  # XInfluencerAgent — kept untyped to avoid an import cycle
    deadline_ts: float | None
    started_ts: float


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
    session = PromptSession(
        history=FileHistory(str(history_path)),
        completer=SlashCompleter(),
        complete_while_typing=True,
        reserve_space_for_menu=8,
    )
    convo: list[dict] = []
    stats = ChatStats()
    client_ref = {"client": AsyncAnthropic(api_key=state.config.anthropic_api_key)}
    # Shared lock between chat tool execution and any background autonomous task.
    browser_lock = asyncio.Lock()
    auto_ref: dict[str, AutoTask | None] = {"task": None}

    try:
      async with open_browser(headless=headless) as (_ctx, page):
        # Best-effort: navigate home. If not logged in, vex will say so.
        logged_in = await _try_load_home(page)
        if not logged_in:
            print_vex_says(
                console,
                "your X session is cold. type /login when you're ready, or just /quit out.",
            )

        executor = ChatExecutor(page, stats, browser_lock)

        while True:
            try:
                # patch_stdout lets background autonomous prints appear above
                # the prompt without trampling whatever the user is typing.
                with patch_stdout(raw=True):
                    raw = await session.prompt_async("you › ")
            except (EOFError, KeyboardInterrupt):
                console.print()
                await _stop_autonomous(console, auto_ref)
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
                    await _stop_autonomous(console, auto_ref)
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
                        client_ref["client"] = AsyncAnthropic(api_key=state.config.anthropic_api_key)
                    continue
                if cmd == "models":
                    await _slash_models(console, state, client_ref["client"])
                    continue
                if cmd == "interests":
                    _slash_interests(console, state)
                    continue
                if cmd == "status":
                    _slash_status(console, state, auto_ref["task"])
                    continue
                if cmd == "stop":
                    await _stop_autonomous(console, auto_ref)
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
                    await _start_autonomous(
                        console=console,
                        state=state,
                        page=page,
                        browser_lock=browser_lock,
                        auto_ref=auto_ref,
                        raw_duration=rest,
                    )
                    continue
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
    except BrowserBusy as e:
        print_vex_says(console, f"can't open the browser — {e}")
        return None


# ─────────────────────── slash command implementations ───────────────────────


def _slash_init(console: Console, state: SessionState) -> bool:
    """One-question setup: paste API key, done. Model uses the default —
    override with the XINFLUENCER_MODEL env var or by editing config.json."""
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
    # Always normalize the model — guards against a previous bad save like "no".
    if not state.config.model or not state.config.model.startswith("claude-"):
        state.config.model = DEFAULT_MODEL
    save_config(state.config)
    console.print(f"[green]✓[/] saved to [dim]{config_path()}[/]")
    console.print(
        f"[dim]model: {state.config.model}  "
        f"(override with XINFLUENCER_MODEL env var)[/]"
    )
    return True


def _slash_interests(console: Console, state: SessionState) -> None:
    """One-line, comma-separated setup. Press Enter to keep current values."""
    print_mini_banner(console, "/interests — what you want / don't want")
    ints = state.interests

    console.print("[bold green]MORE of[/] — topics you want your feed dominated by")
    if ints.likes:
        console.print(f"  [dim]current:[/] {', '.join(ints.likes)}")
    console.print("  [dim]comma-separated, e.g. 'ai research, rust, mech interp'. enter to keep current.[/]")
    try:
        raw = console.input("  > ").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]cancelled.[/]")
        return
    if raw:
        ints.likes = _parse_csv(raw)

    console.print("\n[bold red]LESS of[/] — topics you want suppressed")
    if ints.dislikes:
        console.print(f"  [dim]current:[/] {', '.join(ints.dislikes)}")
    console.print("  [dim]comma-separated, e.g. 'crypto, politics, street fights'. enter to keep current.[/]")
    try:
        raw = console.input("  > ").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]cancelled.[/]")
        return
    if raw:
        ints.dislikes = _parse_csv(raw)

    console.print("\n[bold cyan]notes[/] — anything else vex should know about you?")
    if ints.notes:
        console.print(f"  [dim]current:[/] {ints.notes}")
    console.print("  [dim]one line, e.g. 'backend engineer in berlin'. enter to skip.[/]")
    try:
        raw = console.input("  > ").strip()
    except (EOFError, KeyboardInterrupt):
        raw = ""
    if raw:
        ints.notes = raw

    save_interests(ints)
    console.print(
        f"\n[green]✓[/] saved. "
        f"likes={len(ints.likes)} dislikes={len(ints.dislikes)} "
        f"notes={'yes' if ints.notes else 'no'}\n"
    )


async def _slash_models(console: Console, state: SessionState, client: AsyncAnthropic) -> None:
    """List available Claude models from the API and let the user pick one."""
    print_mini_banner(console, "/models — pick a claude model")
    if not state.config.anthropic_api_key:
        console.print("[red]no api key set — run /init first.[/]")
        return

    console.print("[dim]fetching models…[/]")
    try:
        page = await client.models.list(limit=50)
        items = list(page.data or [])
    except Exception as e:
        console.print(f"[red]couldn't fetch models: {e}[/]")
        console.print("[dim]you can still set the model by hand via the XINFLUENCER_MODEL env var.[/]")
        return

    claude_only = [m for m in items if str(getattr(m, "id", "")).startswith("claude-")]
    # Newest first when the API gives us a created_at; otherwise keep API order.
    claude_only.sort(
        key=lambda m: str(getattr(m, "created_at", "") or ""),
        reverse=True,
    )

    if not claude_only:
        console.print("[yellow]no claude models returned for this api key.[/]")
        return

    table = Table(show_header=True, header_style="bold magenta", box=None, padding=(0, 2))
    table.add_column("#", style="cyan", no_wrap=True)
    table.add_column("model id")
    table.add_column("display name", style="dim")
    table.add_column("", no_wrap=True)
    for i, m in enumerate(claude_only, 1):
        mid = str(getattr(m, "id", ""))
        disp = str(getattr(m, "display_name", "") or "")
        current = "[green]← current[/]" if mid == state.config.model else ""
        table.add_row(str(i), mid, disp, current)
    console.print(table)

    try:
        choice = console.input("\npick a number (enter to keep current): ").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]cancelled.[/]")
        return
    if not choice:
        return
    try:
        idx = int(choice) - 1
        if not (0 <= idx < len(claude_only)):
            raise ValueError
    except ValueError:
        console.print(f"[red]not a valid choice: {choice!r}[/]")
        return

    state.config.model = str(getattr(claude_only[idx], "id", "")) or state.config.model
    save_config(state.config)
    console.print(f"[green]✓[/] now using [bold]{state.config.model}[/]\n")


def _parse_csv(raw: str) -> list[str]:
    """Split a comma-separated list, drop empties, dedupe (preserving order)."""
    seen: set[str] = set()
    out: list[str] = []
    for t in raw.split(","):
        t = t.strip()
        key = t.lower()
        if t and key not in seen:
            seen.add(key)
            out.append(t)
    return out


def _slash_status(console: Console, state: SessionState, auto: AutoTask | None) -> None:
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

    if auto and not auto.task.done():
        ag = auto.agent
        elapsed = int(time.time() - auto.started_ts)
        remaining = "∞" if auto.deadline_ts is None else max(0, int(auto.deadline_ts - time.time()))
        t.add_row(
            "[bold magenta]autonomous[/]",
            f"[green]running[/]  elapsed {elapsed}s  remaining {remaining}s  "
            f"batches={ag.stats.batches} likes={ag.stats.likes} "
            f"ni={ag.stats.not_interested} searches={ag.stats.searches}",
        )
    else:
        t.add_row("autonomous", "[dim]idle — type /start to launch[/]")
    console.print(t)

    sugs = load_suggestions()
    if sugs:
        console.print("\n[bold]follow suggestions:[/]")
        for s in sugs:
            console.print(f"  • [cyan]@{s['handle']}[/] — {s.get('reason','')}")
    else:
        console.print("\n[dim]no follow suggestions yet.[/]")
    console.print()


async def _start_autonomous(
    *,
    console: Console,
    state: SessionState,
    page: Page,
    browser_lock: asyncio.Lock,
    auto_ref: dict[str, AutoTask | None],
    raw_duration: str,
) -> None:
    """Spawn the XInfluencerAgent as a background task so chat stays interactive."""
    from xinfluencer.agent import XInfluencerAgent
    from xinfluencer.interactive import parse_duration

    existing = auto_ref.get("task")
    if existing and not existing.task.done():
        console.print("[yellow]autonomous already running.[/] type /stop to cancel it first.")
        return

    if not state.config.anthropic_api_key:
        console.print("[red]no api key set — /init first.[/]")
        return
    if not (state.interests.likes or state.interests.dislikes):
        console.print("[red]no interests set — /interests first.[/]")
        return

    # Parse duration, prompt if not provided.
    if not raw_duration:
        try:
            raw_duration = console.input("duration (e.g. 30m, 4h, infinite): ").strip() or "2h"
        except (EOFError, KeyboardInterrupt):
            console.print("[yellow]start cancelled.[/]")
            return
    try:
        duration_s = parse_duration(raw_duration)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        return

    deadline = (time.time() + duration_s) if duration_s is not None else None

    async def observer(line: str) -> None:
        console.print(f"[dim cyan][auto][/] {line}")

    agent = XInfluencerAgent(
        config=state.config,
        interests=state.interests,
        page=page,
        browser_lock=browser_lock,
        observer=observer,
    )

    async def runner() -> None:
        try:
            await agent.run(deadline_ts=deadline)
        except asyncio.CancelledError:
            return
        except Exception as e:
            console.print(f"[red][auto] crashed: {type(e).__name__}: {e}[/]")
        finally:
            console.print("[dim cyan][auto] done.[/]")

    task = asyncio.create_task(runner(), name="xinfluencer-autonomous")
    auto_ref["task"] = AutoTask(task=task, agent=agent, deadline_ts=deadline, started_ts=time.time())
    pretty = "infinite" if duration_s is None else f"{duration_s // 60}m" if duration_s < 3600 else f"{duration_s / 3600:.1f}h"
    console.print(
        f"[bold magenta]vex ›[/] autopilot engaged for [bold]{pretty}[/]. "
        f"chat with me anytime — /stop to bail out early."
    )


async def _stop_autonomous(console: Console, auto_ref: dict[str, AutoTask | None]) -> None:
    auto = auto_ref.get("task")
    if not auto or auto.task.done():
        if auto_ref.get("task"):
            console.print("[dim]autonomous already finished.[/]")
        else:
            console.print("[dim]nothing to stop.[/]")
        auto_ref["task"] = None
        return
    auto.task.cancel()
    try:
        await auto.task
    except (asyncio.CancelledError, Exception):
        pass
    auto_ref["task"] = None
    console.print("[bold magenta]vex ›[/] autopilot stopped.")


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


async def _try_load_home(page) -> bool:
    try:
        await page.goto("https://x.com/home", wait_until="domcontentloaded")
        await page.wait_for_selector('[data-testid="primaryColumn"]', timeout=15_000)
        return "/home" in page.url and "/login" not in page.url and "/i/flow/login" not in page.url
    except Exception:
        return False


# Back-compat alias — older callers used run_chat.
run_chat = run_session


# ─────────────────────── one model turn (streaming) ───────────────────────


async def _run_model_turn(
    *,
    console: Console,
    client: AsyncAnthropic,
    config: Config,
    interests: Interests,
    executor: ChatExecutor,
    convo: list[dict],
    page_url: str,
) -> None:
    """Run one user→model exchange with multi-turn tool use, streamed.

    Renders incrementally:
      • dim italic "⌬ thinking" stream as Claude reasons (if model supports it)
      • bold magenta "vex › " prefix, then italic typewritten text as it's generated
      • dim "⤷ tool_name" the moment a tool call begins; arguments + result
        after the streamed message completes and we actually execute the tool
    """
    system = build_system_prompt(interests, chat_mode=True) + (
        f"\n\nCURRENT PAGE: {page_url}\nCURRENT_TIME: {int(time.time())}"
    )

    iterations = 0
    while iterations < MAX_TOOL_ITERATIONS:
        iterations += 1

        try:
            msg = await _stream_response(
                console=console,
                client=client,
                model=config.model,
                system=system,
                messages=_strip_system_keys(convo),
            )
        except Exception as e:
            console.print(f"[red]stream error: {type(e).__name__}: {e}[/]")
            return

        convo.append({"role": "assistant", "content": _serialize_content(msg.content)})

        tool_uses = [b for b in msg.content if getattr(b, "type", None) == "tool_use"]
        if msg.stop_reason != "tool_use" or not tool_uses:
            return

        tool_results = []
        for tu in tool_uses:
            console.print(
                Text.assemble(
                    ("    args: ", "dim"),
                    (_short_args(tu.input), "dim cyan"),
                )
            )
            result_text, is_error = await executor.run_tool(tu.name, dict(tu.input))
            marker = ("✗", "bold red") if is_error else ("✓", "bold green")
            console.print(
                Text.assemble(
                    ("    ", ""),
                    marker,
                    (" ", ""),
                    (_one_line(result_text), "dim"),
                )
            )
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result_text or "(no output)",
                    "is_error": is_error,
                }
            )
        convo.append({"role": "user", "content": tool_results})


# ─────────────────────── streaming + typewriter ───────────────────────


async def _stream_response(
    *,
    console: Console,
    client: AsyncAnthropic,
    model: str,
    system: str,
    messages: list[dict],
):
    """Stream a single Claude response, rendering each block live. Returns
    the fully-assembled message (with all tool_use inputs filled in)."""
    kwargs = dict(
        model=model,
        max_tokens=4096,
        system=system,
        tools=CHAT_TOOLS,
        messages=messages,
    )
    # Extended thinking — model may not support it; we'll fall back if so.
    if THINKING_BUDGET > 0:
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": THINKING_BUDGET}
        kwargs["temperature"] = 1.0  # required when thinking is enabled
        kwargs["max_tokens"] = max(kwargs["max_tokens"], THINKING_BUDGET + 1024)

    printed_vex_prefix = False
    in_thinking = False
    last_was_block = False  # whether we just finished a block (need newline)

    async def _stream(stream_kwargs):
        nonlocal printed_vex_prefix, in_thinking, last_was_block
        async with client.messages.stream(**stream_kwargs) as stream:
            async for event in stream:
                etype = getattr(event, "type", None)

                if etype == "content_block_start":
                    block = event.content_block
                    btype = getattr(block, "type", None)
                    if last_was_block:
                        console.print()  # separate from prior block
                        last_was_block = False
                    if btype == "thinking":
                        console.print(Text("  ⌬ thinking  ", style="dim italic"), end="")
                        in_thinking = True
                    elif btype == "text":
                        in_thinking = False
                        if not printed_vex_prefix:
                            console.print(Text("vex › ", style="bold magenta"), end="")
                            printed_vex_prefix = True
                    elif btype == "tool_use":
                        in_thinking = False
                        console.print(
                            Text.assemble(
                                ("  ⤷ ", "dim"),
                                (block.name, "bold cyan"),
                            ),
                            end="",
                        )

                elif etype == "content_block_delta":
                    delta = event.delta
                    dtype = getattr(delta, "type", None)
                    if dtype == "thinking_delta":
                        # Show thinking without per-char delay (often long).
                        _raw_out(console, delta.thinking, style="dim italic")
                    elif dtype == "text_delta":
                        await _typewriter(console, delta.text, style="italic magenta")
                    # input_json_delta handled by stream snapshot; we'll
                    # read the final input from get_final_message().

                elif etype == "content_block_stop":
                    last_was_block = True
                    if in_thinking:
                        in_thinking = False

            return await stream.get_final_message()

    try:
        msg = await _stream(kwargs)
    except Exception as e:
        # Most likely: model doesn't support thinking. Retry once without it.
        if "thinking" in str(e).lower() or "temperature" in str(e).lower():
            kwargs.pop("thinking", None)
            kwargs.pop("temperature", None)
            msg = await _stream(kwargs)
        else:
            raise

    # Final newline to separate from the next prompt.
    if printed_vex_prefix or last_was_block:
        console.print()
    return msg


def _raw_out(console: Console, text: str, *, style: str = "") -> None:
    """Print without highlighting / line-end markup. Used for streamed chunks."""
    if not text:
        return
    console.out(text, style=style, highlight=False, end="")


async def _typewriter(console: Console, text: str, *, style: str = "") -> None:
    """Print `text` character-by-character with a small async sleep between
    characters. Whitespace doesn't sleep. Long chunks (>80 chars) use a
    halved delay so multi-paragraph responses don't drag."""
    if not text:
        return
    if TYPING_MS <= 0:
        _raw_out(console, text, style=style)
        return
    delay = TYPING_MS / 1000.0
    if len(text) > 80:
        delay = max(delay / 2, 0.001)
    for ch in text:
        console.out(ch, style=style, highlight=False, end="")
        if ch not in (" ", "\n", "\t"):
            await asyncio.sleep(delay)


def _one_line(s: str, cap: int = 160) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= cap else s[: cap - 1] + "…"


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
    when re-sending them as a prior assistant message.

    When extended thinking is enabled and the response is followed by a
    tool_result (multi-turn tool use), thinking blocks must be passed back
    verbatim — signature included — or the API rejects the request. So we
    preserve them here."""
    out: list = []
    for b in blocks:
        btype = getattr(b, "type", None)
        if btype == "text":
            out.append({"type": "text", "text": b.text})
        elif btype == "tool_use":
            out.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
        elif btype == "thinking":
            entry = {"type": "thinking", "thinking": getattr(b, "thinking", "")}
            sig = getattr(b, "signature", None)
            if sig:
                entry["signature"] = sig
            out.append(entry)
        elif btype == "redacted_thinking":
            out.append({"type": "redacted_thinking", "data": getattr(b, "data", "")})
    return out


def _strip_system_keys(convo: list[dict]) -> list[dict]:
    """Defensive copy: the messages list we send must only contain role/content."""
    return [{"role": m["role"], "content": m["content"]} for m in convo]


def _truncate_history(convo: list[dict], max_turns: int) -> None:
    """Drop oldest turns once we exceed max_turns. Always keep pairs intact."""
    while len(convo) > max_turns:
        convo.pop(0)
