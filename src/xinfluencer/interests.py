"""User interest model — what the agent should pull in / push out."""
from __future__ import annotations

from pydantic import BaseModel, Field

from xinfluencer.config import interests_path


class Interests(BaseModel):
    likes: list[str] = Field(default_factory=list)
    dislikes: list[str] = Field(default_factory=list)
    notes: str | None = None

    def to_prompt_block(self) -> str:
        lines: list[str] = []
        if self.likes:
            lines.append("MORE OF (the user wants their feed dominated by these topics):")
            for t in self.likes:
                lines.append(f"  - {t}")
        if self.dislikes:
            lines.append("")
            lines.append("LESS OF (the user wants these topics suppressed from their feed):")
            for t in self.dislikes:
                lines.append(f"  - {t}")
        if self.notes:
            lines.append("")
            lines.append(f"USER CONTEXT: {self.notes}")
        return "\n".join(lines) if lines else "(no interests configured)"


def load_interests() -> Interests | None:
    p = interests_path()
    if not p.exists():
        return None
    try:
        return Interests.model_validate_json(p.read_text())
    except Exception:
        return None


def save_interests(ints: Interests) -> None:
    interests_path().write_text(ints.model_dump_json(indent=2))
