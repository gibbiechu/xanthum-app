#!/usr/bin/env python3
"""
Paper trading ledger — "if I'd actually followed XANTHUM's calls" tracker.

This is completely separate from trades.json (your real, manually-entered
journal of positions you actually hold) and from moomoo_bridge.py (your real
MooMoo account, read-only). Paper trades are simulated only: no order is ever
placed anywhere. You "buy" a signal here at today's real market price, and
the ledger marks it to the real live price every time you check, so after a
month you get an honest answer to "how much would I have made if I'd
followed this."

Storage: paper_trades.json, a flat list of trade dicts:
  {id, ticker, name, entry_price, entry_date, qty, notional, source,
   status: "open"|"closed", exit_price, exit_date}
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_trades.json")


import threading as _threading
_IO_LOCK = _threading.RLock()


def _load() -> list[dict]:
    """2026-10-18: a corrupt file used to load as [] — the next save would then WIPE the whole book. Now: fall back to
    the last good copy (.bak); if that is bad too, raise instead of silently returning an empty book."""
    with _IO_LOCK:
        if not os.path.exists(FILE):
            return []
        try:
            with open(FILE) as f:
                return json.load(f)
        except Exception as e:
            bak = FILE + ".bak"
            try:
                with open(bak) as f:
                    rows = json.load(f)
                print(f"[paper_trades] {os.path.basename(FILE)} unreadable ({e!r}) — using last good copy (.bak)")
                return rows
            except Exception:
                raise RuntimeError(f"paper_trades.json is unreadable and no good backup: {e!r}") from e


def _save(trades: list[dict]) -> None:
    """2026-10-18: two threads writing with open('w') at once left a half-overwritten file (RBA delete at 12:04 +
    the price loop). Now one writer at a time, written to a temp file and swapped in atomically; the previous good
    file is kept as .bak."""
    with _IO_LOCK:
        tmp = f"{FILE}.tmp{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(trades, f, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        try:
            if os.path.exists(FILE):
                with open(FILE) as f:
                    json.load(f)                      # only keep a .bak of a file that still parses
                import shutil
                shutil.copyfile(FILE, FILE + ".bak")
        except Exception:
            pass
        os.replace(tmp, FILE)


def _current_regime_safe() -> str:
    try:
        import market_regime
        return market_regime.current_regime()
    except Exception:
        return "unknown"


def market_of(ticker: str) -> str:
    """'MY' for Bursa (.KL) tickers, else 'US'."""
    t = (ticker or "").upper()
    return "MY" if t.endswith(".KL") else "HK" if t.endswith(".HK") else "US"


def list_trades() -> list[dict]:
    return _load()



PENDING_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_pending.json")
PENDING_MAX_HOURS = float(os.environ.get("PAPER_PENDING_HOURS", "30"))


def session_ok(ticker: str) -> tuple[bool, str]:
    """2026-10-11 owner: 'only trade market hours for Bursa; for US market + pre-market'. Paper entries (and exits at a
    real price) only happen when the market is tradable: Bursa Mon-Fri 09:00-12:30 and 14:30-17:00 MYT; US Mon-Fri
    04:00-16:00 ET (pre-market + regular). No after-hours / overnight / weekend. PAPER_HOURS_GATE=0 disables.
    (Public holidays are not known here.)"""
    from zoneinfo import ZoneInfo
    if (ticker or "").upper().endswith(".KL"):
        n = datetime.now(ZoneInfo("Asia/Kuala_Lumpur"))
        hm = n.hour * 60 + n.minute
        if n.weekday() < 5 and (540 <= hm < 750 or 870 <= hm < 1020):
            return True, "Bursa open"
        return False, "Bursa closed (trades only 09:00-12:30 and 14:30-17:00 MYT, Mon-Fri)"
    if (ticker or "").upper().endswith(".HK"):          # HKEX: 09:30-12:00 and 13:00-16:00 HKT, Mon-Fri
        n = datetime.now(ZoneInfo("Asia/Hong_Kong"))
        hm = n.hour * 60 + n.minute
        if n.weekday() < 5 and (570 <= hm < 720 or 780 <= hm < 960):
            return True, "HKEX open"
        return False, "HKEX closed (trades only 09:30-12:00 and 13:00-16:00 HKT, Mon-Fri)"
    n = datetime.now(ZoneInfo("America/New_York"))
    hm = n.hour * 60 + n.minute
    try:                                  # 2026-12-01 extended US hours (US_EXTENDED_HOURS=1|auto), see moomoo_feed.ext_on
        import moomoo_feed as _mf
        if _mf.ext_on() and _mf.session() != "closed":
            return True, {"pre": "US pre-market", "regular": "US regular session", "after": "US after-hours",
                          "overnight": "US overnight session"}.get(_mf.session(), "US extended session")
    except Exception:
        pass
    if n.weekday() < 5 and 240 <= hm < 960:
        return True, "US pre-market" if hm < 570 else "US regular session"
    return False, "US market closed (paper trades only in pre-market 04:00 + regular hours, ET, Mon-Fri)"


def _pending() -> list[dict]:
    try:
        with open(PENDING_FILE) as f:
            return json.load(f)
    except Exception:
        return []


def _save_pending(rows: list[dict]) -> None:
    with open(PENDING_FILE, "w") as f:
        json.dump(rows, f, indent=2, default=str)


def fill_pending() -> list[dict]:
    """Opens queued entries as soon as their market is tradable (called by paper_watcher every 5 min). add_trade then
    re-prices at the live quote and keeps the stop/targets at the same % distance. Entries older than
    PAPER_PENDING_HOURS are dropped (the signal is stale)."""
    rows = _pending()
    if not rows:
        return []
    keep, opened = [], []
    for r in rows:
        age_h = (time.time() - r.get("queued_at", 0)) / 3600
        if age_h > PENDING_MAX_HOURS:
            continue
        if not session_ok(r["args"]["ticker"])[0]:
            keep.append(r)
            continue
        try:
            t = add_trade(**r["args"])
            if t and t.get("status") == "open":
                opened.append(t)
        except Exception as e:
            print(f"[paper_trades] pending fill failed {r['args'].get('ticker')}: {e!r}")
            keep.append(r)
    _save_pending(keep)
    return opened


def _queue_pending(why: str, **args) -> dict:
    rows = _pending()
    tk, d, h = args["ticker"].upper(), (args.get("direction") or "LONG").upper(), (args.get("horizon") or "SHORT").upper()
    for r in rows:
        a = r["args"]
        if a["ticker"].upper() == tk and (a.get("direction") or "LONG").upper() == d and (a.get("horizon") or "SHORT").upper() == h:
            return r["stub"]
    stub = {"id": f"pending_{int(time.time() * 1000)}", "ticker": tk, "market": market_of(tk), "name": args.get("name") or tk,
            "entry_price": float(args["entry_price"]), "qty": float(args["qty"]),
            "notional": round(float(args["entry_price"]) * float(args["qty"]), 2), "status": "pending", "pending_reason": why,
            "source": args.get("source") or "Manual", "direction": d, "stop": args.get("stop"), "target_1": args.get("target_1"),
            "target_2": args.get("target_2"), "horizon": h}
    rows.append({"queued_at": time.time(), "args": args, "stub": stub})
    _save_pending(rows)
    print(f"[paper_trades] {tk} queued — {why}; will open when the market is tradable")
    return stub


def add_trade(ticker: str, entry_price: float, qty: float, *,
              source: str = "", name: str = "", direction: str = "LONG",
              stop: float | None = None, target_1: float | None = None,
              target_2: float | None = None, strategy_id: str | None = None,
              horizon: str = "SHORT", extra: dict | None = None) -> dict:
    """Opens a new paper position at `entry_price` (today's real market price —
    pass in whatever the dashboard/signal card showed at the moment you
    clicked 'paper trade this', so the entry is honest, not backfilled).

    direction/stop/target_1/target_2: the analyst's own levels from the
    signal card that opened this trade, if any (manual adds via the Paper
    Trade form won't have these — that's fine, auto-close just skips a
    trade with no levels set). When present, XANTHUM checks the live price
    against them on every load and auto-closes the trade the moment either
    is actually hit — same as a real stop/target order would, just
    simulated. direction is "LONG" (target above entry, stop below) or
    "SHORT" (target below entry, stop above)."""
    trades = _load()
    # 2026-10-03 duplicate guard: repeat scans on the same day used to open the same stock 2-3 times
    # (CLMT/TALO/FIG/WPP/IOVA/TIGO/TAK/WAY/PBR), inflating the track record. One OPEN position per
    # ticker+direction+horizon, and never two entries in the same ticker on the same day.
    _tk, _dir, _today = ticker.upper(), (direction or "LONG").upper(), datetime.now().strftime("%Y-%m-%d")
    for _t in trades:
        if _t.get("ticker") == _tk and (
                (_t.get("status") == "open" and (_t.get("direction") or "LONG") == _dir and (_t.get("horizon") or "SHORT") == horizon)
                or str(_t.get("entry_date", ""))[:10] == _today):
            return _t
    # 2026-10-11 trading-hours gate: no weekend / after-hours fills at stale prices (26 of 32 Bursa paper trades were).
    if os.environ.get("PAPER_HOURS_GATE", "1") == "1":
        _ok, _why = session_ok(ticker)
        if not _ok:
            return _queue_pending(_why, ticker=ticker, entry_price=entry_price, qty=qty, source=source, name=name,
                                  direction=direction, stop=stop, target_1=target_1, target_2=target_2,
                                  strategy_id=strategy_id, horizon=horizon, extra=extra)
    # 2026-10-10 stale-fill guard: lanes passed the CARD price (07:00 scan = last night's close). WPP 6 Aug:
    # card $20.61, stock opened $25.94 (gap) → paper "bought" at 20.61 → fake +25%. Now every US entry is
    # checked against the live Moomoo quote (regular / pre / after-hours); if it differs >1% the fill moves to
    # the live price and stop/targets keep the same % distance. Card price kept in `card_price`.
    fill_quality, card_price = "card price", None
    if ticker.upper().endswith(".KL"):
        try:                                    # Bursa: Yahoo's last trade (delayed but real) instead of a stale card price
            import yfinance as yf
            live = float(yf.Ticker(ticker.upper()).fast_info.last_price or 0) or None
            if live and entry_price and abs(live / float(entry_price) - 1) > 0.01:
                k = live / float(entry_price)
                card_price = round(float(entry_price), 4)
                stop = stop * k if stop else stop
                target_1 = target_1 * k if target_1 else target_1
                target_2 = target_2 * k if target_2 else target_2
                entry_price = live
                fill_quality = f"live Bursa price (card said {card_price})"
            elif live:
                fill_quality = "live Bursa price"
        except Exception:
            fill_quality = "card price (no live quote)"
    if not ticker.upper().endswith(".KL"):
        try:
            import moomoo_feed
            live, ses = moomoo_feed.live_price(ticker.upper())
            if not live and moomoo_feed.session() == "regular":
                # OpenD down: during the regular session Yahoo's last trade is still a real price
                import yfinance as yf
                live, ses = float(yf.Ticker(ticker.upper()).fast_info.last_price or 0) or None, "regular (Yahoo)"
            if live and entry_price and abs(live / float(entry_price) - 1) > 0.01:
                k = live / float(entry_price)
                card_price = round(float(entry_price), 4)
                stop = stop * k if stop else stop
                target_1 = target_1 * k if target_1 else target_1
                target_2 = target_2 * k if target_2 else target_2
                entry_price = live
                fill_quality = f"live {ses} price (card said {card_price})"
            elif live:
                fill_quality = f"live {ses} price"
        except Exception:
            fill_quality = "card price (no live quote)"
    trade = {
        "fill_quality": fill_quality,
        "card_price": card_price,
        # Was `pt_<millisecond timestamp>` alone — when the morning scan adds
        # several tickers back-to-back in the same loop, two calls landing in
        # the same millisecond got an IDENTICAL id. That collision then let
        # closing one trade silently inherit and corrupt another's price
        # (see close_trade() below / the server's exit-price lookup) — this
        # is what caused HUBS to close at FIG's price, TIGO at IOVA's price,
        # and VSAT at MMYT's price on 2026-08-18. A random suffix makes a
        # collision astronomically unlikely.
        "id": f"pt_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}",
        "ticker": ticker.upper(),
        "market": market_of(ticker),
        "name": name or ticker.upper(),
        "entry_price": round(float(entry_price), 4),
        "entry_date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "qty": round(float(qty), 6),
        "notional": round(float(entry_price) * float(qty), 2),
        "source": source or "Manual",
        "status": "open",
        "exit_price": None,
        "exit_date": None,
        "direction": (direction or "LONG").upper(),
        "stop": round(float(stop), 4) if stop else None,
        "target_1": round(float(target_1), 4) if target_1 else None,
        "target_2": round(float(target_2), 4) if target_2 else None,
        "close_reason": None,  # "target" | "stop" | None (manual/still open)
        # Which strategy_rank.py strategy produced this trade, if it came
        # from a quant-validated card — lets exit_review.py's by_strategy
        # breakdown actually mean something instead of always "n/a".
        "strategy_id": strategy_id,
        # "SHORT" = swing engine (3-20d), "LONG" = 3-6 month trend+catalyst (horizons.py).
        # Tracked, exited and graded completely separately.
        "horizon": (horizon or "SHORT").upper(),
        # Market regime at OPEN time (see market_regime.py), added
        # 2026-09-13 so Exit Review can later ask "did stops behave
        # differently in choppy vs trending markets" instead of blending
        # every regime's lessons into one global adjustment. "unknown" if
        # VIX couldn't be read at the moment this trade opened — a real,
        # honest bucket, not a guess at which regime it "probably" was.
        "regime": _current_regime_safe(),
    }
    # 2026-10-13: lane-specific fields (exit_rule, hold_days → sell_by) travel with the order, so a trade queued
    # overnight and filled at the next open still gets its time exit (lanes used to patch sell_by AFTER add_trade,
    # which never reached a queued entry).
    for k, v in (extra or {}).items():
        if k == "hold_days":
            trade["sell_by"] = (datetime.now() + timedelta(days=int(v))).strftime("%Y-%m-%d")
        else:
            trade[k] = v
    trades.append(trade)
    _save(trades)
    return trade


def _try_transition(t: dict, price: float) -> bool:
    """2026-10-19: before a LONG stop-loss close, weigh the evidence for keeping it as a long-term holding
    (transition.py). Returns True when the trade was converted (do NOT close it)."""
    try:
        import transition
        return transition.maybe_transition(t, float(price))
    except Exception as e:
        print(f"[paper_trades] transition check {t.get('ticker')}: {e!r}")
        return False


def _close_on(tk: str, day: str):
    """(close, date) of the last daily bar on or before `day`, only when `day` is at least 1 day in the past."""
    try:
        if day >= datetime.now().strftime("%Y-%m-%d"):
            return None
        import yfinance as yf
        start = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d")
        end = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        d = yf.download(tk, start=start, end=end, progress=False, auto_adjust=False)
        c = d["Close"]
        c = (c.iloc[:, 0] if hasattr(c, "columns") else c).dropna()
        if len(c):
            return float(c.iloc[-1]), c.index[-1].strftime("%Y-%m-%d")
    except Exception as e:
        print(f"[paper] close_on {tk} {day}: {e!r}")
    return None


def check_auto_close(live_prices: dict[str, float]) -> list[dict]:
    """Closes any open trade whose live price has actually crossed its
    stop or its nearest target (target_1, since that's what R:R on the
    signal card was measured against). Direction-aware: for a LONG, a
    target hit means price >= target and a stop hit means price <= stop;
    for a SHORT it's the reverse. Target is checked first — if both would
    somehow trigger on the same read (a stop wider than the target, or a
    huge gap), the favorable outcome only wins if it's the one actually
    reached; otherwise the stop (the more conservative read) wins.
    Returns the list of trades that were just closed by this call — empty
    if none were open, none had levels set, or none were hit yet."""
    trades = _load()
    closed_now = []
    changed = False
    for t in trades:
        if t["status"] != "open":
            continue
        if str(t.get("strategy_id") or "").startswith("daytrade:"):
            continue          # 2026-10-28: the day-trade lane (daytrade_lane.py) manages its own exits
        price = live_prices.get(t["ticker"])
        if price is None:
            continue
        target = t.get("target_1")
        stop = t.get("stop")
        if target is None and stop is None:
            continue
        long_dir = t.get("direction", "LONG") == "LONG"

        if t.get("sell_by"):
            # Bursa Watch trade: single exit — stop, target, or the sell-by date (before the report).
            hit_t = target is not None and price >= target
            hit_s = stop is not None and price <= stop
            late = str(t["sell_by"])[:10] <= datetime.now().strftime("%Y-%m-%d")
            if hit_s and not hit_t and _try_transition(t, price):
                changed = True
                continue
            if hit_t or hit_s or late:
                xd = datetime.now().strftime("%Y-%m-%d %H:%M")
                if late and not (hit_t or hit_s):
                    # 2026-11-30 (owner: "restore; but record what should have happened while the Mac slept"):
                    # an overdue time exit still sells at TODAY's price, and the rule exit (close of the sell-by
                    # date) is recorded next to it in `rule_exit` + `late_exit`.
                    hp = _close_on(t["ticker"], str(t["sell_by"])[:10])
                    if hp:
                        _q = float(t.get("qty") or 0)
                        t["late_exit"] = True
                        t["rule_exit"] = {"price": round(hp[0], 4), "date": hp[1], "reason": "time exit",
                                          "pnl": round((hp[0] - float(t["entry_price"])) * _q, 2),
                                          "note": "what the lane rule would have done — XANTHUM was offline on the sell-by date"}
                t.update(status="closed", exit_price=round(float(price), 4),
                         exit_date=xd,
                         close_reason="target" if hit_t else "stop" if hit_s else
                         ("sell-by date (before report)" if t.get("earnings_date")
                          else str(t.get("exit_rule") or "time exit").split(" · ")[0]))
                changed = True
                closed_now.append(dict(t))
            continue

        if t.get("horizon") == "LONG":
            # Long-term rule: NO scale-out at T1. Ride the trend; the stop is a
            # trailing 0.97x 50-day (ratcheted daily by horizons.refresh_trails),
            # plus a time stop. Target 2 (+5R) banks the whole position.
            t2 = t.get("target_2")
            hit_stop = stop is not None and price <= stop
            hit_t2 = t2 is not None and price >= t2
            try:
                import horizons
                if t.get("transition"):
                    import transition as _tr
                    timed = _tr.review_due(t)
                else:
                    timed = horizons.time_stop_due(t)
            except Exception:
                timed = False
            if hit_stop or hit_t2 or timed:
                _tx = " (long-term transition)" if t.get("transition") else ""
                t.update(status="closed", exit_price=round(float(price), 4),
                         exit_date=datetime.now().strftime("%Y-%m-%d %H:%M"),
                         close_reason=("trailing stop" if hit_stop else "target 2" if hit_t2 else
                                       ("review date" if t.get("transition") else "time stop")) + _tx)
                changed = True
                closed_now.append(dict(t))
            continue

        # Scale-out exit, added 2026-09-27 after a real backtest (5,712
        # trades, 88 large US stocks, 4 years, next-open fills, stop-first,
        # 0.1% round-trip costs): selling HALF at target 1, moving the stop
        # to breakeven and trailing the rest at 2× the initial stop distance
        # averaged +0.26R per trade vs +0.11R for the old "sell everything
        # at target 1" — same 45.6% win rate, winners just aren't capped.
        # EXIT_MODE=t1 in .env restores the old behavior.
        if (os.environ.get("EXIT_MODE", "scale").lower() == "scale" and not t.get("full_tp")
                and target is not None and stop is not None):
            entry = float(t["entry_price"])
            if not t.get("partial"):
                hit_t1 = price >= target if long_dir else price <= target
                if hit_t1:
                    t["partial"] = {"qty": round(float(t["qty"]) / 2, 6), "price": round(float(price), 4),
                                    "date": datetime.now().strftime("%Y-%m-%d %H:%M")}
                    t["initial_stop"] = stop
                    t["trail_pct"] = round(2 * abs(entry - stop) / entry, 4)
                    t["trail_extreme"] = float(price)
                    t["stop"] = round(max(stop, entry) if long_dir else min(stop, entry), 4)
                    changed = True
                    continue  # half banked; the rest keeps running
            else:
                ext = t.get("trail_extreme", price)
                ext = max(ext, price) if long_dir else min(ext, price)
                t["trail_extreme"] = ext
                trail = ext * (1 - t["trail_pct"]) if long_dir else ext * (1 + t["trail_pct"])
                new_stop = max(t["stop"], trail) if long_dir else min(t["stop"], trail)
                if new_stop != t["stop"]:
                    t["stop"] = round(new_stop, 4)
                    changed = True
                if (price <= t["stop"]) if long_dir else (price >= t["stop"]):
                    half = t["partial"]["qty"]
                    rest = float(t["qty"]) - half
                    # Blended exit so the existing P&L math (qty × (exit − entry))
                    # records exactly what the two fills actually made.
                    blended = (t["partial"]["price"] * half + price * rest) / float(t["qty"])
                    t.update(status="closed", exit_price=round(blended, 4),
                             exit_date=datetime.now().strftime("%Y-%m-%d %H:%M"),
                             close_reason="half at target 1 + trailing stop",
                             final_leg_price=round(float(price), 4))
                    changed = True
                    closed_now.append(dict(t))
                continue

        hit_target = target is not None and (price >= target if long_dir else price <= target)
        hit_stop = stop is not None and (price <= stop if long_dir else price >= stop)
        if not (hit_target or hit_stop):
            continue
        if hit_stop and not hit_target and long_dir and _try_transition(t, price):
            changed = True
            continue
        # Exit price fix, added 2026-09-05: this used to record the exit at
        # the target/stop LEVEL itself, not the actual live price that
        # triggered the close. On a clean touch that's the same number, but
        # on a gap (price jumps past target overnight, or blows through a
        # stop before the next check) it silently recorded a BETTER result
        # than what really happened — a real stop-market fill executes at
        # the actual traded price on a gap, not the stop level, so this was
        # quietly flattering P&L on exactly the trades where it mattered
        # most. Now records the real fetched `price`, which can be better
        # OR worse than the level depending on which way the gap ran — same
        # honesty standard as everywhere else in the ledger.
        exit_price = price
        t["status"] = "closed"
        t["exit_price"] = round(float(exit_price), 4)
        t["exit_date"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        t["close_reason"] = "target" if hit_target else "stop"
        changed = True
        closed_now.append(dict(t))
    if changed:
        _save(trades)
    return closed_now


def close_trade(trade_id: str, exit_price: float) -> dict | None:
    trades = _load()
    matches = [t for t in trades if t["id"] == trade_id]
    if len(matches) > 1:
        print(f"[paper_trades] WARNING: {len(matches)} trades share id {trade_id} "
              f"({[m['ticker'] for m in matches]}) — legacy id collision. Closing "
              f"only the first still-open one; re-run add_trade so future ids stay unique.")
    for t in trades:
        if t["id"] == trade_id and t["status"] == "open":
            t["status"] = "closed"
            if t.get("partial"):
                h = t["partial"]["qty"]
                exit_price = (t["partial"]["price"] * h + float(exit_price) * (float(t["qty"]) - h)) / float(t["qty"])
            t["exit_price"] = round(float(exit_price), 4)
            t["exit_date"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            t["close_reason"] = "manual"
            _save(trades)
            return t
    return None


DELETED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_trades_deleted.json")


def deleted_trades() -> list[dict]:
    try:
        with open(DELETED_FILE) as f:
            return json.load(f)
    except Exception:
        return []


def delete_trade(trade_id: str) -> bool:
    """2026-10-12: deleting no longer erases history. The trade leaves the book but is archived in
    paper_trades_deleted.json (with when it was deleted), and honest_record() still counts it — a record you
    can prune losers from isn't a record (33 US losers deleted by hand made the scan lane look 81% vs 47% real)."""
    trades = _load()
    gone = [t for t in trades if t["id"] == trade_id]
    trades = [t for t in trades if t["id"] != trade_id]
    # 2026-11-07 owner: deleted trades are erased for good — no archive is written any more.
    _save(trades)
    return bool(gone)


def honest_record() -> dict:
    """Closed-trade stats for the book AS IT IS and INCLUDING trades deleted by hand."""
    def stats(rows):
        rs = []
        for t in rows:
            try:
                if t.get("status") == "closed" and t.get("exit_price"):
                    r = float(t["exit_price"]) / float(t["entry_price"]) - 1
                    rs.append(-r if t.get("direction") == "SHORT" else r)
            except Exception:
                pass
        return {"closed": len(rs), "win_rate": round(100 * sum(r > 0 for r in rs) / len(rs)) if rs else None,
                "avg_pct": round(100 * sum(rs) / len(rs), 2) if rs else None}
    book, arch = _load(), deleted_trades()
    return {"book": stats(book), "with_deleted": stats(book + arch), "deleted": len(arch)}


def _days_held(entry_date: str, end_date: str | None = None) -> float:
    """Days between entry_date and end_date (or now, for still-open trades).
    Both dates are 'YYYY-MM-DD HH:MM' strings from add_trade/close_trade."""
    try:
        start = datetime.strptime(entry_date, "%Y-%m-%d %H:%M")
        end = datetime.strptime(end_date, "%Y-%m-%d %H:%M") if end_date else datetime.now()
        return round((end - start).total_seconds() / 86400, 1)
    except Exception:
        return 0.0


def mark_to_market(trades: list[dict], live_prices: dict[str, float]) -> dict:
    """Attaches live P&L to every trade (open: vs. current price, closed: vs.
    the recorded exit) and rolls up a portfolio-level summary. `live_prices`
    is {ticker: price}; a missing/None price leaves that trade's P&L as None
    rather than guessing. Realized (closed) and unrealized (open) P&L are kept
    separate — "if I'd followed every call" was blending both into one number,
    which hides whether the wins are locked in or still just on paper."""
    rows = []
    total_cost = total_value = 0.0
    realized_pnl = unrealized_pnl = 0.0
    realized_cost = unrealized_cost = 0.0
    wins = losses = 0
    for t in trades:
        cur = t["exit_price"] if t["status"] == "closed" else live_prices.get(t["ticker"])
        # Open trade with half already sold at target 1: value it as the
        # banked half + the running half at today's price.
        if t["status"] == "open" and cur and t.get("partial"):
            h = t["partial"]["qty"]
            cur = (t["partial"]["price"] * h + cur * (float(t["qty"]) - h)) / float(t["qty"])
        row = dict(t)
        row["market"] = t.get("market") or market_of(t.get("ticker"))
        row["days_held"] = _days_held(t["entry_date"], t.get("exit_date"))
        if cur:
            # A SHORT profits when price falls, not rises — sign flips the
            # raw move accordingly. LONG (the default, and every manually
            # added trade) is unaffected — this only changes anything for
            # trades opened with direction="SHORT".
            sign = -1 if t.get("direction") == "SHORT" else 1
            pnl_dollar = round(sign * (cur - t["entry_price"]) * t["qty"], 2)
            pnl_pct = round(sign * (cur - t["entry_price"]) / t["entry_price"] * 100, 2) if t["entry_price"] else 0
            row["current_price"] = round(cur, 4)
            row["pnl_dollar"] = pnl_dollar
            row["pnl_pct"] = pnl_pct
            total_cost += t["notional"]
            total_value += cur * t["qty"]
            if t["status"] == "closed":
                realized_pnl += pnl_dollar
                realized_cost += t["notional"]
                if pnl_dollar > 0:
                    wins += 1
                else:
                    losses += 1
            else:
                unrealized_pnl += pnl_dollar
                unrealized_cost += t["notional"]
        else:
            row["current_price"] = None
            row["pnl_dollar"] = None
            row["pnl_pct"] = None
        rows.append(row)

    closed_n = wins + losses
    total_pnl = realized_pnl + unrealized_pnl
    summary = {
        "total_trades": len(trades),
        "open_trades": sum(1 for t in trades if t["status"] == "open"),
        "closed_trades": closed_n,
        "total_cost_basis": round(total_cost, 2),
        "total_current_value": round(total_value, 2),
        "total_pnl_dollar": round(total_pnl, 2),
        "total_pnl_pct": round(total_pnl / total_cost * 100, 2) if total_cost else 0,
        # Realized: locked in by an actual "close at market" click. Unrealized:
        # still open, marked to the live price — can still move either way.
        "realized_pnl_dollar": round(realized_pnl, 2),
        "realized_pnl_pct": round(realized_pnl / realized_cost * 100, 2) if realized_cost else 0,
        "unrealized_pnl_dollar": round(unrealized_pnl, 2),
        "unrealized_pnl_pct": round(unrealized_pnl / unrealized_cost * 100, 2) if unrealized_cost else 0,
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / closed_n * 100, 1) if closed_n else None,
        "loss_rate": round(losses / closed_n * 100, 1) if closed_n else None,
    }
    # newest first
    rows.sort(key=lambda r: r["entry_date"], reverse=True)
    return {"trades": rows, "summary": summary}


def refresh_conviction(ticker: str, conviction: int, rating: str) -> int:
    """Daily conviction refresh, added 2026-09-09: the conviction shown on a
    paper trade used to be frozen forever at whatever it was the moment the
    trade was opened (parsed out of the `source` string, e.g. "LONG signal,
    conviction 7/10") — a trade opened three weeks ago still showed that same
    number even though the setup may have completely changed since. This
    updates EVERY open paper trade for `ticker` with a fresh
    `current_conviction`/`current_rating`/`conviction_updated_at`, called once
    a day by paper_watcher.py's daily refresh loop — never touches the
    original entry-time `source` field, which stays as the honest historical
    record of what the trade was opened on. Returns how many trades were
    updated (0 if none open for this ticker)."""
    trades = _load()
    n = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    for t in trades:
        if t.get("ticker") == ticker.upper() and t.get("status") == "open":
            t["current_conviction"] = conviction
            t["current_rating"] = rating
            t["conviction_updated_at"] = now
            n += 1
    if n:
        _save(trades)
    return n


def _conviction_of(source: str | None) -> int | None:
    m = re.search(r"conviction (\d+)/10", source or "", re.I)
    return int(m.group(1)) if m else None


def _current_conviction_of(t: dict) -> int | None:
    """The conviction a trade should actually be bucketed by: the refreshed
    `current_conviction` (set by refresh_conviction() above, once a day,
    right up until the trade closes) if the trade ever got refreshed, else
    fall back to the original entry-time value parsed out of `source`.

    Added 2026-09-17: category_breakdown() and conviction_calibration()
    used to call _conviction_of(t['source']) directly, which only ever sees
    the conviction a trade shipped with the DAY IT WAS OPENED — frozen
    forever after that, even though refresh_conviction() has been updating
    current_conviction on open trades daily since 2026-09-09. A trade
    opened at conviction 5 that got refreshed up to 9 before it closed was
    still being bucketed under "≤5 (low)" in the win-rate breakdown —
    exactly the "I have more than 3 conviction 8-10 but there's still only
    3" bug reported. current_conviction is only ever set on OPEN trades and
    is never cleared at close time, so it survives into the closed record
    unchanged — safe to read here."""
    # REVERSED 2026-09-27 per direct feedback ("a conviction can change from
    # 8 to 7 after the paper trade opens — that's cheating, how would the
    # data be real"). Correct: bucketing a trade's win/loss by a conviction
    # that was refreshed WHILE the trade was already running is lookahead
    # bias — a trade drifting into profit tends to get re-rated up, a loser
    # down, so the high-conviction buckets looked better than the engine
    # ever actually was at the moment you'd have acted. Win-rate stats now
    # use ONLY the conviction the card had when the trade was opened (frozen
    # in `source`). current_conviction is still stored and shown as
    # "now X/10", but it never feeds the scoreboard again.
    return _conviction_of(t.get("source"))


def _conviction_bucket(conviction: int | None) -> str:
    c = conviction
    if c is None:
        return "Unknown"
    if c >= 8:
        return "8-10 (high)"
    if c >= 6:
        return "6-7 (medium)"
    return "≤5 (low)"


def _lane_label(t: dict) -> str | None:
    """2026-10-08: lane-based trades (catalyst / voices / strategy search / Bursa / Grok) were lumped into
    'Manual entry' and 'Unknown' conviction. Name them by their real lane."""
    sid = str(t.get("strategy_id") or "")
    src = str(t.get("source") or "").lower()
    if sid.startswith("catalyst:sympathy"):
        return "Sector play"
    if sid.startswith("catalyst:"):
        return "Insider signal"
    if sid.startswith("search:"):
        return "Strategy Search"
    if sid.startswith("grok:"):
        return "Grok analyst"
    if "voice" in src or "serenity" in src:
        return "Notable Voices"
    if src.startswith("bursa watch"):
        return "Bursa Watch"
    return None


def _origin_of(source: str | None) -> str:
    s = (source or "").lower()
    if "morning scan" in s:
        return "Morning Scan (auto)"
    if "signal, conviction" in s:
        return "Paper trade this (from a signal card)"
    for key, lab in (("insider signal", "Insider signal"), ("catalyst play", "Insider signal"), ("voice", "Notable Voices"), ("serenity", "Notable Voices"),
                     ("bursa watch", "Bursa Watch"), ("strategy search", "Strategy Search"), ("grok", "Grok analyst")):
        if key in s:
            return lab
    if s.strip() in ("manual", "manual entry"):
        return "Manual entry"
    return "Auto (other)"          # 2026-10-09: nothing is 'Manual' unless the owner typed it


CATEGORY_LABEL = {"bins": "Bursa director buying (untested)", "b52": "Bursa 52-week high (short-term)", "b52lt": "Bursa long-term (6 months)", "pre": "Pre-earnings (Bursa Watch)", "swing": "Swing (Morning Scan)", "insider": "Insider",
                  "news": "News / catalyst", "voices": "Notable Voices", "search": "Strategy Search",
                  "grok": "Grok analyst", "manual": "Manual", "edge": "US edge", "zone": "🧪 Buy zone (TRIAL)", "wide": "Whole-market setups (untested outside top 1,000)",
                  "data": "Swing data lane (untested setups)",
                  "wire": "Press wire news (untested)", "miss": "Missed movers next day (untested)",
                  "follow": "Insider / followed top 3 (untested)",
                  "daytrade": "Insider & catalyst day trade (backfilled + live)"}


def category_of(t: dict) -> str:
    """2026-10-13 (owner: "categorise paper trades: pre-earnings / swing / insider / news").
    Same rules as the Paper Trade page's Category filter (webui laneOf)."""
    sid, src = str(t.get("strategy_id") or "").lower(), str(t.get("source") or "").lower()
    if "bursa watch" in src:
        return "pre"
    if sid == "bursa52w":
        return "b52"
    if sid == "bursa52w_lt":
        return "b52lt"
    if sid == "bursains":
        return "bins"
    if sid.startswith("grok:"):
        return "grok"
    if sid.startswith("daytrade:"):
        return "daytrade"
    if sid.startswith(("catalyst:insider", "catalyst:activist", "catalyst:footprint")) or src.startswith("insider signal"):
        return "insider"
    if sid.startswith("catalyst:") or src.startswith(("catalyst play", "sector play", "policy")):
        return "news"
    if sid.startswith("search:"):
        return "search"
    if sid.startswith("edge:"):
        return "edge"
    if sid.startswith("wide:"):
        return "wide"
    if sid.startswith("zone:"):
        return "zone"
    if sid == "scan:data":
        return "data"
    if sid.startswith("wire:"):
        return "wire"
    if sid.startswith("miss:"):
        return "miss"
    if sid.startswith("follow:"):
        return "follow"
    if "voice" in src or "serenity" in src:
        return "voices"
    if src.strip() in ("manual", "manual entry"):
        return "manual"
    return "swing"


def by_horizon(trades: list[dict], horizon: str = "SHORT") -> list[dict]:
    """SHORT = swing engine (default for every stat, incl. old trades with no tag); LONG = 3-6 month."""
    h = (horizon or "SHORT").upper()
    if h == "ALL":
        return trades
    if h == "SHORT":      # 2026-11-04: "LT" (Bursa long-term lane, plain stop/time exit) counts with the normal book
        return [t for t in trades if (t.get("horizon") or "SHORT").upper() in ("SHORT", "LT")]
    return [t for t in trades if (t.get("horizon") or "SHORT").upper() == h]


def category_breakdown(trades: list[dict] | None = None, horizon: str = "SHORT") -> dict:
    """Win rate broken down by direction, where the trade came from, and the
    conviction score it shipped with — pure arithmetic over CLOSED trades
    only, no LLM call involved. This is the honest, fast way to find out
    which kind of setup is actually losing money (e.g. "SHORT calls are
    only winning 30% of the time" or "conviction 8-10 isn't actually
    outperforming 6-7") instead of guessing, or waiting on TradingAgents'
    own reflection memory, which only ever looks back at the SAME ticker
    and can't generalize a pattern across your whole trading history."""
    trades = by_horizon(trades if trades is not None else _load(), horizon)
    closed = [t for t in trades if t["status"] == "closed" and t.get("exit_price") is not None]

    def _pnl(t: dict) -> float:
        sign = -1 if t.get("direction") == "SHORT" else 1
        return sign * (t["exit_price"] - t["entry_price"]) * t["qty"]

    def _bump(groups: dict, key: str, pnl: float, t: dict | None = None) -> None:
        g = groups.setdefault(key, {"wins": 0, "losses": 0, "trades": 0, "total_pnl": 0.0, "items": []})
        if t is not None:      # 2026-10-11: the trades behind each row, so the UI can expand a row in place
            g["items"].append({"ticker": t.get("ticker"), "direction": t.get("direction", "LONG"),
                               "entry_date": t.get("entry_date"), "exit_date": t.get("exit_date"),
                               "entry_price": t.get("entry_price"), "exit_price": t.get("exit_price"),
                               "qty": t.get("qty"), "pnl": pnl, "close_reason": t.get("close_reason"),
                               "source": t.get("source"), "conviction": _current_conviction_of(t)})
        g["trades"] += 1
        g["total_pnl"] += pnl
        if pnl > 0:
            g["wins"] += 1
        else:
            g["losses"] += 1

    by_direction: dict = {}
    by_category: dict = {}
    by_origin: dict = {}
    by_conviction: dict = {}
    for t in closed:
        pnl = round(_pnl(t), 2)
        _bump(by_direction, t.get("direction", "LONG"), pnl, t)
        _bump(by_category, CATEGORY_LABEL.get(category_of(t), "Other"), pnl, t)
        _bump(by_origin, _lane_label(t) or _origin_of(t.get("source")), pnl, t)
        _cb = _conviction_bucket(_current_conviction_of(t))
        _bump(by_conviction, (f"No score ({_lane_label(t) or _origin_of(t.get('source'))})" if _cb == "Unknown" else _cb), pnl, t)

    def _finish(groups: dict) -> list[dict]:
        out = []
        for key, g in groups.items():
            wr = round(g["wins"] / g["trades"] * 100, 1) if g["trades"] else None
            out.append({"key": key, "trades": g["trades"], "wins": g["wins"],
                        "losses": g["losses"], "win_rate": wr,
                        "total_pnl": round(g["total_pnl"], 2),
                        "items": sorted(g.get("items", []), key=lambda x: str(x.get("exit_date") or ""), reverse=True)})
        out.sort(key=lambda r: r["trades"], reverse=True)
        return out

    return {
        "by_direction": _finish(by_direction),
        "by_category": _finish(by_category),
        "by_origin": _finish(by_origin),
        "by_conviction": _finish(by_conviction),
        "closed_trades_analyzed": len(closed),
    }


CALIBRATION_MIN_TRADES = 5  # below this, a win rate is noise, not a real read


def conviction_calibration(trades: list[dict] | None = None, horizon: str = "SHORT") -> dict:
    """Per-exact-conviction-value (1-10) win rate over closed trades —
    'when the engine said 8/10, was it actually right X% of the time?'

    Added 2026-09-13 as the honest follow-through on the project's own
    self-improvement claim: category_breakdown() above already buckets
    into ranges (8-10/6-7/<=5); this is the finer-grained version, one row
    per conviction number, specifically so a claim like 'conviction 9 wins
    more than conviction 7' can be checked against real numbers instead of
    assumed. Any conviction value with fewer than CALIBRATION_MIN_TRADES
    closed trades is still listed (so it's visible you're building
    toward a real sample) but flagged as not-yet-reliable rather than
    shown as if it were a settled win rate.

    2026-09-17: now reads a trade's REFRESHED conviction (current_conviction,
    see _current_conviction_of() above) when one exists, not just the
    original entry-time value baked into `source` — see that helper's
    docstring for why."""
    trades = by_horizon(trades if trades is not None else _load(), horizon)
    closed = [t for t in trades if t["status"] == "closed" and t.get("exit_price") is not None]

    def _pnl(t: dict) -> float:
        sign = -1 if t.get("direction") == "SHORT" else 1
        return sign * (t["exit_price"] - t["entry_price"]) * t["qty"]

    by_value: dict[int, dict] = {}
    for t in closed:
        conv = _current_conviction_of(t)
        if conv is None:
            continue
        g = by_value.setdefault(conv, {"wins": 0, "losses": 0, "trades": 0, "total_pnl": 0.0})
        pnl = round(_pnl(t), 2)
        g["trades"] += 1
        g["total_pnl"] += pnl
        if pnl > 0:
            g["wins"] += 1
        else:
            g["losses"] += 1

    # Convictions that only have OPEN trades so far (e.g. 7/10) used to be left
    # out of the table entirely — list them with 0 closed and the open count.
    open_by: dict[int, int] = {}
    for t in trades:
        if t["status"] == "open":
            c = _current_conviction_of(t)
            if c is not None:
                open_by[c] = open_by.get(c, 0) + 1
                by_value.setdefault(c, {"wins": 0, "losses": 0, "trades": 0, "total_pnl": 0.0})
    rows = []
    for conv in sorted(by_value.keys(), reverse=True):
        g = by_value[conv]
        reliable = g["trades"] >= CALIBRATION_MIN_TRADES
        win_rate = round(g["wins"] / g["trades"] * 100, 1) if g["trades"] else None
        rows.append({
            "conviction": conv,
            "trades": g["trades"],
            "wins": g["wins"],
            "losses": g["losses"],
            "win_rate": win_rate,
            "total_pnl": round(g["total_pnl"], 2),
            "reliable": reliable,
            "open": open_by.get(conv, 0),
        })

    return {"rows": rows, "min_trades_for_reliable": CALIBRATION_MIN_TRADES,
            "closed_trades_analyzed": len(closed)}
