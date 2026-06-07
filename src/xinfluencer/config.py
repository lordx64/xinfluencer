"""Config + state storage. Everything lives under ~/.xinfluencer/."""
from __future__ import annotations

import json
import os
from pathlib import Path

from platformdirs import user_data_dir
from pydantic import BaseModel, Field

DEFAULT_MODEL = "claude-sonnet-4-6"


def data_dir() -> Path:
    """Where xinfluencer keeps its files. Override with XINFLUENCER_HOME."""
    override = os.environ.get("XINFLUENCER_HOME")
    if override:
        p = Path(override).expanduser()
    else:
        # platformdirs gives ~/Library/Application Support/xinfluencer on macOS,
        # ~/.local/share/xinfluencer on Linux. We pin to ~/.xinfluencer for predictability.
        p = Path.home() / ".xinfluencer"
        _ = user_data_dir  # imported for future cross-platform path use
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "config.json"


def interests_path() -> Path:
    return data_dir() / "interests.json"


def suggestions_path() -> Path:
    return data_dir() / "follow_suggestions.json"


def browser_data_dir() -> Path:
    p = data_dir() / "browser_data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def session_log_dir() -> Path:
    p = data_dir() / "session_logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


class Config(BaseModel):
    anthropic_api_key: str = ""
    model: str = DEFAULT_MODEL


def load_config() -> Config | None:
    # .env takes priority for the API key if present in the working dir
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    env_model = os.environ.get("XINFLUENCER_MODEL")

    path = config_path()
    cfg: Config | None = None
    if path.exists():
        try:
            cfg = Config.model_validate_json(path.read_text())
        except Exception:
            cfg = None

    if env_key or env_model:
        cfg = cfg or Config()
        if env_key:
            cfg.anthropic_api_key = env_key
        if env_model:
            cfg.model = env_model

    # Defensive: a previous bad save (or a typo at the model prompt) could
    # have written something like "no" here. Fall back to the default if it
    # doesn't look like a Claude model id.
    if cfg and (not cfg.model or not cfg.model.startswith("claude-")):
        cfg.model = DEFAULT_MODEL
    return cfg


def save_config(cfg: Config) -> None:
    path = config_path()
    path.write_text(cfg.model_dump_json(indent=2))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_suggestions() -> list[dict]:
    p = suggestions_path()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text())
    except Exception:
        return []


def add_suggestion(handle: str, reason: str) -> None:
    handle = handle.lstrip("@").strip()
    if not handle:
        return
    items = load_suggestions()
    if any(s.get("handle", "").lower() == handle.lower() for s in items):
        return
    items.append({"handle": handle, "reason": reason})
    suggestions_path().write_text(json.dumps(items, indent=2))


def clear_suggestions() -> None:
    suggestions_path().write_text("[]")
