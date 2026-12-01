"""
early_radar.py — INSIDER FOOTPRINT radar: actively hunts for the trading that shows up BEFORE news (2026-10-04).

Owner: "before the news comes out our insider analyst should already know — it has to be actively looking."
Nobody can see private information, and trading on real leaked inside information is illegal. What CAN be seen — legally,
in public market data — is the footprint people who know early leave behind: a sudden burst of buying in out-of-the-money
CALL options plus unusual share volume, while there is still NO headline about the company. That pattern is the classic one
found before takeovers and big contracts (VST: 1.75× volume Sep 30 and 4× afternoon bursts Oct 1, before the Oct 2 DOE news).

Every EARLY_RADAR_MIN (default 10) minutes during US market hours:
  1. universe: ~1,500 US stocks ≥ $1B market cap (Yahoo screener, refreshed weekly) — not a fixed list
  2. volume: today's volume so far vs the same time of day over the last ~9 days (≥ 2.5×), or the latest 30-min bar
     vs that slot's normal (≥ 5×); price not already run (−2% … +6% on the day)
  3. options (for the volume names): near-dated (≤ 45d) OTM calls trading ≥ 3× their open interest and ≥ 500 contracts,
     total call volume ≥ 2× puts and ≥ 2,000 contracts
  4. news: no company headline in the last 24h (Yahoo news) → still "before the news"
  Volume + unusual calls + no news → 🚨🔴 URGENT RED FLAG — INSIDER FOOTPRINT on Telegram (news bot), ticker added to the
  next Morning Scans. Options expiry Fridays are skipped (options volume is naturally huge).

Honesty: backtest on 141 stocks / 8 years showed VOLUME ALONE has no edge (quiet ≥2.5× days: +0.79% next 10d vs +1.03% for
any day), which is why calls + no-news are required. The options rule cannot be backtested (no free option history), so every
alert is logged in early_radar_log.json and graded at 5 and 10 trading days vs SPY; the alert shows the live record.
Read-only. Never trades. EARLY_RADAR=0 turns it off.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
UNIV = ROOT / "early_radar_universe.json"
LOG = ROOT / "early_radar_log.json"
STATE = ROOT / "early_radar_state.json"
_started = False
_lock = threading.Lock()


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _w(p: Path, v) -> None:
    p.write_text(json.dumps(v, indent=1, default=str))


def _et_now() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return datetime.now(timezone.utc) - timedelta(hours=4)


def market_hours() -> bool:
    n = _et_now()
    return n.weekday() < 5 and (9, 45) <= (n.hour, n.minute) <= (16, 0)


def _opex(d: datetime) -> bool:
    return d.weekday() == 4 and 15 <= d.day <= 21


def universe(max_n: int | None = None) -> list[str]:
    max_n = max_n or int(os.environ.get("EARLY_RADAR_MAX", "1500"))
    u = _j(UNIV, {})
    if u.get("tickers") and time.time() - u.get("ts", 0) < 7 * 86400:
        return u["tickers"][:max_n]
    import yfinance as yf
    from yfinance import EquityQuery as Q
    q = Q("and", [Q("gt", ["intradaymarketcap", 1e9]), Q("eq", ["region", "us"]),
                  Q("gt", ["intradayprice", 5]), Q("gt", ["avgdailyvol3m", 300000])])
    out = []
    for off in range(0, max_n, 250):
        try:
            r = yf.screen(q, size=250, offset=off, sortField="intradaymarketcap", sortAsc=False)
        except Exception as e:
            print(f"[early_radar] screener page {off}: {e!r}")
            break
        qs = r.get("quotes") or []
        out += [x["symbol"] for x in qs if x.get("quoteType") == "EQUITY" and "." not in x["symbol"]
                and x.get("exchange") in ("NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS")]      # no OTC ADRs
        if len(qs) < 250:
            break
    if out:
        _w(UNIV, {"ts": time.time(), "tickers": out})
    return out[:max_n] or u.get("tickers", [])[:max_n]


def volume_screen(tickers: list[str]) -> list[dict]:
    """Same-time-of-day volume comparison on 30-min bars."""
    import pandas as pd
    import yfinance as yf
    hits = []
    for i in range(0, len(tickers), 150):
        chunk = tickers[i:i + 150]
        try:
            df = yf.download(chunk, period="10d", interval="30m", group_by="ticker", progress=False,
                             threads=8, auto_adjust=False, prepost=False)
        except Exception as e:
            print(f"[early_radar] download failed: {e!r}")
            continue
        for tk in chunk:
            try:
                d = df[tk].dropna(subset=["Close"]) if len(chunk) > 1 else df.dropna(subset=["Close"])
                if len(d) < 40:
                    continue
                d = d.copy()
                d["day"] = d.index.date
                d["slot"] = d.index.strftime("%H:%M")
                days = sorted(d["day"].unique())
                if len(days) < 4:
                    continue
                today, prev = d[d["day"] == days[-1]], d[d["day"] != days[-1]]
                if today.empty:
                    continue
                last_slot = today["slot"].iloc[-1]
                cum_today = today["Volume"].sum()
                cum_prev = prev[prev["slot"] <= last_slot].groupby("day")["Volume"].sum().mean()
                slot_avg = prev[prev["slot"] == last_slot]["Volume"].mean()
                # the newest bar may still be filling — use the last COMPLETE bar for the burst
                lb = today.iloc[-2] if len(today) >= 2 else today.iloc[-1]
                lb_avg = prev[prev["slot"] == lb["slot"]]["Volume"].mean()
                prev_close = prev["Close"].iloc[-1]
                px = float(today["Close"].iloc[-1])
                chg = px / prev_close - 1
                vr = cum_today / cum_prev if cum_prev else 0
                burst = lb["Volume"] / lb_avg if lb_avg else 0
                if (vr >= float(os.environ.get("EARLY_RADAR_VOL_X", "2.5")) or burst >= 5) and -0.02 <= chg <= 0.06:
                    hits.append({"ticker": tk, "price": round(px, 2), "chg": round(chg * 100, 2),
                                 "vol_x": round(float(vr), 1), "burst_x": round(float(burst), 1), "slot": last_slot})
            except Exception:
                continue
    hits.sort(key=lambda h: -(h["vol_x"] + h["burst_x"] / 2))
    return hits


def options_flow(tk: str, px: float) -> dict | None:
    import yfinance as yf
    try:
        t = yf.Ticker(tk)
        exps = [e for e in (t.options or []) if (datetime.strptime(e, "%Y-%m-%d") - datetime.now()).days <= 45][:3]
        if not exps:
            return None
        cv = pv = 0
        unusual = []
        for e in exps:
            ch = t.option_chain(e)
            c, p = ch.calls.fillna(0), ch.puts.fillna(0)
            cv += int(c["volume"].sum())
            pv += int(p["volume"].sum())
            u = c[(c["strike"] > px) & (c["volume"] >= 500) & (c["volume"] >= 3 * c["openInterest"].clip(lower=1))]
            for _, r in u.iterrows():
                unusual.append({"exp": e, "strike": float(r["strike"]), "vol": int(r["volume"]), "oi": int(r["openInterest"]),
                                "last": float(r.get("lastPrice", 0) or 0)})
        unusual.sort(key=lambda x: -x["vol"])
        flag = bool(unusual) and cv >= 2000 and cv >= 2 * max(pv, 1)
        return {"call_vol": cv, "put_vol": pv, "cp": round(cv / max(pv, 1), 1), "unusual": unusual[:4], "flag": flag}
    except Exception:
        return None


def has_news(tk: str, hours: int = 24) -> str | None:
    """Latest company headline in the last `hours`, or None (= still before the news)."""
    import yfinance as yf
    cut = datetime.now(timezone.utc) - timedelta(hours=hours)
    try:
        for n in yf.Ticker(tk).news[:10]:
            c = n.get("content", n)
            ts = c.get("pubDate") or c.get("displayTime")
            if ts:
                t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            elif n.get("providerPublishTime"):
                t = datetime.fromtimestamp(n["providerPublishTime"], timezone.utc)
            else:
                continue
            if t >= cut:
                return c.get("title") or n.get("title") or "headline"
    except Exception:
        pass
    # Yahoo's per-ticker news is often empty (VST 2026-10-02) → also ask Google News for the ticker + company name
    try:
        import re
        import urllib.parse
        name = ""
        try:
            name = (yf.Ticker(tk).info.get("shortName") or "").split(",")[0]
            name = re.sub(r"\b(Inc|Corp|Corporation|Holdings|Co|Ltd|plc|Group|Class [A-C])\b\.?", "", name).strip()
        except Exception:
            pass
        q = f'"{name}" OR "${tk}" OR "({tk})"' if name else f'"${tk}" OR "({tk})"'
        import news_desk
        for it in news_desk._fetch("radar", news_desk._gn(q + f" when:{max(1, hours // 24)}d"), 0, "news")[:10]:
            tl = it["title"].lower()
            about = (name and name.lower().split()[0] in tl) or re.search(rf"(\$|\(|\b){re.escape(tk.lower())}\b", tl)
            if about and datetime.fromisoformat(it["ts"]) >= cut:
                return it["title"]
    except Exception:
        return None
    return None


def track_record() -> dict:
    rows = [r for r in _j(LOG, []) if r.get("ret10") is not None]
    if not rows:
        return {"n": 0}
    ex = [r["ret10"] - r.get("spy10", 0) for r in rows]
    return {"n": len(rows), "win10": round(100 * sum(r["ret10"] > 0 for r in rows) / len(rows)),
            "avg10": round(sum(r["ret10"] for r in rows) / len(rows), 2), "vs_spy10": round(sum(ex) / len(ex), 2)}


def _et_day(ts: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        t0 = datetime.fromisoformat(str(ts)[:19]).replace(tzinfo=ZoneInfo("Asia/Kuala_Lumpur"))
        return t0.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)[:10]


def grade() -> None:
    """Fill 5/10-trading-day returns (vs SPY) for logged alerts."""
    import yfinance as yf
    log = _j(LOG, [])
    todo = [r for r in log if r.get("ret10") is None
            and (datetime.now() - datetime.fromisoformat(r["ts"])).days >= 15]
    for r in todo[:30]:
        try:
            start = _et_day(r["ts"])   # 2026-10-10: ts is MYT; grade from the US session of the alert
            d = yf.download([r["ticker"], "SPY"], start=start, period=None, progress=False, auto_adjust=True)["Close"]
            if len(d) < 11:
                continue
            for k, n in (("5", 5), ("10", 10)):
                r["ret" + k] = round((d[r["ticker"]].iloc[n] / r["price"] - 1) * 100, 2)
                r["spy" + k] = round((d["SPY"].iloc[n] / d["SPY"].iloc[0] - 1) * 100, 2)
        except Exception:
            continue
    _w(LOG, log)


def _fmt(h: dict, o: dict, tr: dict) -> str:
    u = o["unusual"][0]
    lines = [f"🚨🔴 URGENT RED FLAG — INSIDER FOOTPRINT ${h['ticker']} (before any news)",
             f"Someone is buying heavily with NO headline out yet:",
             f"• Shares: {h['vol_x']}× normal volume for this time of day (last 30 min {h['burst_x']}×), price {h['chg']:+.1f}% @ ${h['price']:,.2f}",
             f"• Calls: {o['call_vol']:,} calls vs {o['put_vol']:,} puts ({o['cp']}×). Biggest: ${u['strike']:g} calls exp {u['exp']} "
             f"— {u['vol']:,} traded vs {u['oi']:,} open (fresh bets)",
             "• News: none on this company in the last 24h",
             f"Text 'research {h['ticker']}' for the full check."]
    if tr.get("n"):
        lines.append(f"Footprint record so far: {tr['n']} graded, {tr['win10']}% up after 10 days, avg {tr['avg10']:+.2f}% ({tr['vs_spy10']:+.2f}% vs S&P).")
    else:
        lines.append("Footprint record: no graded alerts yet — this rule is unproven; every alert is being tracked.")
    lines.append("Footprints can be hedges or rumours. Prices ~15 min delayed. Not advice.")
    return "\n".join(lines)


def scan_once(send: bool = True, force: bool = False) -> dict:
    import telegram_bridge
    with _lock:
        if not force and (not market_hours() or _opex(_et_now())):
            return {"skipped": "market closed or options-expiry day"}
        st = _j(STATE, {})
        today = _et_now().strftime("%Y-%m-%d")
        done = st.get("alerted", {}) if st.get("day") == today else {}
        uni = universe()
        cands = volume_screen(uni)
        alerts, checked = [], []
        for h in cands[:int(os.environ.get("EARLY_RADAR_OPT_CHECKS", "40"))]:
            if h["ticker"] in done:
                continue
            o = options_flow(h["ticker"], h["price"])
            checked.append({**h, "calls_flag": bool(o and o["flag"])})
            if not (o and o["flag"]):
                continue
            news = has_news(h["ticker"])
            if news:
                continue                      # news already out → not "before the news"
            done[h["ticker"]] = datetime.now().isoformat(timespec="minutes")
            rec = {**h, "options": o, "ts": datetime.now().isoformat(timespec="minutes")}
            log = _j(LOG, [])
            log.append(rec)
            _w(LOG, log[-1000:])
            try:
                import news_desk
                news_desk.add_catalyst(h["ticker"], f"Insider footprint: {h['vol_x']}x vol + {o['call_vol']:,} calls, no news", "")
            except Exception:
                pass
            if send:
                telegram_bridge.send("insider", _fmt(h, o, track_record()))
            alerts.append(h["ticker"])
        st.update(day=today, alerted=done, last_scan=datetime.now().isoformat(timespec="minutes"),
                  universe=len(uni), volume_hits=len(cands), checked=checked[:40], alerts_today=list(done))
        _w(STATE, st)
        return {"universe": len(uni), "volume_hits": len(cands), "alerts": alerts}


def _loop():
    time.sleep(120)
    last_grade = ""
    while True:
        try:
            import scan_progress
            if scan_progress.scan_running():
                time.sleep(60)
                continue                       # Morning Scan has priority on Yahoo
            r = scan_once()
            if r.get("alerts"):
                print(f"[early_radar] footprint alerts: {r['alerts']}")
            d = datetime.now().strftime("%Y-%m-%d")
            if d != last_grade:
                grade()
                last_grade = d
        except Exception as e:
            print(f"[early_radar] scan failed: {e!r}")
        time.sleep(max(5, int(os.environ.get("EARLY_RADAR_MIN", "10"))) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("EARLY_RADAR", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="early-radar").start()
    print("[early_radar] started — hunting insider footprints (unusual calls + volume, no news) across US stocks")
