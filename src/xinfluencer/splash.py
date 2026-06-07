from __future__ import annotations

import random

from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from xinfluencer import __version__

_BANNER = r"""
                ___   _        __  _
__  __ ()  _ \\___| | _ \_  / / _| |_  _  ___ _ __    __ ___  _ __
\ \/ /| || ' \ |  _|| |_| | || | |  _|| ' \| || |/ -_) '_ \ / _/ -_)| '__|
 >  < |_||_||_||_|  |____/|_||_|_|_|  |_||_|\_,_|\___|_||_|\__\___||_|
/_/\_\
"""

_BANNER_SAFE = r"""
                  _        __ _
 __  __(_)_ _  __| |_   __/ _| |_  _ ___ _ _   __ ___ _ _
 \ \/ /| | ' \(_-< |  / _| _| | || / -_) ' \ / _/ -_) '_|
 /_/\_\|_|_||_/__/_|  \__|_| |_|\_,_\___|_||_|\__\___|_|
"""

_TAGLINES = [
    "vex is doomscrolling so you don't have to",
    "the algorithm works for you now",
    "evict the brain rot, install the signal",
    "your feed, your terms",
    "every scroll is a vote",
    "vex never sleeps. your feed reaps.",
    "re-program the for-you page",
]

# Vex's greeting quips. Picked at random when a session boots — keeps the
# product feeling alive across screenshots.
VEX_GREETINGS = [
    "vex online. let's see what trash we're cleaning today.",
    "boot complete. boss, your timeline owes me hazard pay.",
    "back in the trenches. point me at the feed.",
    "alright. show me what the algorithm thinks you are.",
    "vex reporting. we doing this the easy way or the long way?",
    "another day, another doomscroll. for you, not for me.",
]

VEX_FAREWELLS = [
    "out. your feed is measurably less feral now. you're welcome.",
    "session closed. tomorrow we go again.",
    "logging off. the algorithm has notes. so do i.",
    "shift over. take care of the suggestions list — i did the hard part.",
    "done. don't undo my work by watching one more fight video.",
]

VEX_DRY_RUN_NOTE = "dry-run mode: i'll narrate the carnage, won't click a thing."


def print_splash(console: Console | None = None) -> None:
    """Print the ASCII splash banner."""
    console = console or Console()
    banner_text = Text(_BANNER_SAFE, style="bold magenta")
    tagline = random.choice(_TAGLINES)
    subtitle = Text.assemble(
        ("xinfluencer ", "bold white"),
        (f"v{__version__}", "dim white"),
        ("  •  ", "dim"),
        ("powered by ", "dim"),
        ("vex", "bold magenta"),
        ("  •  ", "dim"),
        (tagline, "italic cyan"),
    )
    panel = Panel(
        Align.center(Text("\n").join([banner_text, Text(""), subtitle])),
        border_style="magenta",
        padding=(1, 4),
    )
    console.print(panel)


def vex_greeting() -> str:
    return random.choice(VEX_GREETINGS)


def vex_farewell() -> str:
    return random.choice(VEX_FAREWELLS)


def print_vex_says(console: Console, line: str) -> None:
    """Print a one-liner styled as Vex speaking."""
    console.print(Text.assemble(("vex › ", "bold magenta"), (line, "italic")))


def print_mini_banner(console: Console, message: str) -> None:
    """A small banner used between phases of the CLI."""
    console.rule(f"[bold magenta]{message}[/]", style="magenta")
