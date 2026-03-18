from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from bincode.config import config_dir


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionStep(BaseModel):
    index: int
    action: str
    detail: str
    observation: str
    meta: dict[str, Any] | None = None


class SessionTurn(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    task: str
    result: str
    steps: list[SessionStep] = Field(default_factory=list)


class AgentSession(BaseModel):
    session_id: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    provider: str | None = None
    model: str | None = None
    project_dir: str | None = None
    max_steps: int = 12
    auto_web_search: bool = True
    show_intermediate_steps: bool = False
    show_diff_preview: bool = True
    chat_stream: bool = True
    code_stream: bool = False
    reasoning_effort: str | None = None
    reasoning_summary: str | None = None
    turns: list[SessionTurn] = Field(default_factory=list)


class SessionStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (config_dir() / "sessions")
        self.root.mkdir(parents=True, exist_ok=True)

    def make_session_id(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    def path_for(self, session_id: str) -> Path:
        safe = "".join(ch for ch in session_id if ch.isalnum() or ch in {"-", "_"})
        if not safe:
            safe = self.make_session_id()
        return self.root / f"{safe}.json"

    def save(self, session: AgentSession) -> Path:
        session.updated_at = utc_now_iso()
        path = self.path_for(session.session_id)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(session.model_dump(mode="json"), handle, indent=2, ensure_ascii=False)
        return path

    def load(self, session_id: str) -> AgentSession:
        path = self.path_for(session_id)
        if not path.exists():
            raise FileNotFoundError(f"Session not found: {session_id}")
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
        return AgentSession.model_validate(raw)

    def list_sessions(self) -> list[str]:
        items = [p.stem for p in self.root.glob("*.json") if p.is_file()]
        return sorted(items, reverse=True)
