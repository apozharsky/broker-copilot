"""Environment configuration. A .env file in the project root is read when a variable is not already set.
The API key is never printed or logged."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_LOADED = False


def load_env(path: Path | None = None) -> None:
    global _LOADED
    if _LOADED and path is None:
        return
    env_file = path or ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                os.environ.setdefault(m.group(1), m.group(2).strip().strip("\"'"))
    _LOADED = True


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class RuntimeConfig:
    enabled: bool = True
    kb_mode: str = "retrieve"            # "full" or "retrieve"
    outbox_dir: str = "outbox"
    max_ticket_cost_usd: float = 0.05
    timeout_s: float = 30.0
    retries: int = 2
    reasoning_effort: str = "low"
    model_classify: str = "gpt-5.6-luna"
    model_draft: str = "gpt-5.6-terra"
    model_judge: str = "gpt-5.6-sol"          # offline evaluation only
    judge_effort: str = "medium"
    base_url: str = "https://api.openai.com/v1"

    @classmethod
    def from_env(cls, llm_kind: str = "mock") -> "RuntimeConfig":
        load_env()
        default_mode = "full" if llm_kind == "openai" else "retrieve"
        return cls(
            enabled=_bool("COPILOT_ENABLED", True),
            kb_mode=os.environ.get("COPILOT_KB_MODE", default_mode),
            outbox_dir=os.environ.get("COPILOT_OUTBOX_DIR", "outbox"),
            max_ticket_cost_usd=float(os.environ.get("COPILOT_MAX_TICKET_COST_USD", "0.05")),
            timeout_s=float(os.environ.get("COPILOT_TIMEOUT_S", "30")),
            retries=int(os.environ.get("COPILOT_RETRIES", "2")),
            reasoning_effort=os.environ.get("COPILOT_REASONING_EFFORT", "low"),
            model_classify=os.environ.get("COPILOT_MODEL_CLASSIFY", "gpt-5.6-luna"),
            model_draft=os.environ.get("COPILOT_MODEL_DRAFT", "gpt-5.6-terra"),
            model_judge=os.environ.get("COPILOT_MODEL_JUDGE", "gpt-5.6-sol"),
            judge_effort=os.environ.get("COPILOT_JUDGE_EFFORT", "medium"),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        )
