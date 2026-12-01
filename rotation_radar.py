"""rotation_radar.py — where is the money moving? (US terminal; info + alerts only, never a trade.)

Owner 2026-10-13: "all semiconductor stocks dropping but S&P never drops = money rotating somewhere".
Every sector/industry ETF is measured against SPY (1d / 5d / 20d relative strength). Flags:
  OUT   group down ≥ ROT_OUT_PCT (3) vs SPY over 5 days while the index is roughly flat  (money leaving it)
  IN    group up   ≥ ROT_IN_PCT  (1.5) vs SPY over 5 days                                (money arriving)
  EARLY WARNING (the "coming" part, shown per group, not a prediction): relative-strength line under its own 10-day
  average after a 20-day high, share of members under their 20-day line (breadth, semis/software), down-day volume
  heavier than up-day volume over 10 days, leader vs group, defensives-vs-cyclicals ratio, equal-weight vs cap-weight.
Telegram ("macro" bot) once per day when the OUT/IN set changes. Every flag is logged with the group's price and graded
at 5/20 sessions vs SPY (record()) — the history test (SMH 2000-2026: 15 sharp 1-week drops while SPY flat; next 5-10d
group +1…+2% vs SPY on average, next 20d −3%, none significant) means this is CONTEXT, not a timing signal.
ROTATION_RADAR=0 off. ROT_MIN=30 minutes between checks in US hours (daily outside).
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent
LOG = ROOT / "rotation_log.json"
STATE = ROOT / "rotation_state.json"
CACHE = ROOT / "rotation_cache.json"
_started = False

GROUPS = {  # name: ETF
    "Semiconductors": "SMH", "Software": "IGV", "Tech (XLK)": "XLK", "Nasdaq-100": "QQQ", "Communication": "XLC",
    "Consumer disc.": "XLY", "Financials": "XLF", "Industrials": "XLI", "Materials": "XLB", "Energy": "XLE",
    "Health care": "XLV", "Utilities": "XLU", "Staples": "XLP", "Real estate": "XLRE", "Small caps": "IWM",
    "Biotech": "XBI", "Regional banks": "KRE", "Gold": "GLD", "Long bonds": "TLT", "Bitcoin proxy": "IBIT",
}
SEMIS = ["NVDA", "AMD", "AVGO", "TSM", "MU", "ASML", "AMAT", "LRCX", "KLAC", "QCOM", "INTC", "MRVL", "ARM", "TXN", "ON"]
SOFT = ["MSFT", "ORCL", "CRM", "ADBE", "NOW", "PLTR", "INTU", "SNOW", "PANW", "CRWD"]
MEMBERS = {"Semiconductors": SEMIS, "Software": SOFT}
DEFENSIVE, CYCLICAL = ["XLP", "XLU", "XLV"], ["XLK", "XLY", "XLI"]
IMPLIED_HELD = {"NVDA": "Semiconductors", "AMD": "Semiconductors", "AVGO": "Semiconductors", "TSM": "Semiconductors",
                "MU": "Semiconductors", "ASML": "Semiconductors", "AMAT": "Semiconductors", "LRCX": "Semiconductors",
                "KLAC": "Semiconductors", "QCOM": "Semiconductors", "INTC": "Semiconductors", "MRVL": "Semiconductors",
                "ARM": "Semiconductors", "CRDO": "Semiconductors", "ON": "Semiconductors", "TXN": "Semiconductors",
                "MSFT": "Software", "ORCL": "Software", "CRM": "Software", "ADBE": "Software", "NOW": "Software",
                "PLTR": "Software", "MDB": "Software", "SNOW": "Software", "PANW": "Software", "CRWD": "Software"}


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _num(env, d):
    try:
        return float(os.environ.get(env, d))
    except Exception:
        return d


def snapshot() -> dict:
    import yfinance as yf
    etfs = list(dict.fromkeys(list(GROUPS.values()) + ["SPY", "RSP"] + DEFENSIVE + CYCLICAL))
    mem = sorted({t for v in MEMBERS.values() for t in v})
    d = yf.download(etfs + mem, period="1y", interval="1d", auto_adjust=True, progress=False, threads=8,
                    group_by="column")
    C, V = d["Close"].dropna(how="all"), d["Volume"].reindex(d["Close"].dropna(how="all").index)
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
        # keep today's partial bar: this is a live read
    except Exception:
        pass
    if C.empty:   # Yahoo/network down → raise a clear error instead of IndexError
        raise RuntimeError("no price data (Yahoo/network unavailable) — will retry")
    last = C.index[-1]

    def ret(t, n):
        s = C[t].dropna()
        return float((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100) if len(s) > n + 1 else np.nan

    spy = {k: ret("SPY", n) for k, n in (("1d", 1), ("5d", 5), ("20d", 20))}
    rows = []
    for name, t in GROUPS.items():
        if t not in C or C[t].dropna().shape[0] < 60:
            continue
        s = C[t].dropna()
        rs = (C[t] / C["SPY"]).dropna()
        r = {"group": name, "etf": t, "1d": ret(t, 1), "5d": ret(t, 5), "20d": ret(t, 20)}
        r["rs5"], r["rs20"] = r["5d"] - spy["5d"], r["20d"] - spy["20d"]
        warn = []
        if len(rs) > 30 and rs.iloc[-1] < rs.rolling(10).mean().iloc[-1] and rs.iloc[-1] < rs.iloc[-6] \
                and rs.iloc[-12:-2].max() >= rs.iloc[-30:].max() * 0.995:
            warn.append("relative strength rolled over from its 20-day high")
        v = V[t].dropna().iloc[-10:] if t in V else None
        if v is not None and len(v) == 10:
            ch = s.pct_change().iloc[-10:]
            up, dn = v[ch > 0].sum(), v[ch < 0].sum()
            if dn > 0 and up > 0 and dn / max(up, 1) >= 1.4 and ch.sum() < 0:
                warn.append(f"selling volume {dn / up:.1f}x the buying volume (10 days)")
        if name in MEMBERS:
            ms = [m for m in MEMBERS[name] if m in C and C[m].dropna().shape[0] > 25]
            below = [m for m in ms if C[m].dropna().iloc[-1] < C[m].dropna().rolling(20).mean().iloc[-1]]
            r["breadth_below20"] = round(100 * len(below) / max(1, len(ms)))
            r["members_5d"] = {m: round(ret(m, 5), 1) for m in ms}
            if r["breadth_below20"] >= 60:
                warn.append(f"{r['breadth_below20']}% of its leaders are under their 20-day line")
            worst = sorted(r["members_5d"].items(), key=lambda kv: kv[1])[:3]
            r["worst"] = worst
        r["warnings"] = warn
        r["state"] = ("OUT" if r["rs5"] <= -_num("ROT_OUT_PCT", 3) and abs(spy["5d"]) <= 2.5 else
                      "IN" if r["rs5"] >= _num("ROT_IN_PCT", 1.5) else "—")
        rows.append(r)
    dr = np.mean([ret(t, 5) for t in DEFENSIVE]) - np.mean([ret(t, 5) for t in CYCLICAL])
    ew = ret("RSP", 5) - ret("SPY", 5)
    out = [r for r in rows if r["state"] == "OUT"]
    inn = [r for r in rows if r["state"] == "IN"]
    return {"at": datetime.now().isoformat(timespec="minutes"), "bar": str(last.date()), "spy": spy,
            "defensive_minus_cyclical_5d": round(float(dr), 2), "equal_vs_cap_5d": round(float(ew), 2),
            "rows": rows, "out": sorted(out, key=lambda r: r["rs5"]), "in": sorted(inn, key=lambda r: -r["rs5"])}


def text(sn: dict | None = None) -> str:
    sn = sn or snapshot()
    s = sn["spy"]
    L = [f"🔄 MONEY ROTATION — S&P {s['1d']:+.1f}% today, {s['5d']:+.1f}% 5d, {s['20d']:+.1f}% 20d"]
    if sn["out"]:
        L.append("OUT (down vs S&P over 5 days while the index holds):")
        for r in sn["out"][:5]:
            w = f" — {r['worst'][0][0]} {r['worst'][0][1]:+.1f}%, {r['worst'][1][0]} {r['worst'][1][1]:+.1f}%" if r.get("worst") else ""
            L.append(f"• {r['group']} ({r['etf']}) {r['5d']:+.1f}% 5d ({r['rs5']:+.1f} vs S&P), 20d {r['rs20']:+.1f} vs S&P{w}")
            for x in r["warnings"][:3]:
                L.append(f"    ⚠ {x}")
    if sn["in"]:
        L.append("IN (beating the S&P over 5 days):")
        for r in sn["in"][:5]:
            L.append(f"• {r['group']} ({r['etf']}) {r['5d']:+.1f}% 5d ({r['rs5']:+.1f} vs S&P), 20d {r['rs20']:+.1f} vs S&P")
    if not sn["out"] and not sn["in"]:
        L.append("No clear rotation: no group is >3% behind or >1.5% ahead of the S&P this week.")
    dr, ew = sn["defensive_minus_cyclical_5d"], sn["equal_vs_cap_5d"]
    L.append(f"Defensives (staples/utilities/health) vs cyclicals (tech/discretionary/industrials): {dr:+.1f}% over 5d"
             + (" → defensive tilt" if dr >= 2 else " → risk-on tilt" if dr <= -2 else ""))
    L.append(f"Equal-weight vs cap-weight S&P: {ew:+.1f}% over 5d" + (" (the index is held up by a few big names)" if ew <= -0.8 else ""))
    L.append("History (SMH 2000-2026): after a sharp 1-week drop with the S&P flat, the next 5–10 days were on average slightly UP "
             "vs the S&P and the next 20 days down — 15 cases, none significant. Context, not a timing call. Not advice.")
    return "\n".join(L)


def card_note(ticker: str) -> str | None:
    """One line for a stock card: is the stock's group currently being sold / bought?"""
    g = IMPLIED_HELD.get(str(ticker).upper())
    if not g:
        try:
            import rotation_picks
            g = rotation_picks.group_of(ticker)   # 2026-10-15: any stock, via its real sector (cached)
        except Exception:
            g = None
    sn = _j(CACHE, {})
    if not g or not sn:
        return None
    for r in sn.get("rows", []):
        if r["group"] == g and r["state"] in ("OUT", "IN") and sn.get("at", "")[:10] == datetime.now().strftime("%Y-%m-%d"):
            return (f"{g} group is being {'SOLD' if r['state'] == 'OUT' else 'BOUGHT'} vs the S&P this week "
                    f"({r['rs5']:+.1f}% 5d)")
    return None


def _log_flags(sn: dict) -> None:
    log = _j(LOG, [])
    day = sn["at"][:10]
    seen = {(x["day"], x["etf"], x["state"]) for x in log}
    for r in sn["out"] + sn["in"]:
        k = (day, r["etf"], r["state"])
        if k in seen:
            continue
        try:
            import yfinance as yf
            px = float(yf.Ticker(r["etf"]).fast_info["last_price"])
            spx = float(yf.Ticker("SPY").fast_info["last_price"])
        except Exception:
            px = spx = None
        log.append({"day": day, "etf": r["etf"], "group": r["group"], "state": r["state"], "rs5": round(r["rs5"], 2),
                    "px": px, "spy": spx})
    LOG.write_text(json.dumps(log[-1500:], indent=1))


def grade() -> None:
    import yfinance as yf
    log = _j(LOG, [])
    if not log:
        return
    etfs = sorted({x["etf"] for x in log} | {"SPY"})
    d = yf.download(etfs, period="6mo", auto_adjust=True, progress=False, threads=4)["Close"].dropna(how="all")
    for x in log:
        for h in (5, 20):
            if f"rel{h}" in x:
                continue
            try:
                idx = d.index[d.index >= pd.Timestamp(x["day"])]
                if len(idx) <= h + 1:
                    continue
                a, b = idx[0], idx[h]
                x[f"rel{h}"] = round(float(((d.loc[b, x["etf"]] / d.loc[a, x["etf"]]) - (d.loc[b, "SPY"] / d.loc[a, "SPY"])) * 100), 2)
            except Exception:
                pass
    LOG.write_text(json.dumps(log, indent=1))


def record() -> dict:
    log = _j(LOG, [])
    out = {}
    for st in ("OUT", "IN"):
        for h in (5, 20):
            xs = [x[f"rel{h}"] for x in log if x["state"] == st and f"rel{h}" in x]
            out[f"{st}_{h}d"] = {"n": len(xs), "avg_vs_spy": round(sum(xs) / len(xs), 2) if xs else None}
    return out


def run_once(send: bool = True) -> dict:
    sn = snapshot()
    CACHE.write_text(json.dumps(sn, default=str))
    _log_flags(sn)
    st = _j(STATE, {})
    key = "|".join(sorted(f"{r['etf']}:{r['state']}" for r in sn["out"] + sn["in"]))
    today = sn["at"][:10]
    changed = key and (st.get("key") != key) and (st.get("sent_day") != today or st.get("key") != key)
    if send and changed and (sn["out"] or sn["in"]) and st.get("sent_n", {}).get(today, 0) < int(_num("ROT_MAX_PER_DAY", 3)):
        try:
            import telegram_bridge
            telegram_bridge.send("macro", text(sn))
            n = st.get("sent_n", {})
            n[today] = n.get(today, 0) + 1
            st["sent_n"], st["sent_day"] = n, today
        except Exception as e:
            print(f"[rotation] telegram: {e!r}")
    st["key"] = key
    STATE.write_text(json.dumps(st))
    return sn


def _us_hours() -> bool:
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
        return n.weekday() < 5 and 9 * 60 + 30 <= n.hour * 60 + n.minute <= 16 * 60
    except Exception:
        return True


def _loop():
    time.sleep(20)
    last_grade, last_full = 0.0, 0.0
    while True:
        try:
            # live checks (with Telegram) in US hours; otherwise refresh the picture every 3h so the page is never empty
            if _us_hours() or datetime.now().hour in (7, 8):
                run_once()
                last_full = time.time()
            elif time.time() - last_full > 3 * 3600 or not CACHE.exists():
                run_once(send=False)
                last_full = time.time()
            if time.time() - last_grade > 6 * 3600:
                grade()
                last_grade = time.time()
        except Exception as e:
            print(f"[rotation] {e!r}")
        time.sleep(int(_num("ROT_MIN", 30)) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "US" or os.environ.get("ROTATION_RADAR", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="rotation-radar").start()
    print("[rotation_radar] started — sector money-flow vs S&P, Telegram when a group goes OUT/IN")


if __name__ == "__main__":
    print(text())
