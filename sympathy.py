"""
sympathy.py — SECTOR / THEME SPREAD (2026-10-07).

Owner: "I got the nuclear news alert, so why didn't the engine suggest the most potential nuclear stocks? You only ever
named the one stock, then all nuclear stocks flew that night."

When a catalyst hits one stock, expand() finds its whole theme from DATA, not a fixed list:
  1. the stock's own Yahoo industry (e.g. Utilities—Independent Power Producers, Uranium)
  2. + industries linked to theme words in the headline (nuclear → Uranium + Independent Power Producers, AI optical →
     Communication Equipment + Semiconductors, ...), THEME_INDUSTRIES below
  3. every US-listed (not OTC) stock ≥ $1B in those industries via Yahoo's screener
  4. ranks the peers by how much volume is flowing in, drops ones already blown past SYMPATHY_MAX_RUN (15%) today
→ one grouped "🌐 SECTOR PLAY" Telegram (news bot) with the strongest peers + a small paper trade each
   (SYMPATHY_PAPER_USD, default $500, strategy_id "catalyst:sympathy" → shows under Lane = Catalyst plays).
Deduped per theme per day. SYMPATHY=0 off. Paper only.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "sympathy_state.json"
_lock = threading.Lock()
US_EXCH = {"NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS", "NAS"}

# theme words in a headline/industry → extra Yahoo industries to include (screener spelling uses an em dash)
THEME_INDUSTRIES = [
    (r"nuclear|uranium|reactor|enrichment|smr\b|doe loan", ["Uranium", "Utilities—Independent Power Producers"]),
    (r"data ?cent(er|re)|ai power|power demand|grid|electricity", ["Utilities—Independent Power Producers", "Utilities—Regulated Electric",
                                                                   "Specialty Industrial Machinery", "Electrical Equipment & Parts"]),
    (r"optical|photonic|transceiver|co-?packaged", ["Communication Equipment", "Semiconductors", "Electronic Components"]),
    (r"chip|semiconductor|gpu|hbm|foundry|ai accelerator", ["Semiconductors", "Semiconductor Equipment & Materials"]),
    (r"satellite|space|launch|rocket", ["Aerospace & Defense", "Communication Equipment"]),
    (r"drone|missile|defense|pentagon", ["Aerospace & Defense"]),
    (r"lithium|battery|rare earth|critical mineral", ["Other Industrial Metals & Mining", "Specialty Chemicals", "Electrical Equipment & Parts"]),
    (r"oil|crude|opec|brent", ["Oil & Gas E&P", "Oil & Gas Integrated", "Oil & Gas Equipment & Services"]),
    (r"gold|silver|bullion", ["Gold", "Silver"]),
    (r"crypto|bitcoin|stablecoin", ["Capital Markets", "Software—Infrastructure"]),
    (r"biotech|fda|trial|drug", ["Biotechnology"]),
]
THEME_NAMES = ["nuclear", "AI power / data-centre", "optical / AI networking", "semiconductor", "space / satellite", "defense",
               "battery / critical minerals", "oil", "precious metals", "crypto", "biotech"]


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def industry_of(tk: str) -> str | None:
    try:
        import yfinance as yf
        i = (yf.Ticker(tk).info or {}).get("industry")
        return i.replace(" - ", "—") if i else None
    except Exception:
        return None


def peers_in(industry: str, n: int = 30) -> list[dict]:
    try:
        import yfinance as yf
        from yfinance import EquityQuery as Q
        q = Q("and", [Q("eq", ["industry", industry]), Q("eq", ["region", "us"]), Q("gt", ["intradaymarketcap", 1e9])])
        r = yf.screen(q, size=n, sortField="intradaymarketcap", sortAsc=False)
        out = []
        for x in r.get("quotes") or []:
            if x.get("exchange") not in US_EXCH or x.get("quoteType") != "EQUITY":
                continue
            out.append({"ticker": x["symbol"], "name": x.get("shortName") or x["symbol"],
                        "chg": round(x.get("regularMarketChangePercent") or 0, 1), "price": x.get("regularMarketPrice"),
                        "cap_b": round((x.get("marketCap") or 0) / 1e9, 1),
                        "vol_x": round((x.get("regularMarketVolume") or 0) / max(1, x.get("averageDailyVolume3Month") or 1), 2),
                        "industry": industry,
                        "close_pos": round(((x.get("regularMarketPrice") or 0) - (x.get("regularMarketDayLow") or 0)) /
                                           max(1e-9, (x.get("regularMarketDayHigh") or 0) - (x.get("regularMarketDayLow") or 0)), 2)})
        return out
    except Exception as e:
        print(f"[sympathy] screen {industry}: {e!r}")
        return []


def predict_continuation(pool: list[dict]) -> None:
    """Annotate every peer with a data-based continuation call instead of skipping the ones that already ran.
    For each peer: what did THIS stock and the WHOLE THEME's peers do over the next 1 / 5 trading days after past days
    that looked like today (up ≥ max(4%, 0.6× today's move) on ≥1.5× volume)? Own history is shrunk toward the theme's pooled
    history (small n → trust the pool). Adds exp5 (expected 5-day %), win5, n, pool_n, verdict CONTINUE / FADE / UNCLEAR, why.
    History, not a forecast."""
    import numpy as np
    import yfinance as yf
    tks = [p["ticker"] for p in pool][:30]
    if not tks:
        return
    try:
        d = yf.download(tks, period="5y", auto_adjust=True, progress=False, threads=8, group_by="ticker")
    except Exception as e:
        print(f"[sympathy] history: {e!r}")
        d = None
    ev: dict[str, list[tuple[float, float, float]]] = {}
    for p in pool:
        tk, rows = p["ticker"], []
        try:
            df = (d[tk] if len(tks) > 1 else d).dropna(subset=["Close"])
            c, v = df["Close"].values, df["Volume"].values
            for i in range(21, len(c) - 6):
                r = c[i] / c[i - 1] - 1
                va = v[i - 20:i].mean()
                lo = max(0.04, 0.6 * max(p["chg"], 0) / 100)
                if r >= lo and va > 0 and v[i] >= 1.5 * va:
                    rows.append((r, c[i + 1] / c[i] - 1, c[i + 5] / c[i] - 1))
        except Exception:
            pass
        ev[tk] = rows
    allrows = [x for rs in ev.values() for x in rs]
    pn = len(allrows)
    pool5 = float(np.median([x[2] for x in allrows])) if pn else 0.0
    poolw = float(np.mean([x[2] > 0 for x in allrows])) if pn else 0.5
    for p in pool:
        rs = ev.get(p["ticker"]) or []
        n = len(rs)
        own5 = float(np.median([x[2] for x in rs])) if n else 0.0
        k = 8.0
        exp5 = (n * own5 + k * pool5) / (n + k) * 100
        win = float(np.mean([x[2] > 0 for x in rs])) if n else poolw
        win5 = round(100 * (n * win + k * poolw) / (n + k))
        # today's tape: closing in the top of the day's range = buyers still in control
        tape = 0.5 if p.get("close_pos", 0.5) >= 0.7 else (-0.5 if p.get("close_pos", 0.5) <= 0.3 else 0.0)
        exp5 += tape
        p.update(exp5=round(exp5, 1), win5=win5, n=n, pool_n=pn)
        if exp5 >= 1.0 and win5 >= 55:
            p["verdict"] = "CONTINUE"
        elif exp5 <= -1.0 or win5 <= 42:
            p["verdict"] = "FADE"
        else:
            p["verdict"] = "UNCLEAR"
        p["why"] = (f"after {n} similar surge days of its own + {pn} across the theme: median next-5d {exp5:+.1f}%, up {win5}% of the time; "
                    f"closing {'near the high' if p.get('close_pos', .5) >= .7 else 'near the low' if p.get('close_pos', .5) <= .3 else 'mid-range'} today")


def theme_of(headline: str, own_industry: str | None) -> tuple[str, list[str]]:
    inds = [own_industry] if own_industry else []
    label = (own_industry or "sector").split("—")[-1]
    for (rx, extra), nm in zip(THEME_INDUSTRIES, THEME_NAMES):
        if re.search(rx, headline or "", re.I):
            inds += [e for e in extra if e not in inds]
            label = nm
            break
    return label, inds


def expand(trigger: str, headline: str, source: str = "news", send: bool = True) -> list[dict]:
    """Find + play the strongest peers of `trigger`'s theme. Returns the plays opened."""
    if __import__("controls").get("SYMPATHY", "1") == "0":
        return []
    own = industry_of(trigger)
    label, inds = theme_of(headline, own)
    if not inds:
        return []
    key = f"{datetime.now():%Y-%m-%d}|{(own or label)}"
    with _lock:
        st = _j(STATE, {})
        if key in st:
            return []
        st[key] = {"trigger": trigger, "at": datetime.now().isoformat(timespec="minutes")}
        STATE.write_text(json.dumps(st, indent=1))
    seen, pool = {trigger}, []
    for ind in inds[:4]:
        for p in peers_in(ind):
            if p["ticker"] not in seen:
                seen.add(p["ticker"])
                pool.append(p)
    # 2026-10-07 owner: "even if it's up 15% you must predict if it continues, not just skip it" — no run-up cutoff any more.
    pool = [p for p in pool if p["vol_x"] >= 0.3]
    predict_continuation(pool)
    pool.sort(key=lambda p: -(p.get("exp5", 0) + min(p["vol_x"], 5) * 0.3))
    top = pool[:int(os.environ.get("SYMPATHY_TOP", "6"))]
    if not top:
        return []
    usd = float(__import__("controls").get("SYMPATHY_PAPER_USD", "500") or 500)
    opened = []
    try:
        import catalyst_plays
        for p in top:
            if p.get("verdict") != "CONTINUE":
                continue                      # predicted fade/unclear: shown in the alert, not bought
            row = catalyst_plays.on_catalyst(p["ticker"], f"Sector play ({label}): {trigger} news — {headline[:110]}",
                                             kind="sympathy", send=False, usd=usd)
            if row:
                opened.append({**p, "entry": row["price"], "stop": row["stop"], "t1": row["t1"]})
    except Exception as e:
        print(f"[sympathy] plays: {e!r}")
    if send and (opened or top):
        L = [f"🌐 SECTOR PLAY — {label.upper()} news hit ${trigger}. Whole theme, each peer rated on whether the move CONTINUES:"]
        icon = {"CONTINUE": "🟢 CONTINUE", "FADE": "🔴 FADE", "UNCLEAR": "⚪ UNCLEAR"}
        for p in top:
            o = next((x for x in opened if x["ticker"] == p["ticker"]), None)
            L.append(f"{icon[p['verdict']]} ${p['ticker']} {p['name'][:22]} — {p['chg']:+.1f}% today, {p['vol_x']}× vol, ${p['cap_b']}B\n   {p['why']}"
                     + (f"\n   📄 paper-bought ~${o['entry']:,.2f} stop ${o['stop']:,.2f} T1 ${o['t1']:,.2f}" if o else
                        ("\n   (already held)" if p["verdict"] == "CONTINUE" else "\n   not bought — prediction is not CONTINUE")))
        L.append(f"Headline: {headline[:160]}")
        L.append(f"Industries checked: {', '.join(i.split('—')[-1] for i in inds[:4])}. No peer is skipped for already running — each gets a continuation call from past similar days. "
                 f"Paper ${usd:,.0f} each, own lane (Paper Trade → Lane → Catalyst plays). Unproven — judge after ~30 closed. Not advice.")
        try:
            import telegram_bridge
            telegram_bridge.send("news", "\n".join(L))
        except Exception as e:
            print(f"[sympathy] telegram: {e!r}")
    try:
        import engine_log
        for p in top:
            engine_log.log(p["ticker"], f"Sector play ({label})", ("BUY" if p.get("verdict") == "CONTINUE" else "WAIT"), f"{trigger} news → peer {p['chg']:+.1f}% on {p['vol_x']}× vol · {p.get('verdict')}: {p.get('why', '')}")
    except Exception:
        pass
    return opened


def expand_async(trigger: str, headline: str, source: str = "news") -> None:
    threading.Thread(target=expand, args=(trigger, headline, source), daemon=True, name="sympathy").start()
