"""Anthropic tool-use definitions for the agent."""
from __future__ import annotations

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
