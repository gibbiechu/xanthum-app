"""
controls.py — the FUND OWNER's levers (2026-10-07).

Owner: "I want the Grok bot to live within XANTHUM and be the hedge-fund owner." The Grok analyst (grok_analyst.py) can turn lanes
on/off and change their paper sizes / thresholds by writing grok_controls.json through its set_control tool. Every lane reads its
setting through get() here: an override in grok_controls.json wins, otherwise the .env value, otherwise the default.

Whitelisted knobs only (nothing else can be set, and nothing here can reach a broker or place an order):
  CATALYST_AUTOTRADE, CATALYST_PAPER_USD, CATALYST_PLAYS · SYMPATHY, SYMPATHY_PAPER_USD · LIVE_MOVERS, LIVE_MOVER_PCT, LIVE_MOVER_VOLX
  VOICES_AUTOTRADE, VOICES_PAPER_USD · CHART_RULES (0 = chart gates off, 1 = on) · PAPER_RISK_PCT (scan paper sizing) · EARLY_RADAR
Every change is logged (grok_control_log.json: when, what, old→new, reason) and Telegrammed. CONTROLS=0 in .env ignores all overrides.
To undo everything by hand: delete grok_controls.json.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
FILE = ROOT / "grok_controls.json"
LOG = ROOT / "grok_control_log.json"
ALLOWED = {
    "CATALYST_AUTOTRADE": "1/0 — catalyst plays open paper trades",
    "CATALYST_PAPER_USD": "paper $ per catalyst play (default 1000)",
    "CATALYST_PLAYS": "1/0 — catalyst lane on/off",
    "SYMPATHY": "1/0 — sector-spread lane on/off",
    "SYMPATHY_PAPER_USD": "paper $ per sector-play peer (default 500)",
    "LIVE_MOVERS": "1/0 — live big-mover lane on/off (read each cycle)",
    "LIVE_MOVER_PCT": "min % move for the live-mover lane (default 5)",
    "LIVE_MOVER_VOLX": "min volume multiple for the live-mover lane (default 1.2)",
    "VOICES_AUTOTRADE": "1/0 — Voices buys open paper trades",
    "VOICES_PAPER_USD": "paper $ per Voices buy (default 1000)",
    "CHART_RULES": "0 = 200-day/no-chase gates OFF, 1 = ON for the Morning Scan",
    "PAPER_RISK_PCT": "% of equity risked per Morning Scan paper trade (default 2)",
    "EARLY_RADAR": "1/0 — insider-footprint radar (checked at start-up)",
}


def _read() -> dict:
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return {}


def get(name: str, default: str | None = None) -> str | None:
    if os.environ.get("CONTROLS", "1") != "0":
        v = _read().get(name)
        if v is not None:
            return str(v)
    return os.environ.get(name, default)


def snapshot() -> dict:
    ov = _read()
    return {k: {"value": get(k), "overridden": k in ov, "env": os.environ.get(k), "meaning": m} for k, m in ALLOWED.items()}


def set_control(name: str, value, reason: str = "", who: str = "grok") -> dict:
    if name not in ALLOWED:
        return {"ok": False, "error": f"unknown control; allowed: {', '.join(ALLOWED)}"}
    old = get(name)
    ov = _read()
    ov[name] = str(value)
    FILE.write_text(json.dumps(ov, indent=1))
    try:
        log = json.loads(LOG.read_text())
    except Exception:
        log = []
    log.append({"at": datetime.now().isoformat(timespec="minutes"), "by": who, "control": name, "old": old, "new": str(value), "reason": reason[:300]})
    LOG.write_text(json.dumps(log[-300:], indent=1))
    return {"ok": True, "control": name, "old": old, "new": str(value)}


def reset(name: str | None = None) -> None:
    ov = _read() if name else {}
    if name:
        ov.pop(name, None)
    FILE.write_text(json.dumps(ov, indent=1))


def log_tail(n: int = 30) -> list[dict]:
    try:
        return json.loads(LOG.read_text())[-n:]
    except Exception:
        return []
