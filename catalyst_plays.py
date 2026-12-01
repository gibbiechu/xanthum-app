"""
catalyst_plays.py — the CATALYST LANE: insider / government / contract / FDA / takeover / activist news gets its OWN
buy call, no matter what the chart rules say (2026-10-05).

Owner: "every single time it gets cut — insider news should outweigh anything, it's human psychology."
VST ($4B DOE loan, Oct 2) was dropped twice: once cut from the scan list, once failing the "above the 200-day" chart rule.
Now every catalyst the radars find (news_desk red flags, insider_radar Form 4 buys + 13D stakes, early_radar footprints)
goes straight through on_catalyst():
  • a 🎯 CATALYST PLAY Telegram (news bot) right away: entry now, stop (max −10% / 2.5×ATR), T1 2R, T2 4R, and the chart
    facts shown as WARNINGS only — they never veto (the owner's rule)
  • a paper trade of CATALYST_PAPER_USD (default $1,000), strategy_id "catalyst:<kind>", so this lane gets its own
    honest track record (/ catalyst_plays.track_record(), Morning Scan Telegram shows it)
  • listed in every Morning Scan Telegram for 5 days ("🎯 CATALYST PLAYS") — can't be cut, it isn't in the 300-cap list
Deduped per ticker for 5 days. Paper only — never places real orders. CATALYST_PLAYS=0 off. Since 2026-10-18 ALERT ONLY by default (owner: no insider/catalyst paper trades); CATALYST_AUTOTRADE=1 restores.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "catalyst_plays.json"
_lock = threading.Lock()
KIND_LABEL = {"gov": "Government deal", "contract": "Big contract", "fda": "FDA approval", "takeover": "Takeover target",
              "insider": "Insider buying", "activist": "Activist stake (13D)", "footprint": "Insider footprint (before news)",
              "news": "Catalyst news", "mover": "Live big mover", "sympathy": "Sector play (same theme)"}
# 2026-10-14 owner: every URGENT red flag is paper-traded, but news kinds are SHORT holds (the pop is overnight).
DEFAULT_KINDS = "insider,activist,footprint,news,gov,contract,fda,takeover"
NEWS_KINDS = ("news", "gov", "contract", "fda", "takeover")
NEWS_HOLD_DAYS = int(os.environ.get("CATALYST_NEWS_HOLD_DAYS", "2"))
SPREAD_KINDS = ()        # 2026-10-14: sector spread stays off (junk sympathy plays)


def _load() -> list[dict]:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    STATE.write_text(json.dumps(rows[-500:], indent=1, default=str))


def kind_of(headline: str) -> str:
    h = headline.lower()
    for k, words in (("footprint", ("footprint",)), ("activist", ("13d", "activist")), ("insider", ("insider buy",)),
                     ("fda", ("fda",)), ("takeover", ("acquired", "takeover", "buyout", "tender offer")),
                     ("gov", ("loan", "department", "pentagon", "government", "trump", "white house", "army", "navy", "doe")),
                     ("contract", ("contract", "order", "supply deal"))):
        if any(w in h for w in words):
            return k
    return "news"


def _chart_notes(lv: dict, sym: str) -> list[str]:
    notes = []
    try:
        import yfinance as yf
        c = yf.Ticker(sym).history(period="1y", auto_adjust=True)["Close"]
        px = lv["price"]
        s200 = float(c.tail(200).mean()) if len(c) >= 200 else None
        hi = float(c.max())
        if s200 and px < s200:
            notes.append(f"below its 200-day (${s200:,.2f}) — chart rules alone would say NO TRADE")
        if lv.get("sma50") and px < lv["sma50"]:
            notes.append(f"below its 50-day (${lv['sma50']:,.2f})")
        if hi and px < hi * 0.75:
            notes.append(f"{round((1 - px / hi) * 100)}% under its 1-year high")
        if lv.get("sma50") and px > lv["sma50"] * 1.25:
            notes.append(f"already {round((px / lv['sma50'] - 1) * 100)}% above its 50-day — chasing risk")
    except Exception:
        pass
    return notes


def on_catalyst(ticker: str, headline: str, link: str = "", kind: str | None = None, send: bool = True,
                usd: float | None = None) -> dict | None:
    if __import__("controls").get("CATALYST_PLAYS", "1") == "0" or not ticker or ticker.endswith(".KL") and os.environ.get("XANTHUM_MARKET", "US") == "US":
        return None
    if os.environ.get("XANTHUM_MARKET", "US") == "MY" and not ticker.upper().endswith(".KL"):
        return None        # 2026-10-07: US catalysts were also played in the Malaysia terminal (PTC, DVLT in the MY paper book)
    sym = ticker.upper()
    kind = kind or kind_of(headline)
    # 2026-10-09 owner: "enough of catalyst play — only buy when insiders tell us BEFORE the news". After-the-fact
    # lanes (news, gov, contract, fda, takeover, live mover, missed mover, sector/sympathy) are OFF. Only insider
    # Form 4 buys, 13D activist stakes and early insider footprints (calls + volume, no news) still alert / paper-buy.
    allowed = [k.strip() for k in __import__("controls").get("CATALYST_KINDS", DEFAULT_KINDS).split(",")]
    if kind not in allowed:
        return None
    with _lock:
        rows = _load()
        for r in rows:
            if r["ticker"] == sym and datetime.now() - datetime.fromisoformat(r["at"]) < timedelta(days=5):
                return None
        import voices_watch
        lv = voices_watch._levels(sym)
        if not lv:
            return None
        notes = _chart_notes(lv, sym)
        try:                                              # Moomoo facts: analysts, insiders, shorts, option flow, big money
            import moomoo_feed
            mm = moomoo_feed.facts(sym, lv["price"])
        except Exception:
            mm = []
        trade = None
        # 2026-10-08 SXTC: news at 04:15 ET was paper-bought at the PREVIOUS CLOSE ($1.25) while the stock opened at
        # $3.19 — an unbuyable fill that turned into a fake +113%. Now: outside US regular hours the paper trade is
        # QUEUED and filled at the first live price after the open (fill_pending); sub-$2 names are alert-only.
        min_px = float(os.environ.get("CATALYST_MIN_PRICE", "1"))
        is_us = not sym.endswith(".KL")
        # 2026-10-18 record (Oct 14-17, 128 closed news/gov/fda/takeover/contract trades): avg -1.76%/trade, 40% win,
        # -$2.3k; even >$20 names -0.42% (50% win); <$1 -15.5% (ADTX "bought" at $0.003). After-the-news kinds are now
        # ALERT ONLY (CATALYST_NEWS_PAPER=1 restores paper trades); insider / 13D / footprint keep paper-trading.
        # Units / warrants / preferreds (-UN, -WT, -PA …) are not the company's common stock -> alert only.
        news_paper = __import__("controls").get("CATALYST_NEWS_PAPER", "0") == "1"
        odd_sec = bool(re.search(r"-(U|UN|W|WT|WS|R|RT|P[A-Z]?)$", sym))
        try:
            import early_radar
            us_open = early_radar.market_hours()
        except Exception:
            us_open = True
        if min_px and lv["price"] < min_px:
            notes.append(f"under ${min_px:g} — penny stock, alert only, no paper trade")
        elif odd_sec:
            notes.append("unit / warrant / preferred — not the common stock, alert only")
        elif kind in NEWS_KINDS and kind != "contract" and not news_paper:
            notes.append("after-the-news lane: alert only (live record -1.8%/trade, Oct 14-17) — no paper trade")
        elif is_us and not us_open and __import__("controls").get("CATALYST_AUTOTRADE", "0") == "1" and not _ext_fill(sym, lv):
            _queue_pending(sym, kind, usd, headline)
            notes.append("no extended-hours price — paper trade will fill at the first live price after the US open")
        elif __import__("controls").get("CATALYST_AUTOTRADE", "0") == "1":
            if lv.get("session"):
                notes.append(f"filled at the {lv['session']} price ${lv['price']:,.2f} (extended hours)")
            try:
                import paper_trades
                usd = usd or float(__import__("controls").get("CATALYST_PAPER_USD", "1000") or 1000)
                trade = paper_trades.add_trade(sym, lv["price"], round(usd / lv["price"], 4),
                                               source=f"Insider signal · {KIND_LABEL.get(kind, kind)} (auto, ${usd:,.0f})",
                                               direction="LONG", stop=lv["stop"], target_1=lv["t1"], target_2=lv["t2"],
                                               strategy_id=f"catalyst:{kind}",
                                               extra=({"hold_days": NEWS_HOLD_DAYS, "exit_rule": f"news pop: out after {NEWS_HOLD_DAYS} days"}
                                                      if kind in NEWS_KINDS else None))
                if trade.get("strategy_id") != f"catalyst:{kind}":
                    trade = None                  # already held from another lane
            except Exception as e:
                print(f"[catalyst_plays] paper trade {sym} failed: {e!r}")
        row = {"ticker": sym, "kind": kind, "headline": headline[:200], "link": link, "at": datetime.now().isoformat(timespec="minutes"),
               **{k: lv[k] for k in ("price", "stop", "t1", "t2")}, "notes": notes, "traded": bool(trade)}
        rows.append(row)
        _save(rows)
    try:                                   # 2026-10-28: day-trade paper lane (buy first live price, sell same day / next close)
        import daytrade_lane
        daytrade_lane.submit(sym, kind, headline)
    except Exception as e:
        print(f"[catalyst_plays] daytrade {sym}: {e!r}")
    if kind in SPREAD_KINDS and not headline.startswith("Missed mover"):
        try:
            import sympathy
            sympathy.expand_async(sym, headline, "catalyst")
        except Exception as e:
            print(f"[catalyst_plays] sympathy {sym}: {e!r}")
    if kind != "sympathy":                      # Grok analyst reviews every event itself (own lane, own record)
        try:
            import grok_analyst
            grok_analyst.submit(sym, kind, headline)
        except Exception as e:
            print(f"[catalyst_plays] grok {sym}: {e!r}")
    try:
        import engine_log
        engine_log.log(sym, f"Insider signal ({KIND_LABEL.get(kind, kind)})", "WATCH" if any("NO TRADE" in n for n in notes) else "BUY",
                       f"{headline[:180]} · entry ~${lv['price']} stop ${lv['stop']} T1 ${lv['t1']}" + (f" · warnings: {'; '.join(notes)}" if notes else ""))
    except Exception:
        pass
    if send:
        try:
            import telegram_bridge
            import urgent_brief
            hold = NEWS_HOLD_DAYS if kind in NEWS_KINDS else None
            facts = list(mm[:3]) if mm else []
            try:                                   # how far the stock already moved (priced-in check), from real bars
                import yfinance as yf
                _h = yf.Ticker(sym).history(period="10d", auto_adjust=True)["Close"].dropna()
                if len(_h) >= 6:
                    facts.append(f"Move so far: {(_h.iloc[-1] / _h.iloc[-6] - 1) * 100:+.1f}% over the last 5 sessions")
            except Exception:
                pass
            if notes:
                facts.append("Chart note: " + "; ".join(notes[:2]))
            # 2026-11-10 materiality judge on every NEWS alert: "does it change what the company earns?" — noise is not URGENT
            _bot, _mat = "insider", None
            if kind in NEWS_KINDS:
                try:
                    import materiality
                    _mat = materiality.judge(sym, headline, price=float(lv.get("price") or 0) or None)
                    if _mat.get("material") == "NO":
                        _bot = "news"
                except Exception as _e:
                    print(f"[catalyst_plays] materiality: {_e!r}")
            msg = urgent_brief.compose(sym, headline, link, KIND_LABEL.get(kind, kind), lv, facts, hold_days=hold,
                                       extra_lines=[("📄 Paper-traded " + str(trade["qty"]) + " sh") if trade else ("📄 Day-trade paper lane: bought at the first live price, sold the same day (news: next close)" if kind in ("gov", "contract", "news", "takeover", "fda") else "📄 Alert only — insider buys are not paper-traded")])
            if _mat and _mat.get("material") != "UNCLEAR":
                import materiality
                msg += "\n" + "\n".join(materiality.lines(_mat))
                if _mat.get("material") == "NO":
                    msg = msg.replace("URGENT RED FLAG", "NEWS (noise for the business)").replace("MUST-LOOK", "NEWS (noise for the business)")
            telegram_bridge.send(_bot, msg)
        except Exception as e:
            print(f"[catalyst_plays] telegram failed: {e!r}")
    return row


PENDING = ROOT / "catalyst_pending.json"


def _ext_fill(sym: str, lv: dict) -> bool:
    """2026-10-08 owner: allow pre-market / after-hours buying. If Moomoo has a real extended-hours price, re-base the
    levels on it in place (so the trade below fills at a price you could actually get now). False → queue for the open."""
    try:
        import moomoo_feed
        px, src = moomoo_feed.live_price(sym)
        if not px or src in ("last close", "closed"):
            return False
        risk = max(lv["price"] - lv["stop"], px * 0.03)
        lv["price"] = round(px, 4)
        lv["stop"] = round(max(px * 0.90, px - risk), 4)
        lv["t1"], lv["t2"] = round(px + 2 * (px - lv["stop"]), 4), round(px + 4 * (px - lv["stop"]), 4)
        lv["session"] = src
        return True
    except Exception:
        return False


def _queue_pending(sym: str, kind: str, usd, headline: str) -> None:
    try:
        rows = json.loads(PENDING.read_text())
    except Exception:
        rows = []
    if not any(r["ticker"] == sym for r in rows):
        rows.append({"ticker": sym, "kind": kind, "usd": usd, "headline": headline[:200],
                     "queued": datetime.now().isoformat(timespec="minutes")})
        PENDING.write_text(json.dumps(rows, indent=1))


def fill_pending() -> list[dict]:
    """Call during US regular hours: opens queued catalyst paper trades at the CURRENT live price (realistic fill)."""
    if __import__("controls").get("CATALYST_AUTOTRADE", "0") != "1":
        return []                                      # 2026-10-18 owner: insider/catalyst lanes are alert-only (no paper trades)
    try:
        rows = json.loads(PENDING.read_text())
    except Exception:
        return []
    if not rows:
        return []
    import paper_trades
    import voices_watch
    filled, keep = [], []
    for r in rows:
        if datetime.now() - datetime.fromisoformat(r["queued"]) > timedelta(days=3):
            continue                                   # stale — drop
        if (r.get("kind") in NEWS_KINDS and r.get("kind") != "contract"
                and __import__("controls").get("CATALYST_NEWS_PAPER", "0") != "1"):
            continue                                   # 2026-10-18: after-the-news lanes are alert-only
        lv = voices_watch._levels(r["ticker"])
        if lv and not _ext_fill(r["ticker"], lv):       # real pre-market / regular / after-hours price only
            try:
                import moomoo_feed
                if moomoo_feed.session() != "regular":
                    keep.append(r)                      # no tradable price yet — wait
                    continue
            except Exception:
                pass
        if not lv:
            keep.append(r)
            continue
        usd = r.get("usd") or float(__import__("controls").get("CATALYST_PAPER_USD", "1000") or 1000)
        t = paper_trades.add_trade(r["ticker"], lv["price"], round(usd / lv["price"], 4),
                                   source=f"Insider signal · {KIND_LABEL.get(r['kind'], r['kind'])} (auto, ${usd:,.0f}, filled at live price{(' · ' + lv['session']) if lv.get('session') else ''})",
                                   direction="LONG", stop=lv["stop"], target_1=lv["t1"], target_2=lv["t2"],
                                   strategy_id=f"catalyst:{r['kind']}",
                                   extra=({"hold_days": NEWS_HOLD_DAYS} if r["kind"] in NEWS_KINDS else None))
        filled.append({"ticker": r["ticker"], "price": lv["price"], "trade": t.get("id")})
    PENDING.write_text(json.dumps(keep, indent=1))
    if filled:
        try:
            import telegram_bridge
            telegram_bridge.send("insider", "📄 Catalyst paper trades filled at a real tradable price (pre-market / regular / after-hours — not last close):\n"
                                 + "\n".join(f"• ${f['ticker']} @ ${f['price']:,.2f}" for f in filled))
        except Exception:
            pass
    return filled


def active(days: int = 5) -> list[dict]:
    cut = datetime.now() - timedelta(days=days)
    return [r for r in _load() if datetime.fromisoformat(r["at"]) >= cut and not r.get("void")]


def track_record() -> dict:
    try:
        import paper_trades
        rows = [t for t in paper_trades.list_trades() if str(t.get("strategy_id", "")).startswith("catalyst:")]
    except Exception:
        rows = []
    closed = [t for t in rows if t.get("status") == "closed" and t.get("exit_price")]
    rets = [float(t["exit_price"]) / float(t["entry_price"]) - 1 for t in closed]
    return {"open": sum(t.get("status") == "open" for t in rows), "closed": len(closed),
            "win_rate": round(100 * sum(r > 0 for r in rets) / len(rets)) if rets else None,
            "avg_pct": round(100 * sum(rets) / len(rets), 2) if rets else 0.0}


def scan_lines() -> list[str]:
    ok = [k.strip() for k in __import__("controls").get("CATALYST_KINDS", DEFAULT_KINDS).split(",")]
    a = [r for r in active() if r.get("kind") in ok]
    if not a:
        return []
    out = ["\n🕵 INSIDER SIGNALS (insider buying / activist / footprint before news):"]
    for r in a[-8:]:
        _d = 4 if (r.get("price") or 0) < 1 else 2      # sub-$1 prices: 2 decimals made entry = stop = T1
        out.append(f"• ${r['ticker']} — {KIND_LABEL.get(r['kind'], r['kind'])}: {r['headline'][:90]} · entry ~${r['price']:,.{_d}f}, "
                   f"stop ${r['stop']:,.{_d}f}, T1 ${r['t1']:,.{_d}f}")
    return out


def backfill() -> int:
    """On start-up: any catalyst in catalyst_watch.json (last 4 days) without a play yet gets one."""
    try:
        w = json.loads((ROOT / "catalyst_watch.json").read_text())
    except Exception:
        return 0
    have = {r["ticker"] for r in active()}
    n = 0
    cut = datetime.now() - timedelta(days=4)
    for x in w:
        try:
            # 2026-10-19: catalyst_watch also holds scan-universe POINTERS (policy radar / 8-K / missed movers, added
            # with play=False). Backfill used to "play" them at every start → Penske go-private → $LAD/$AN MUST-LOOKs.
            if str(x.get("headline", "")).startswith(("Policy radar:", "8-K ", "Missed mover")) or x.get("play") is False:
                continue
            if x["ticker"] not in have and datetime.fromisoformat(x["at"]) >= cut and on_catalyst(x["ticker"], x["headline"], x.get("link", "")):
                n += 1
        except Exception:
            continue
    return n
