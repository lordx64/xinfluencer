"""Vex's long-term, persistent, file-based memory.

Lives under ~/.xinfluencer/memory/. Exposed to Claude through the memory_*
tool family so Vex can survey what it knows, read specific files, and
update them — exactly like a person taking notes in a notebook between
sessions.

We deliberately do NOT use the beta Anthropic memory tool; our own
implementation keeps everything local, inspectable, and dependency-free.
"""
from __future__ import annotations

import re
from pathlib import Path

from xinfluencer.config import data_dir

_MAX_INDEX_CHARS = 8_000   # cap MEMORY.md inlined into the system prompt
_MAX_READ_CHARS = 16_000   # cap any single file Vex reads back
_MAX_WRITE_CHARS = 32_000  # cap any single write to keep memory bounded

# Name allow-list: starts with a letter/number, then letters/numbers/_/-,
# ends with .md or .txt. Prevents path traversal and weird files.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(md|txt)$")


def memory_dir() -> Path:
    p = data_dir() / "memory"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _safe(name: str) -> Path:
    if not _NAME_RE.match(name or ""):
        raise ValueError(
            f"invalid memory filename {name!r} — must match [A-Za-z0-9][A-Za-z0-9_-]*.{{md,txt}}"
        )
    return memory_dir() / name


def list_files() -> list[str]:
    """Names of all memory files, sorted."""
    return sorted(p.name for p in memory_dir().iterdir() if p.is_file())


def read_file(name: str) -> str:
    p = _safe(name)
    if not p.exists():
        raise FileNotFoundError(f"no memory file named {name!r}")
    content = p.read_text(encoding="utf-8", errors="replace")
    if len(content) > _MAX_READ_CHARS:
        content = content[:_MAX_READ_CHARS] + f"\n\n[...truncated, full length {len(content)} chars]"
    return content


def write_file(name: str, content: str) -> int:
    p = _safe(name)
    if len(content) > _MAX_WRITE_CHARS:
        raise ValueError(f"content too large ({len(content)} > {_MAX_WRITE_CHARS} chars)")
    p.write_text(content, encoding="utf-8")
    return len(content)


def append_file(name: str, content: str) -> int:
    p = _safe(name)
    existing = p.read_text(encoding="utf-8") if p.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    full = existing + content
    if len(full) > _MAX_WRITE_CHARS:
        raise ValueError(
            f"appended file too large ({len(full)} > {_MAX_WRITE_CHARS} chars) — consider rotating"
        )
    p.write_text(full, encoding="utf-8")
    return len(full)


def load_index() -> str:
    """Return MEMORY.md contents (capped) for inlining into the system prompt."""
    p = memory_dir() / "MEMORY.md"
    if not p.exists():
        return ""
    content = p.read_text(encoding="utf-8", errors="replace")
    if len(content) > _MAX_INDEX_CHARS:
        content = content[:_MAX_INDEX_CHARS] + "\n\n[...truncated]"
    return content


def dispatch(name: str, args: dict) -> tuple[str, bool]:
    """Run one memory_* tool call. Returns (text_for_claude, is_error)."""
    try:
        if name == "memory_list":
            files = list_files()
            return ("(empty — no memory files yet)" if not files else "\n".join(files), False)
        if name == "memory_read":
            return (read_file(str(args.get("name", ""))), False)
        if name == "memory_write":
            n = write_file(str(args.get("name", "")), str(args.get("content", "")))
            return (f"ok — wrote {n} chars to {args.get('name')}", False)
        if name == "memory_append":
            n = append_file(str(args.get("name", "")), str(args.get("content", "")))
            return (f"ok — appended; file is now {n} chars", False)
        return (f"unknown memory tool: {name}", True)
    except FileNotFoundError as e:
        return (f"error: {e}", True)
    except ValueError as e:
        return (f"error: {e}", True)
    except Exception as e:
        return (f"unexpected error: {type(e).__name__}: {e}", True)
