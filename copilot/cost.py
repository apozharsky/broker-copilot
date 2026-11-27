"""Token cost from config/pricing.json."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PRICING_FILE = Path(__file__).resolve().parent.parent / "config" / "pricing.json"


@lru_cache(maxsize=1)
def _pricing() -> dict:
    return json.loads(PRICING_FILE.read_text(encoding="utf-8"))


def price_usd(model: str, role: str, input_tokens: int, output_tokens: int) -> float:
    p = _pricing()
    key = model if model in p["models"] else p["mock_role_as"].get(role, "gpt-5.6-terra")
    m = p["models"][key]
    return input_tokens * m["input"] / 1e6 + output_tokens * m["output"] / 1e6
