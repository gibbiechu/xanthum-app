"""Auto paper-trade for Bursa Watch BUY alerts (Malaysia terminal only).

Sizing — whole Bursa lots (1 lot = 100 shares), paper capital RM100,000 (BURSA_PAPER_CAPITAL):
  budget per stock = capital x 3% / 4% (conviction 7 / 8)  -> RM2,000 / 3,000 / 4,000
  lots = floor(budget / lot cost), never less than 1 lot
  cheap stock rule: never fewer than 5 lots when 5 lots fit inside 10% of capital (BURSA_PAPER_MAX_PCT)
  skipped (and logged) if open Bursa paper cost would exceed the capital.
Exit: stop, target, or the sell-by date (3 days before the report) — see paper_trades.check_auto_close.
Paper only. Never touches a broker."""
from __future__ import annotations
import math
import os
from datetime import datetime

LOT = 100


def size_lots(entry: float, conviction: int | float, open_cost: float = 0.0) -> tuple[int, str]:
    cap = float(os.environ.get("BURSA_PAPER_CAPITAL", "100000"))
    max_pct = float(os.environ.get("BURSA_PAPER_MAX_PCT", "10")) / 100
    lot_cost = float(entry) * LOT
    if lot_cost <= 0:
        return 0, "bad price"
    pct = 0.02 if conviction < 7 else 0.03 if conviction < 8 else 0.04
    lots = max(1, math.floor(cap * pct / lot_cost))
    floor5 = min(5, math.floor(cap * max_pct / lot_cost))
    lots = max(lots, floor5, 1)
    if open_cost + lots * lot_cost > cap:
        return 0, f"not enough paper cash (RM{cap - open_cost:,.0f} left)"
    return lots, f"{lots} lot(s) = RM{lots * lot_cost:,.0f}"


def tick_size(p: float) -> float:
    """Bursa price steps: <RM1 0.005 · RM1-10 0.01 · RM10-100 0.02 · >=RM100 0.10."""
    return 0.005 if p < 1 else 0.01 if p < 10 else 0.02 if p < 100 else 0.10


def untradable(r: dict, lv: dict) -> str | None:
    """Why this Bursa BUY is NOT worth a paper trade (None = fine). Added after the first week: 5 of 8 closed trades were
    stopped out on penny stocks / thin volume (one tick = 4-5%; stops sat 1-2 ticks away; 3 of the 5 recovered to near
    their entry within 2 days) and one (Top Glove) was bought ON report day and sold 3 minutes later.
    Thresholds (env): BURSA_PAPER_MIN_PRICE 0.20 · BURSA_PAPER_MIN_VALUE RM150k/day · stop >= BURSA_PAPER_MIN_STOP_TICKS 4
    ticks away · >= BURSA_PAPER_MIN_DAYS 4 days before the sell-by date · only during Bursa hours."""
    import paper_trades
    entry, stop = float(lv["entry"]), float(lv["stop"])
    ok, why = paper_trades.session_ok(r.get("ticker") or "X.KL")
    if not ok:
        return why + " — retried on the next scan"
    if entry < float(os.environ.get("BURSA_PAPER_MIN_PRICE", "0.20")):
        return f"price RM{entry} is below RM0.20 — one tick is {tick_size(entry) / entry * 100:.1f}% and stops land inside the noise"
    ticks = (entry - stop) / tick_size(entry)
    if ticks < float(os.environ.get("BURSA_PAPER_MIN_STOP_TICKS", "4")):
        return f"stop is only {ticks:.1f} ticks from entry"
    try:
        val = float(r.get("trailing_avg_volume") or 0) * float(r.get("last_price") or entry)
        if val and val < float(os.environ.get("BURSA_PAPER_MIN_VALUE", "150000")):
            return f"thin trading: about RM{val:,.0f}/day (needs RM150k)"
    except Exception:
        pass
    ex = lv.get("exit_by") or ""
    if ex:
        try:
            if (datetime.strptime(str(ex)[:10], "%Y-%m-%d") - datetime.now()).days < int(os.environ.get("BURSA_PAPER_MIN_DAYS", "4")):
                return f"sell-by date {ex} is too close — it would be sold straight away"
        except Exception:
            pass
    return None


def _live_prices(tickers: list[str]) -> dict[str, float]:
    out = {}
    try:
        import yfinance as yf
        df = yf.download(sorted(set(tickers)), period="5d", interval="1d", progress=False, group_by="ticker", threads=4)
        for tk in set(tickers):
            try:
                c = df[tk]["Close"].dropna()
                if len(c):
                    out[tk] = float(c.iloc[-1])
            except Exception:
                continue
    except Exception as e:
        print(f"[bursa_paper] price fetch for rotation failed: {e!r}")
    return out


def _trading_days(since: str) -> int:
    from datetime import date, datetime, timedelta
    try:
        d = datetime.strptime(str(since)[:10], "%Y-%m-%d").date()
    except ValueError:
        return 0
    n, today = 0, date.today()
    while d < today:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def rotation_candidates(trades: list[dict] | None = None, prices: dict | None = None) -> list[dict]:
    """2026-10-12 owner: "close the trades that have done enough, use the money to keep buying".
    Open Malaysia paper trades that are worth recycling, best first:
      1. TAKE PROFIT — up ≥ BURSA_ROTATE_TP_PCT (5%): lock it in;
      2. DEAD MONEY — held ≥ BURSA_ROTATE_STALE_DAYS (5) trading days and still within ±1%: the money is idle.
    Losers are never sold just to make room — their own stop does that."""
    import paper_trades
    trades = trades if trades is not None else paper_trades.list_trades()
    opn = [t for t in trades if t["status"] == "open" and str(t.get("ticker", "")).endswith(".KL")]
    prices = prices if prices is not None else _live_prices([t["ticker"] for t in opn])
    tp = float(os.environ.get("BURSA_ROTATE_TP_PCT", "5"))
    stale = int(os.environ.get("BURSA_ROTATE_STALE_DAYS", "5"))
    take, dead = [], []
    for t in opn:
        px = prices.get(t["ticker"])
        if not px or not t.get("entry_price"):
            continue
        ret = (px / float(t["entry_price"]) - 1) * 100
        held = _trading_days(t.get("entry_date"))
        row = {"trade": t, "price": px, "ret": round(ret, 1), "held": held, "frees": px * float(t.get("qty") or 0)}
        if ret >= tp:
            take.append(dict(row, why=f"take profit +{ret:.1f}%"))
        elif held >= stale and abs(ret) < 1.0:
            dead.append(dict(row, why=f"dead money {ret:+.1f}% after {held} trading days"))
    take.sort(key=lambda r: -r["ret"])
    dead.sort(key=lambda r: str(r["trade"].get("entry_date")))
    return take + dead


def make_room(needed: float, everything: bool = False) -> list[dict]:
    """Close rotation candidates (at the live price) until `needed` RM is free; everything=True closes all of them."""
    if os.environ.get("BURSA_ROTATE", "1") != "1":
        return []
    import paper_trades
    closed, freed = [], 0.0
    for r in rotation_candidates():
        if not everything and freed >= needed:
            break
        t = paper_trades.close_trade(r["trade"]["id"], r["price"])
        if not t:
            continue
        rows = paper_trades._load()
        for x in rows:
            if x["id"] == t["id"]:
                x["close_reason"] = "rotated: " + r["why"]
        paper_trades._save(rows)
        freed += r["frees"]
        closed.append({"ticker": t["ticker"], "price": r["price"], "ret": r["ret"], "why": r["why"], "frees": round(r["frees"])})
        print(f"[bursa_paper] rotated out {t['ticker']} @ RM{r['price']:.3f} ({r['why']}) — frees RM{r['frees']:,.0f}")
    if closed:
        try:
            import telegram_bridge
            telegram_bridge.send("bursa", "🔄 Paper book rotated to make room for new BUYs:\n" + "\n".join(
                f"• {c['ticker']} closed @ RM{c['price']:.3f} — {c['why']}" for c in closed) + "\nPaper only.")
        except Exception:
            pass
    return closed


def open_for(r: dict) -> dict | None:
    """r = one pre_earnings_watch result with verdict BUY. Opens one paper trade per earnings cycle."""
    if os.environ.get("XANTHUM_MARKET", "US") != "MY" or os.environ.get("BURSA_PAPER", "0") != "1":
        return None
    import paper_trades
    b = r.get("buy") or {}
    lv = b.get("levels") or {}
    tk = r.get("ticker")
    if not (tk and lv.get("entry") and lv.get("stop")):
        return None
    conv = b.get("conviction") or 0
    if conv < float(os.environ.get("BURSA_PAPER_MIN_CONV", "7")):
        return None            # alerts fire from conviction 6; only 7-8 are paper-traded
    skip = untradable(r, lv)
    if skip:                   # 2026-10-11 owner: "stop buying those" — alert still goes out, no paper trade
        print(f"[bursa_paper] skip {tk}: {skip}")
        return None
    trades = paper_trades.list_trades()
    from datetime import datetime, timedelta
    cut = (datetime.now() - timedelta(days=int(os.environ.get("BURSA_REENTRY_DAYS", "14")))).strftime("%Y-%m-%d")
    for t in trades:
        if t.get("ticker") == tk and t.get("source", "").startswith("Bursa Watch") and (
                t["status"] == "open" or t.get("earnings_date") == r.get("earnings_date")
                or (t.get("exit_date") or "") >= cut):     # 2026-10-07: no re-entry right after a stop/exit
            return None
    # 2026-10-03 fix: the cap counted EVERY open Malaysia trade (4 Morning Scan .KL trades filled it), so 70+
    # Bursa Watch BUYs were skipped. Now only Bursa Watch trades count, and the default cap is 30 — the real
    # limit is the RM100k paper cash check below (owner: paper-trade every strong 7-8).
    max_open = int(os.environ.get("BURSA_PAPER_MAX_OPEN", "30"))
    if sum(1 for t in trades if t["status"] == "open" and str(t.get("source", "")).startswith("Bursa Watch")) >= max_open:
        print(f"[bursa_paper] skip {tk}: already {max_open} open Bursa paper trades")
        return None
    # 2026-10-11 study: only Bursa Watch trades were counted, but Morning Scan .KL trades use the same RM100k →
    # the book reached RM104k invested. Count every open Malaysia paper trade.
    open_cost = sum(t.get("notional", 0) for t in trades if t["status"] == "open" and str(t.get("ticker", "")).endswith(".KL"))
    lots, why = size_lots(lv["entry"], b.get("conviction") or 6, open_cost)
    if not lots and "cash" in why:          # 2026-10-12: full book → recycle trades that have done enough
        want = max(float(lv["entry"]) * LOT * 5, float(os.environ.get("BURSA_PAPER_CAPITAL", "100000")) * 0.04)
        if make_room(want - (float(os.environ.get("BURSA_PAPER_CAPITAL", "100000")) - open_cost)):
            trades = paper_trades.list_trades()
            open_cost = sum(t.get("notional", 0) for t in trades if t["status"] == "open" and str(t.get("ticker", "")).endswith(".KL"))
            lots, why = size_lots(lv["entry"], b.get("conviction") or 6, open_cost)
    if not lots:
        print(f"[bursa_paper] skip {tk}: {why}")
        return None
    t = paper_trades.add_trade(tk, lv["entry"], lots * LOT, source=f"Bursa Watch (conviction {b.get('conviction')})",
                               name=r.get("company_name") or tk, direction="LONG",
                               stop=lv["stop"], target_1=lv.get("target"))
    # annotate (sell-by date + cycle) — paper_trades has no setter, so patch the stored row
    try:
        rows = paper_trades._load()
        for x in rows:
            if x["id"] == t["id"]:
                x["sell_by"] = lv.get("exit_by")
                x["earnings_date"] = r.get("earnings_date")
                x["lots"] = lots
        paper_trades._save(rows)
    except Exception as e:
        print(f"[bursa_paper] annotate failed: {e!r}")
    try:
        import telegram_bridge
        if os.environ.get("BURSA_PAPER_OPEN_ALERT", "0") == "1":   # 2026-10-18: duplicate of the BURSA BUY alert — off by default
          telegram_bridge.send("bursa", f"📝 Paper trade opened: {tk} — {why} @ RM{lv['entry']} · stop {lv['stop']} · "
                                      f"target {lv.get('target')} · sell by {lv.get('exit_by')}")
    except Exception:
        pass
    return t
