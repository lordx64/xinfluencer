"""Anthropic tool-use definitions for the agent."""
from __future__ import annotations

# ───────────── memory tools (shared by autonomous + chat modes) ─────────────

MEMORY_TOOLS = [
    {
        "name": "memory_list",
        "description": (
            "List the filenames in your persistent memory directory. Memory "
            "survives across sessions. Call this once near the start of a "
            "session to see what you already know."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "memory_read",
        "description": (
            "Read the full contents of one memory file by name "
            "(e.g. 'MEMORY.md', 'accounts_seen.md'). The file must already exist."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Filename, e.g. 'playbook.md'. Must end in .md or .txt.",
                }
            },
            "required": ["name"],
        },
    },
    {
        "name": "memory_write",
        "description": (
            "Overwrite a memory file with new content. Creates the file if "
            "missing. Use this to keep an up-to-date MEMORY.md index or to "
            "rewrite a file whose structure changed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["name", "content"],
        },
    },
    {
        "name": "memory_append",
        "description": (
            "Append a line or paragraph to an existing memory file. Creates "
            "the file if missing. Best for running logs like accounts_seen.md "
            "or topic_log.md where you only ever add entries."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["name", "content"],
        },
    },
]


TOOLS = [
    {
        "name": "like_tweet",
        "description": (
            "Like a tweet. Send a STRONG POSITIVE signal to the recommendation "
            "algorithm. Use only when the tweet clearly aligns with the user's "
            "stated interests. Liking is public and permanent — be deliberate."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tweet_index": {
                    "type": "integer",
                    "description": "The tweet_index from the current batch.",
                },
                "reason": {
                    "type": "string",
                    "description": "Short concrete reason citing which interest it matches.",
                },
            },
            "required": ["tweet_index", "reason"],
        },
    },
    {
        "name": "not_interested",
        "description": (
            "Click 'Not interested in this post' on a tweet. Sends a STRONG "
            "NEGATIVE signal — the algorithm will deprioritize similar content. "
            "Private to the user; the author is not notified. Use for tweets "
            "matching the user's DISLIKES, irrelevant ads, scams, rage-bait, "
            "or gore."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tweet_index": {"type": "integer"},
                "reason": {
                    "type": "string",
                    "description": "Short reason citing which dislike or noise category triggered this.",
                },
            },
            "required": ["tweet_index", "reason"],
        },
    },
    {
        "name": "suggest_follow",
        "description": (
            "Save an account as a follow suggestion for the user to review later. "
            "The agent itself NEVER follows anyone. Use sparingly — only for "
            "accounts that consistently produce content aligned with the user's "
            "interests, where the handle is clearly visible in the current batch."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "handle": {
                    "type": "string",
                    "description": "The @handle without the leading '@'.",
                },
                "reason": {
                    "type": "string",
                    "description": "One sentence on why this account is worth following.",
                },
            },
            "required": ["handle", "reason"],
        },
    },
    {
        "name": "pivot_search",
        "description": (
            "Instead of scrolling the For-You feed, navigate to a Latest search "
            "results page for the given query. Use when the feed is polluted "
            "and you need to proactively engage with desired content. Prefer "
            "specific phrases over generic single words. Use AT MOST ONCE per "
            "batch and not every batch."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to run.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why this query helps retrain the algorithm.",
                },
            },
            "required": ["query", "reason"],
        },
    },
]

# Autonomous mode = action tools + memory tools.
AUTONOMOUS_TOOLS = TOOLS + MEMORY_TOOLS


# ───────────── chat-only navigation/inspection tools ─────────────

CHAT_EXTRA_TOOLS = [
    {
        "name": "read_feed",
        "description": (
            "Return the tweets currently visible on the page. Use this before "
            "acting on the feed when the boss asks you to look at, summarize, "
            "or react to what's on screen."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "scroll",
        "description": "Scroll the page down by N viewport heights (default 1).",
        "input_schema": {
            "type": "object",
            "properties": {
                "screens": {
                    "type": "number",
                    "description": "Number of viewport heights to scroll. Defaults to 1.",
                }
            },
        },
    },
    {
        "name": "goto_home",
        "description": "Navigate to the X For-You home feed (https://x.com/home).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "goto_profile",
        "description": (
            "Navigate to a user's profile page. Pass the handle without the "
            "leading '@'. Useful when the boss wants to inspect what an "
            "account posts before suggesting they follow."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"handle": {"type": "string"}},
            "required": ["handle"],
        },
    },
]

CHAT_TOOLS = TOOLS + CHAT_EXTRA_TOOLS + MEMORY_TOOLS
