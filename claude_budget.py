"""
claude_budget.py — hard daily cap on Claude (Anthropic) spend (2026-10-01).

Everything routed to Claude (final-verdict step, Hermes macro triage, Haiku fallbacks, chat) asks
`allow(kind, est_usd)` first. Once today's estimated spend reaches CLAUDE_DAILY_BUDGET_USD the call is
skipped and the engine uses its cheap Qwen result instead (fail-soft, never crashes).
.env: CLAUDE_DAILY_BUDGET_USD=1.50  (0 = Claude fully off)  CLAUDE_FINALIZE_ONLY_ACTIONABLE=1
      CLAUDE_MACRO_TRIAGE=0 (Hermes web-search triage is the priciest per call — off by default)
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).parent / "claude_spend.json"
_L = threading.Lock()
# rough $ per call when the API doesn't return usage (Sonnet final step / Hermes agent loop)
EST = {"finalize": 0.06, "hermes": 0.06, "haiku": 0.01}
PRICE_HAIKU = (1.0, 5.0)   # $/M tokens in/out


def _day() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _load() -> dict:
    try:
        d = json.loads(FILE.read_text())
        if d.get("day") == _day():
            return d
    except Exception:
        pass
    return {"day": _day(), "usd": 0.0, "calls": {}, "skipped": {}}


def cap() -> float:
    try:
        return float(os.environ.get("CLAUDE_DAILY_BUDGET_USD", "1.50"))
    except Exception:
        return 1.5


def allow(kind: str, est: float | None = None) -> bool:
    with _L:
        d = _load()
        e = EST.get(kind, 0.02) if est is None else est
        if cap() <= 0 or d["usd"] + e > cap():
            d["skipped"][kind] = d["skipped"].get(kind, 0) + 1
            FILE.write_text(json.dumps(d))
            return False
        return True


def record(kind: str, usd: float | None = None, usage: dict | None = None) -> None:
    with _L:
        d = _load()
        if usd is None and usage:
            usd = (usage.get("input_tokens", 0) * PRICE_HAIKU[0] + usage.get("output_tokens", 0) * PRICE_HAIKU[1]) / 1e6
        d["usd"] = round(d["usd"] + (EST.get(kind, 0.02) if usd is None else usd), 4)
        d["calls"][kind] = d["calls"].get(kind, 0) + 1
        FILE.write_text(json.dumps(d))


def status() -> dict:
    d = _load()
    return {**d, "cap_usd": cap(), "left_usd": round(max(0, cap() - d["usd"]), 3)}
