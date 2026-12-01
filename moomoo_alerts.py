"""
moomoo_alerts.py — Moomoo-fed alerts + macro-brief lines (2026-10-07). READ-ONLY, fail-soft.

  analyst upgrades  rating_change feed → 📈 Telegram (news bot). ALL changes on stocks you hold; for everything else only a
                    real UPGRADE with the price target raised ≥15% (max MOOMOO_UPGRADES_PER_DAY=5/day, deduped).
  fedwatch_lines()  FedWatch odds for the next FOMC meeting → added to the 📅 MACRO RADAR brief.
  earnings_lines()  next-7-day earnings for stocks you hold / are watching (Moomoo calendar, 7-day window limit) → same brief.
  tick()            called from macro_calendar.tick (every 5 min); throttled to once per 30 min, US hours only for alerts.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import moomoo_data as md
import moomoo_feed as mf

ROOT = Path(__file__).parent
STATE = ROOT / "moomoo_alerts_state.json"


def _j(default):
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return default


def _held() -> set[str]:
    try:
        import scanner
        return {t.upper() for t in scanner.open_trade_tickers()}
    except Exception:
        return set()


# ── analyst upgrades ────────────────────────────────────────────────────────────────────────────────────────────
def upgrades(send: bool = True) -> list[dict]:
    if not md._ok():
        return []
    d, _ = mf._timed(md.call, "get_rating_change", md._ft().Market.US, count=80, default=(None, None)) or (None, None)
    held = _held()
    st = _j({})
    day = datetime.now().strftime("%Y-%m-%d")
    seen = set(st.get("seen", []))
    today_n = st.get("n", {}).get(day, 0)
    cap = int(os.environ.get("MOOMOO_UPGRADES_PER_DAY", "5"))
    out = []
    for r in md.rows(d, 80):
        try:
            tk = str(r["security"]).split(".", 1)[1]
            key = f"{tk}|{r.get('institution_name')}|{r.get('recommendation_date')}"
            if key in seen or str(r.get("recommendation_date", "")) < (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d"):
                continue
            tp, ltp = float(r.get("target_price") or 0), float(r.get("last_target_price") or 0)
            raise_pct = (tp / ltp - 1) * 100 if tp and ltp else 0
            is_up = "UP" in str(r.get("change_type", "")).upper()
            mine = tk in held
            if not (mine or (is_up and raise_pct >= 15)):
                continue
            if not mine and today_n >= cap:
                continue
            seen.add(key)
            if not mine:
                today_n += 1
            out.append({"ticker": tk, "inst": r.get("institution_name"), "change": r.get("change_type"), "rating": r.get("rating"),
                        "last": r.get("last_rating"), "tp": tp, "ltp": ltp, "raise_pct": round(raise_pct), "held": mine})
        except Exception:
            continue
    st["seen"] = sorted(seen)[-600:]
    st.setdefault("n", {})[day] = today_n
    STATE.write_text(json.dumps(st))
    if send and out:
        try:
            import telegram_bridge
            for u in out:
                arrow = "📈" if "UP" in str(u["change"]).upper() else "📉" if "DOWN" in str(u["change"]).upper() else "🔔"
                telegram_bridge.send("news", f"{arrow} ANALYST {str(u['change']).upper()} — ${u['ticker']}{' (YOU HOLD THIS)' if u['held'] else ''}\n"
                                              f"{u['inst']}: {u['last']} → {u['rating']} · target ${u['ltp']:,.0f} → ${u['tp']:,.0f} ({u['raise_pct']:+d}%)\n"
                                              "via Moomoo. Analysts lag price as often as they lead it — a prompt, not a signal. Not advice.")
        except Exception as e:
            print(f"[moomoo_alerts] telegram: {e!r}")
    return out


# ── macro brief lines ───────────────────────────────────────────────────────────────────────────────────────────
def fedwatch_lines() -> list[str]:
    d, _ = mf._timed(md.call, "get_fed_watch_target_rate", default=(None, None)) or (None, None)
    rows = md.rows(d, 80)
    if not rows:
        return []
    today = datetime.now().strftime("%Y-%m-%d")
    by: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        try:
            md_ = str(r["meeting_date"])[:10]
            if md_ >= today:
                by.setdefault(md_, []).append((str(r["target_range"]), float(r["probability"])))
        except Exception:
            continue
    if not by:
        return []
    out = ["🏦 FedWatch (via Moomoo — market-implied odds, not a forecast):"]
    for dt in sorted(by)[:2]:
        top = sorted(by[dt], key=lambda x: -x[1])[:3]
        out.append(f"   {dt}: " + " · ".join(f"{rg} → {p * (100 if p <= 1 else 1):.0f}%" for rg, p in top))
    return out


def earnings_lines(days: int = 7) -> list[str]:
    """Earnings in the next `days` for held stocks (Moomoo calendar; its API allows ≤7 days per request)."""
    held = _held()
    if not held or not md._ok():
        return []
    a = datetime.now().strftime("%Y-%m-%d")
    b = (datetime.now() + timedelta(days=min(days, 7))).strftime("%Y-%m-%d")
    d, _ = mf._timed(md.call, "get_earnings_calendar", md._ft().Market.US, begin_date=a, end_date=b, default=(None, None)) or (None, None)
    hits = []
    for r in md.rows(d, 600):
        code = next((str(v) for k, v in r.items() if k in ("security", "code", "stock_code", "symbol")), "")
        tk = code.split(".", 1)[-1].upper()
        if tk in held:
            when = next((str(v)[:16] for k, v in r.items() if "date" in k or "time" in k), "")
            hits.append(f"${tk} {when}".strip())
    return ["📊 Earnings this week on your holdings: " + ", ".join(sorted(set(hits)))] if hits else []


# ── scheduler hook ──────────────────────────────────────────────────────────────────────────────────────────────
def tick(send: bool = True) -> None:
    st = _j({})
    now = datetime.now()
    if st.get("last", "") >= (now - timedelta(minutes=30)).isoformat():
        return
    st = _j({})
    st["last"] = now.isoformat()
    STATE.write_text(json.dumps(st))
    try:
        import early_radar
        if early_radar.market_hours() or now.hour in (7, 8):     # US session + the 07:00–09:00 local pre-open
            upgrades(send)
    except Exception as e:
        print(f"[moomoo_alerts] upgrades: {e!r}")


if __name__ == "__main__":
    print("\n".join(fedwatch_lines()) or "no fedwatch")
    print("\n".join(earnings_lines()) or "no earnings on holdings")
    print(upgrades(send=False))
    os._exit(0)
