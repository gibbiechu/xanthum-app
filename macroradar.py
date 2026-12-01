"""
macroradar.py — MacroRadar free macro API (https://www.macroradar.io/developers) — 2026-10-05.

Keyless, CORS-open, cached 1h at their edge (we cache 1h too — fair use). Attribution requested: every message that
uses it says "via MacroRadar". Their model outputs are historical indicators, not advice.
Used for:
  backdrop()      — one-line macro backdrop: growth regime (expansion / late-cycle / slowdown…), market regime, inflation
                    regime, 6-month recession probability, fear/greed sentiment (0–100) → added to the 📅 MACRO RADAR brief
                    and every 🔮 MARKET PREDICTION
  unusual_moves() — the macro series moving more than ~95% of their own history (e.g. "Brent +27% in a month — larger than
                    96% of monthly moves since 2007")
  regime_watch()  — Telegram (news bot) when a regime label CHANGES (e.g. expansion → slowdown, neutral → bear) or the
                    recession probability crosses 20% / 40%
MACRORADAR=0 off.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).parent
BASE = "https://www.macroradar.io/api/v1"
CACHE = ROOT / "scenario_cache"
STATE = ROOT / "macroradar_state.json"
NICE = {"late_cycle": "late-cycle", "expansion": "expansion", "slowdown": "slowdown", "contraction": "contraction",
        "reflation": "reflation", "bull": "bull", "bear": "bear", "neutral": "neutral", "correction": "correction",
        "stable": "stable", "disinflation": "cooling", "inflation_shock": "inflation shock",
        "easing": "easing", "tightening": "tightening"}


def _get(path: str, ttl_h: float = 1.0):
    if os.environ.get("MACRORADAR", "1") == "0":
        return None
    p = CACHE / ("macroradar_" + path.strip("/").replace("/", "_").replace("?", "_").replace("&", "_").replace("=", "-") + ".json")
    try:
        if p.exists() and time.time() - p.stat().st_mtime < ttl_h * 3600:
            return json.loads(p.read_text())
    except Exception:
        pass
    try:
        import requests
        r = requests.get(BASE + path, timeout=25, headers={"User-Agent": "XANTHUM personal research (attribution: MacroRadar)"})
        r.raise_for_status()
        d = r.json().get("data")
        CACHE.mkdir(exist_ok=True)
        p.write_text(json.dumps(d))
        return d
    except Exception as e:
        print(f"[macroradar] {path}: {e!r}")
        try:
            return json.loads(p.read_text())          # stale beats nothing
        except Exception:
            return None


def snapshot() -> dict | None:
    rg, se = _get("/regime"), _get("/sentiment")
    if not rg:
        return None
    return {"growth": rg["growth"]["regime"], "growth_conf": rg["growth"]["confidence"],
            "market": rg["market"]["regime"], "inflation": rg["inflation"]["regime"],
            "fin_cond": rg.get("financial_conditions", {}).get("regime"),
            "recession_6m": rg.get("recession", {}).get("prob_6m"),
            "sentiment": se.get("composite") if se else None, "sentiment_label": se.get("label") if se else None,
            "sentiment_prev": (se.get("previous") or {}).get("composite") if se else None}


def backdrop() -> str:
    s = snapshot()
    if not s:
        return ""
    rec = f"{s['recession_6m'] * 100:.1f}%" if s.get("recession_6m") is not None else "?"
    sent = (f" · sentiment {s['sentiment']:.0f}/100 {s['sentiment_label']}"
            + (f" ({s['sentiment'] - s['sentiment_prev']:+.1f})" if s.get("sentiment_prev") is not None else "")) if s.get("sentiment") is not None else ""
    return (f"🧭 Backdrop: economy {NICE.get(s['growth'], s['growth'])} ({s['growth_conf'] * 100:.0f}%), market "
            f"{NICE.get(s['market'], s['market'])}, inflation {NICE.get(s['inflation'], s['inflation'])}, financial conditions "
            f"{NICE.get(s['fin_cond'], s['fin_cond'])} · recession risk (6m) {rec}{sent} — via MacroRadar")


def unusual_moves(n: int = 3, min_pct: float = 90) -> list[str]:
    d = _get("/whats-moving")
    if not d:
        return []
    out = []
    for m in d.get("moves", []):
        if (m.get("surprise_percentile") or 0) >= min_pct and m.get("fresh", True) and m.get("sentence"):
            out.append(m["sentence"])
        if len(out) >= n:
            break
    return out


def regime_watch(send: bool = True) -> list[str]:
    s = snapshot()
    if not s:
        return []
    try:
        old = json.loads(STATE.read_text())
    except Exception:
        old = {}
    msgs = []
    if old:
        for k, label in (("growth", "Economy regime"), ("market", "Market regime"), ("inflation", "Inflation regime"),
                         ("fin_cond", "Financial conditions")):
            if old.get(k) and s.get(k) and old[k] != s[k]:
                msgs.append(f"{label}: {NICE.get(old[k], old[k])} → {NICE.get(s[k], s[k])}")
        for lvl in (0.2, 0.4):
            a, b = old.get("recession_6m") or 0, s.get("recession_6m") or 0
            if (a < lvl) != (b < lvl):
                msgs.append(f"Recession risk (6m) crossed {lvl * 100:.0f}%: {a * 100:.1f}% → {b * 100:.1f}%")
    STATE.write_text(json.dumps(s))
    if msgs and send:
        try:
            import telegram_bridge
            import macro_impact
            telegram_bridge.send("macro", macro_impact.enrich("🧭 MACRO REGIME CHANGE\n" + "\n".join("• " + m for m in msgs)
                                 + "\n" + backdrop() + "\nModel read, not a forecast or advice."))
        except Exception as e:
            print(f"[macroradar] telegram: {e!r}")
    return msgs
