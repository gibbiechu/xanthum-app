"""
paper_watcher.py — background loop that watches your OPEN PAPER TRADES and
pushes a Telegram alert the moment one auto-closes (hits its target or its
stop), instead of that only happening silently the next time someone
happens to open the Paper Trade tab.

This closes the other half of "XANTHUM must keep record of the stocks I buy
and make sure I receive the signal when to sell": position_watcher.py
already does this for your REAL MooMoo holdings (support/resistance touch +
a real BUY/HOLD/SELL rating, pushed to the "levels" bot). This module does
the equivalent for the paper-trade ledger XANTHUM itself manages — the
record of "stocks bought" that live entirely inside XANTHUM rather than in
a broker account. paper_trades.py already has the auto-close logic
(check_auto_close); the only thing missing was a background loop that
actually calls it on a timer and tells you when it fires, rather than it
only running reactively when paper_payload() happens to be requested by a
page load.

No-op if the "levels" bot isn't configured in .env, or if there are no open
paper trades right now. Fails soft — one bad price fetch never kills the
loop.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime

INTERVAL_S = int(os.environ.get("PAPER_WATCH_INTERVAL_MIN", "5")) * 60
DIGEST_TIME = os.environ.get("DAILY_DIGEST_TIME", "17:00")  # local server time, HH:MM 24h — reuses the same setting position_watcher.py's daily digest uses

_started = False
_last_conviction_date = None  # date() the daily conviction refresh last ran
_last_self_improve_date = None  # date() the daily self-improve pass last ran
SELF_IMPROVE_TIME = os.environ.get("SELF_IMPROVE_TIME", "17:30")  # after the conviction refresh


def _format_close(t: dict) -> str:
    entry = t.get("entry_price") or 0
    exit_price = t.get("exit_price") or 0
    qty = t.get("qty") or 0
    long_dir = t.get("direction", "LONG") == "LONG"
    pnl = (exit_price - entry) * qty if long_dir else (entry - exit_price) * qty
    pnl_pct = ((exit_price - entry) / entry * 100) if (entry and long_dir) else \
              ((entry - exit_price) / entry * 100) if entry else 0
    if t.get("horizon") == "LONG":
        hit = {"trailing stop": "🛑 LONG-TERM TRAIL STOP", "target 2": "🎯 LONG-TERM TARGET",
               "time stop": "⏱ LONG-TERM TIME STOP"}.get(t.get("close_reason"), "LONG-TERM EXIT")
    else:
        hit = None
    # 2026-10-18: every non-target close (time exits, news-pop exits, rotations, gains) was sent as "🛑 STOP HIT —
    # stop reached, cut the loss" (NOC +4.9%, REAL +12.2%). Label by the real close reason.
    cr = str(t.get("close_reason") or "").lower()
    if cr.startswith("target"):
        hit, verdict = hit or "🎯 TARGET HIT", "SELL now — target reached, lock it in"
    elif cr == "stop" or cr.startswith("stop") or "trailing" in cr:
        hit, verdict = hit or "🛑 STOP HIT", "SELL now — stop reached, cut the loss"
    else:
        tag = "✅" if pnl > 0 else ("➖" if pnl == 0 else "🔻")
        hit = hit or f"{tag} CLOSED ({t.get('close_reason') or 'exit'})"
        verdict = f"Exit rule: {t.get('close_reason') or 'exit'} — {'in profit' if pnl > 0 else 'flat' if pnl == 0 else 'small loss'}"
    return (
        f"{hit} — {t.get('ticker')}\n"
        f"Entry {entry:,.2f} → Exit {exit_price:,.2f}  ({pnl_pct:+.1f}%, {pnl:+,.2f} on {qty:g} sh)\n"
        f"Rating: {verdict}\n"
        f"This was a paper trade — auto-closed in XANTHUM's ledger, not a real order. "
        f"If you're holding the real thing too, this is your cue to check it."
    )


def _conviction_refresh_due(now) -> bool:
    global _last_conviction_date
    if _last_conviction_date == now.date():
        return False
    return now.strftime("%H:%M") >= DIGEST_TIME


def _daily_conviction_refresh(tickers: list[str]) -> None:
    """Re-rates every open paper trade's ticker once a day and writes the
    fresh conviction/rating back onto the trade (see
    paper_trades.refresh_conviction). Reuses today's already-paid-for AI
    debate via debate_cache when one exists (free), same pattern as
    position_watcher.py's daily digest for real MooMoo holdings — this is
    the paper-trade equivalent, since paper trades previously never got a
    conviction refresh at all after opening."""
    global _last_conviction_date
    import analysis
    import paper_trades as pt
    from atlas_bridge import get_stock_data
    try:
        import debate_cache
        today = datetime.now().strftime("%Y-%m-%d")
    except Exception:
        debate_cache = None
        today = None

    for tk in tickers:
        try:
            chart = get_stock_data(tk)
            cached_ta = debate_cache.get(tk, today) if debate_cache else None
            review = analysis.position_review({"ticker": tk, "pnl_pct": 0}, chart=chart,
                                              ta=cached_ta, intel=None)
            rating = review.get("rating") or "HOLD"
            # Maps the 5-tier rating onto the same 1-10 conviction scale the
            # rest of the app uses, so this reads consistently next to the
            # entry-time conviction — an approximation of the qualitative
            # rating, not a re-run of build_signal_card's own math.
            conviction = {"STRONG BUY": 9, "BUY": 7, "HOLD": 5,
                         "SELL": 3, "STRONG SELL": 1}.get(rating, 5)
            pt.refresh_conviction(tk, conviction, rating)
        except Exception as e:
            print(f"[paper_watcher] conviction refresh failed for {tk}: {e}")
    _last_conviction_date = datetime.now().date()


def _self_improve_due(now) -> bool:
    global _last_self_improve_date
    if _last_self_improve_date == now.date():
        return False
    return now.strftime("%H:%M") >= SELF_IMPROVE_TIME


def _daily_self_improve() -> None:
    """The automatic half of the self-improvement loop, added 2026-09-10 —
    without this, Exit Review + auto_tune only ever ran when someone
    remembered to click the button in Strategy Lab. Once a day: re-runs
    Quant Rank fresh (so the strategy bench/activate table reflects the
    latest data, same as clicking 'Run Quant Rank'), then runs Exit Review
    over the latest closed trades and feeds the result into auto_tune.py.
    Both are pure backtests/arithmetic — zero LLM cost — so running this
    daily, unattended, doesn't touch your API budget. Every change it
    applies still lands in auto_tune_log.json with the evidence, so it's
    inspectable after the fact even though nobody had to click anything."""
    global _last_self_improve_date
    try:
        # 2026-10-11: this builds the US scan universe (300 Yahoo lookups). It ran in EVERY terminal — Malaysia and
        # Hong Kong ranked US stocks for nothing and tripled the Yahoo load. US terminal only.
        if os.environ.get("XANTHUM_MARKET", "US") == "US":
            from scanner import run_scan
            import strategy_rank
            universe = run_scan(dry_run=False)["universe"]
            strategy_rank.rank_universe(universe)
    except Exception as e:
        print(f"[paper_watcher] daily quant rank refresh failed: {e}")

    # Monthly walk-forward re-test of the scan rules (walkforward.py). New
    # settings are adopted only if they beat the current ones out-of-sample.
    try:
        import time as _t, walkforward
        age = _t.time() - walkforward.OUT.stat().st_mtime if walkforward.OUT.exists() else 1e9
        if age > 30 * 86400:
            res = walkforward.run()
            dec = walkforward.apply_if_better(res)
            print(f"[paper_watcher] monthly walk-forward: {dec['reason']}")
            try:
                import telegram_bridge
                telegram_bridge.send("levels", f"🧪 Monthly re-test of the scan rules on 2 years of data: {dec['reason']}. "
                                               f"Settings now: {dec['params']}")
            except Exception:
                pass
    except Exception as e:
        print(f"[paper_watcher] walk-forward re-test failed: {e!r}")

    # Monthly technical-strategy hunt (strategy_hunt.py): reports honestly whether ANY setup
    # reaches a 70% out-of-sample win rate with positive expectancy. Never changes live rules itself.
    try:
        import time as _t2, strategy_hunt
        age = _t2.time() - strategy_hunt.OUT.stat().st_mtime if strategy_hunt.OUT.exists() else 1e9
        if age > 30 * 86400:
            r = strategy_hunt.run()
            w70 = (r.get("walkforward_win70") or {}).get("oos", {})
            msg = ("🔎 Monthly strategy hunt: tested %d setups on %d stocks. " % (r["combos_tested"], r["stocks"]) +
                   ("A 70%%-win setup held up out-of-sample: %s" % w70 if w70.get("n") else
                    "No setup reached a 70%% win rate out-of-sample while still making money. Live rules unchanged."))
            import telegram_bridge
            telegram_bridge.send("levels", msg + "\n⚠ Analysis only — not financial advice.")
    except Exception as e:
        print(f"[paper_watcher] strategy hunt failed: {e!r}")

    try:
        import exit_review
        import auto_tune
        report = exit_review.review()
        changes = auto_tune.apply_exit_review(report)
        if changes:
            print(f"[paper_watcher] self-improve: applied {len(changes)} change(s) — "
                 + "; ".join(f"{c['lever']}: {c['before']}→{c['after']}" for c in changes))
        else:
            print("[paper_watcher] self-improve: ran, no changes met the evidence bar today")
    except Exception as e:
        print(f"[paper_watcher] daily exit review / auto-tune failed: {e}")

    _last_self_improve_date = datetime.now().date()


def run_once() -> None:
    import paper_trades as pt
    try:
        pt.fill_pending()                       # 2026-10-11: queued entries open once their market is tradable
    except Exception as e:
        print(f"[paper_watcher] fill_pending failed: {e!r}")
    trades = pt.list_trades()
    tickers = sorted({t["ticker"] for t in trades if t["status"] == "open"})

    # Daily conviction refresh — runs regardless of whether Telegram is
    # configured, since this just updates the ledger (paper_trades.json),
    # it doesn't send anything. Added 2026-09-09.
    if tickers and _conviction_refresh_due(datetime.now()):
        try:
            _daily_conviction_refresh(tickers)
        except Exception as e:
            print(f"[paper_watcher] daily conviction refresh failed: {e}")

    # Daily self-improvement pass — also runs regardless of Telegram config,
    # for the same reason as the conviction refresh above: it only writes to
    # local files (strategy_rank.json, auto_tune.json), it never sends
    # anything. Runs once/day at SELF_IMPROVE_TIME, independent of whether
    # you have any open paper trades right now (unlike the conviction
    # refresh, which needs open trades to have anything to refresh).
    if _self_improve_due(datetime.now()):
        try:
            _daily_self_improve()
        except Exception as e:
            print(f"[paper_watcher] daily self-improve pass failed: {e}")

    import telegram_bridge
    if not telegram_bridge.configured("paper"):
        return
    if not tickers:
        return
    try:
        from server import paper_live_prices
        prices = paper_live_prices(tickers)
    except Exception as e:
        print(f"[paper_watcher] price fetch failed: {e}")
        return
    if not prices:
        return
    try:
        import horizons
        allt = pt.list_trades()
        if horizons.refresh_trails(allt):
            pt._save(allt)
    except Exception as e:
        print(f"[paper_watcher] long trail refresh failed (non-fatal): {e!r}")
    try:
        closed = pt.check_auto_close(prices)
    except Exception as e:
        print(f"[paper_watcher] check_auto_close failed: {e}")
        return
    pm_sent = False
    if closed:
        try:
            import post_mortem
            post_mortem.run(new_only=True, notify=True)   # why it won/lost → Telegram + learning
            pm_sent = True
        except Exception as e:
            print(f"[paper_watcher] post-mortem failed (non-fatal): {e!r}")
    # 2026-10-18: every close sent TWO messages (🛑 STOP HIT + ❌ POST-MORTEM). The post-mortem already says the exit,
    # % and reason → the plain close alert is only sent when the post-mortem could not run.
    for t in ([] if pm_sent else closed):
        try:
            telegram_bridge.send("paper", _format_close(t))
        except Exception as e:
            print(f"[paper_watcher] alert send failed for {t.get('ticker')}: {e}")


def _loop():
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[paper_watcher] loop error: {e}")
        time.sleep(INTERVAL_S)


def start():
    """Safe to call multiple times — only the first call starts the thread.

    Changed 2026-09-09: this used to be a no-op unless the 'levels' Telegram
    bot was configured, on the assumption its only job was sending alerts.
    Now that it also runs the daily conviction refresh (paper_trades.json
    gets updated regardless of whether Telegram exists), the loop always
    starts — the Telegram-specific parts inside run_once() still check
    telegram_bridge.configured() themselves and simply skip sending if it
    isn't set up."""
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[paper_watcher] started — checking open paper trades every {INTERVAL_S // 60} min, "
         f"daily conviction refresh at {DIGEST_TIME}")
