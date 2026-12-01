"""
position_watcher.py — background loop that watches your REAL MooMoo holdings
and pushes Telegram alerts when:
  1. price touches a support/resistance level on something you hold
  2. new news shows up for something you hold
  3. once a day, regardless of #1 — a full rating check-in on every holding
  4. you're sitting on a real gain AND the rating just turned SELL/STRONG
     SELL — checked every INTERVAL_S minutes, not once a day (see below)

#3 exists because #1 has a real blind spot: it only fires when price crosses
a specific support/resistance line. A position that just grinds lower
without ever cleanly touching a discrete level — the "why did XANTHUM never
tell me to sell before I was down big on this one" case — could sit with a
SELL/STRONG SELL rating for days without ever triggering a level-touch
alert. The daily digest runs the same real rating on every open position
once a day no matter what price is doing, worst-rated first, so a slow
bleed can't hide between level touches.

This is a notification-only watcher — it reads your positions (read-only,
same as everything else in moomoo_bridge.py) and sends you a message. It
never places, modifies, or suggests an automated order; "consider selling"
in the alert text is exactly that, a nudge to go look and decide yourself,
the same posture as every other XANTHUM output.

No-op (does nothing, costs nothing) if TELEGRAM_BOT_TOKEN/CHAT_ID aren't set
in .env, or if you hold nothing right now — fails soft throughout, a bad
fetch on one ticker never kills the loop for the rest.

Stricter engine, added 2026-09-05: #4's SELL/STRONG SELL rating used to come
from analysis.position_review()'s crude keep-vs-concern count with the AI
debate always excluded (ta=None), so a real-money "sell now" nudge could
fire off a single noisy technical reading with zero LLM cross-check — while
the buy side (Morning Scan) already requires debate agreement AND a
conviction floor. Closed that gap two ways, at no extra API cost: (1) reuses
today's already-paid-for debate from debate_cache when one exists for that
ticker, folding real AI agreement into the same score; (2) requires the
SELL/STRONG SELL rating to hold across SELL_CONFIRM_CHECKS consecutive
checks (not just one) before the profit-protect alert actually fires.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime

TOUCH_PCT = float(os.environ.get("LEVEL_TOUCH_PCT", "0.5"))  # % distance counted as "touching" a level
ALERT_COOLDOWN_S = int(os.environ.get("LEVEL_ALERT_COOLDOWN_MIN", "240")) * 60  # don't re-alert same level for 4h
NEWS_COOLDOWN_S = int(os.environ.get("NEWS_ALERT_COOLDOWN_MIN", "60")) * 60
INTERVAL_S = int(os.environ.get("POSITION_WATCH_INTERVAL_MIN", "15")) * 60
DIGEST_TIME = os.environ.get("DAILY_DIGEST_TIME", "17:00")  # local server time, HH:MM 24h
# "Price rises, I'm up money, then it drops the next day before I sold" is a
# timing problem, not an accuracy problem — the daily digest only checks once
# at DIGEST_TIME, which is too late if the reversal shows up mid-day. This
# runs on the SAME 15-min cadence as the level-touch check instead: the
# moment a position is sitting on a real gain AND the rating has already
# flipped to SELL/STRONG SELL (overbought RSI, broken trend, whatever
# tripped it), it pushes a "lock this in" alert right then — not at 5pm,
# not tomorrow.
PROFIT_PROTECT_MIN_GAIN_PCT = float(os.environ.get("PROFIT_PROTECT_MIN_GAIN_PCT", "3"))
PROFIT_ALERT_COOLDOWN_S = int(os.environ.get("PROFIT_ALERT_COOLDOWN_MIN", "240")) * 60

# Stricter engine, added 2026-09-05: the rating that drives BOTH the
# level-touch "sell?" line and the profit-protect alert came from
# analysis.position_review()'s score (len(keep) - len(concern), a crude
# unweighted count) with `ta=None` ALWAYS — meaning these real-money sell
# nudges never got the AI debate cross-check the buy side now requires
# (min conviction 6 + confluence agreement). Two changes to close that gap
# without adding new LLM cost:
#   1. Reuse today's debate from debate_cache if the morning scan (or a
#      Research lookup) already ran one on this ticker today — free, since
#      it's already been paid for; folds the same AI cross-check into the
#      score analysis.position_review() computes.
#   2. Require the SELL/STRONG SELL rating to hold on 2 CONSECUTIVE checks
#      (one INTERVAL_S apart, ~30 min by default) before firing the
#      profit-protect alert — a single noisy tick can no longer trigger a
#      "sell now" message on its own.
SELL_CONFIRM_CHECKS = int(os.environ.get("SELL_CONFIRM_CHECKS", "2"))

# Adaptive holding engine (2026-09-28, v3): no single rule decides anymore.
# holding_engine.review() stacks trend, momentum, volatility trail, insider
# Form 4s, options, news, Voices, analysts and today's debate, with weights
# learned from how each lens actually performed. Cached 60 min per ticker so
# the 15-minute loop doesn't hammer the data sources.
_ENGINE_CACHE: dict = {}
_ENGINE_TTL_S = 3600
_VERDICT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "holding_verdicts.json")
_RATING_OF = {"ADD": "STRONG BUY", "HOLD": "HOLD", "TRIM": "SELL", "SELL": "STRONG SELL"}


def _json_rw(path, data=None):
    import json
    try:
        if data is None:
            with open(path) as f:
                return json.load(f)
        with open(path, "w") as f:
            json.dump(data, f, indent=1)
    except Exception:
        return {}


def apply_giveback(review: dict) -> dict:
    """(name kept for callers) Runs the adaptive holding engine and folds its
    verdict + reasons into the position review. Mutates and returns it."""
    tk, price, pnl = review.get("ticker"), review.get("price"), review.get("pnl_pct")
    if not tk:
        return review
    entry = price / (1 + pnl / 100) if price and pnl is not None else None
    now = time.time()
    hit = _ENGINE_CACHE.get(tk)
    if hit and now - hit[0] < _ENGINE_TTL_S:
        eng = hit[1]
    else:
        try:
            import holding_engine
            eng = holding_engine.review(tk, entry=entry, pnl_pct=pnl)
        except Exception as e:
            print(f"[position_watcher] holding_engine failed for {tk}: {e!r}")
            return review
        _ENGINE_CACHE[tk] = (now, eng)
    if eng.get("error"):
        return review
    review["engine"] = eng
    review["action"] = eng["verdict"]
    review["rating"] = _RATING_OF.get(eng["verdict"], review.get("rating"))
    review["concern"] = eng.get("risk", []) + eng.get("top_against", []) + list(review.get("concern") or [])
    review["keep"] = eng.get("top_for", []) + list(review.get("keep") or [])
    # verdict CHANGE into TRIM/SELL → alert once (not every 15 min)
    last = _json_rw(_VERDICT_FILE) or {}
    prev = last.get(tk)
    if eng["verdict"] != prev:
        last[tk] = eng["verdict"]
        _json_rw(_VERDICT_FILE, last)
        if eng["verdict"] in ("TRIM", "SELL") and prev is not None:
            review["verdict_changed"] = prev
    return review


def check_insiders(positions: list[dict]) -> None:
    """🕵 Immediate Telegram flag for every NEW open-market insider sale or
    buy on a stock you hold (real Form 4 rows), once per filing."""
    import holding_engine
    import telegram_bridge
    seen = _json_rw(_INSIDER_SEEN) or {}
    for p in positions:
        tk = p.get("ticker")
        if not tk:
            continue
        d = holding_engine.insider_detail(tk, days=21)
        if not d:
            continue
        new = []
        for side, rows in (("SOLD", d["sells"]), ("BOUGHT", d["buys"])):
            for r in rows:
                key = f"{tk}|{r['date']}|{r['who']}|{r['shares']}|{side}"
                if key not in seen:
                    seen[key] = time.time()
                    new.append((side, r))
        if not new:
            continue
        lines = [f"🕵 INSIDER ACTIVITY — {tk} (you hold this)"]
        for side, r in new[:6]:
            lines.append(f"{'🔴' if side == 'SOLD' else '🟢'} {r['date']} {r['who']} ({r['role']}) {side} "
                         f"{r['shares']:,} sh ≈ ${r['value']/1e6:.2f}M")
        lines.append(f"Last 21 days: {len(d['sells'])} sales ${d['sell_value']/1e6:.1f}M · "
                     f"{len(d['buys'])} buys ${d['buy_value']/1e6:.1f}M.")
        lines.append("Insider sales are often planned (taxes, 10b5-1) — a cluster of sellers or a big "
                     "share of their stake matters more than one sale. Check the holding engine's verdict.")
        telegram_bridge.send("levels", "\n".join(lines))
    _json_rw(_INSIDER_SEEN, seen)


def check_catalysts(positions: list[dict]) -> None:
    """📅 Proactive company-event alerts on everything you hold — so a CEO
    exit or a scheduled Investor Day reaches you before you have to ask.
    Fires once per new event: material news (size ≥2/3) or anything
    scheduled in the next 7 days. One LLM read per holding per 6h (cached)."""
    import catalysts
    import telegram_bridge
    seen = _json_rw(_CAT_SEEN) or {}
    for p in positions:
        tk = p.get("ticker")
        if not tk:
            continue
        try:
            d = catalysts.get(tk)
        except Exception:
            continue
        lines = []
        for r in d.get("recent", []):
            if (r.get("magnitude") or 0) >= 2:
                key = f"{tk}|R|{(r.get('headline') or r.get('event') or '')[:70].lower()}"
                if key not in seen:
                    seen[key] = time.time()
                    icon = "🔴" if r.get("impact") == "bearish" else "🟢" if r.get("impact") == "bullish" else "🟡"
                    lines.append(f"{icon} JUST HAPPENED: {r.get('event')} — {r.get('why', '')}")
        for u in d.get("upcoming", []):
            da = u.get("days_away")
            if u.get("imminent") or (da is not None and 0 <= da <= 7):
                key = f"{tk}|U|{(u.get('headline') or u.get('event') or '')[:70].lower()}"
                if key not in seen:
                    seen[key] = time.time()
                    when = "tomorrow/imminent" if u.get("imminent") or da == 1 else f"in {da} days"
                    lines.append(f"📅 COMING UP ({when}): {u.get('event')}")
        if lines:
            eh = d.get("earnings_history")
            msg = [f"🧭 {tk} — you hold this"] + lines
            if eh and any("earnings" in l.lower() for l in lines):
                msg.append(f"History: day-after-earnings moves avg ±{eh['avg_abs']}%, up {eh['up_pct']}% of the time.")
            msg.append("Tap 'Hold or sell?' on the dashboard for the full plan (it holds off selling into a scheduled event).")
            telegram_bridge.send("levels", "\n".join(msg))
    _json_rw(_CAT_SEEN, seen)


_CAT_SEEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalyst_alerted.json")
_INSIDER_SEEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "insider_alerted.json")
_last_insider_check = 0.0


_last_level_alert: dict[str, float] = {}   # f"{ticker}:{level_type}" -> ts
_last_profit_alert: dict[str, float] = {}  # ticker -> ts
_consecutive_sell: dict[str, int] = {}     # ticker -> how many checks in a row rated SELL/STRONG SELL
_seen_news_urls: set[str] = set()
_last_digest_date = None
_started = False


# 2026-10-03 (owner: "Saturday/Sunday I still get 'NBIS touched resistance' — weekend, no market"):
# price alerts only while that stock's market is actually open, and a touch is never re-sent at the same
# price (dedupe saved to disk, so a restart can't resend it).
def market_open(ticker: str, now: datetime | None = None) -> bool:
    from zoneinfo import ZoneInfo
    kl = str(ticker).upper().endswith(".KL")
    t = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo("Asia/Kuala_Lumpur" if kl else "America/New_York"))
    if t.weekday() >= 5:
        return False
    hm = t.hour * 60 + t.minute
    if kl:
        return 9 * 60 <= hm <= 17 * 60
    return 9 * 60 + 30 <= hm <= 16 * 60


_SENT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "level_alerts_sent.json")


def _sent_load() -> dict:
    import json
    try:
        with open(_SENT_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def _sent_save(d: dict) -> None:
    import json
    try:
        with open(_SENT_FILE, "w") as f:
            json.dump(d, f)
    except Exception:
        pass


def _todays_debate(ticker: str) -> dict | None:
    """Free reuse of a debate that's already been paid for today — never
    triggers a new LLM call itself."""
    try:
        import debate_cache
        return debate_cache.get(ticker, datetime.now().strftime("%Y-%m-%d"))
    except Exception:
        return None


def _check_levels(positions: list[dict]) -> None:
    """On a support/resistance touch, the alert now carries the same real
    technical rating Portfolio Manager shows (STRONG BUY/BUY/HOLD/SELL/
    STRONG SELL, off actual trend/RSI/level structure via
    analysis.position_review()) instead of a bare 'price touched a level'
    ping — so the message actually answers 'should I sell now, or hold,
    and which way does this likely go from here,' not just 'something
    happened, go check yourself.'"""
    import analysis
    import telegram_bridge
    from atlas_bridge import get_stock_data

    now = time.time()
    for p in positions:
        tk = p.get("ticker")
        if not tk:
            continue
        try:
            chart = get_stock_data(tk)
            cached_ta = _todays_debate(tk)  # free — only used if already paid for today
            review = apply_giveback(analysis.position_review(p, chart=chart, ta=cached_ta, intel=None))
            price = review.get("price")
            levels = review.get("levels") or {}
            if not price:
                continue
            if not market_open(tk):
                continue          # market closed (night / weekend / holiday-ish): price is frozen, no alerts
            for level_type, arr in (("resistance", levels.get("resistance") or []),
                                    ("support", levels.get("support") or [])):
                if not arr:
                    continue
                level = arr[0]["price"]
                if level and abs(price - level) / price * 100 <= TOUCH_PCT:
                    key = f"{tk}:{level_type}:{round(level, 2)}"
                    last = _last_level_alert.get(key, 0)
                    if now - last < ALERT_COOLDOWN_S:
                        continue
                    sent = _sent_load()
                    prev = sent.get(key) or {}
                    if prev.get("price") == round(price, 2) or now - float(prev.get("ts", 0)) < ALERT_COOLDOWN_S:
                        continue          # same touch at the same price, or within cooldown even across restarts
                    sent[key] = {"price": round(price, 2), "ts": now}
                    _sent_save(sent)
                    _last_level_alert[key] = now
                    telegram_bridge.send("levels", telegram_bridge.format_level_touch(
                        tk, level_type, price, level, review))

            # Profit-protect: up real money AND the rating has already
            # turned against it — this is the "sell time" you were missing,
            # checked every INTERVAL_S minutes rather than waiting for the
            # once-a-day digest. Now requires the SELL/STRONG SELL rating to
            # hold across SELL_CONFIRM_CHECKS consecutive checks (not just
            # once) before it actually fires, and folds in today's real AI
            # debate when one's already been run on this ticker — same
            # rigor the buy side now gets, at zero extra cost.
            pnl_pct = review.get("pnl_pct") or 0
            rating = review.get("rating")
            if rating in ("SELL", "STRONG SELL"):
                _consecutive_sell[tk] = _consecutive_sell.get(tk, 0) + 1
            else:
                _consecutive_sell[tk] = 0
            confirmed = _consecutive_sell.get(tk, 0) >= SELL_CONFIRM_CHECKS
            if review.get("verdict_changed") or (pnl_pct >= PROFIT_PROTECT_MIN_GAIN_PCT and confirmed):
                last = _last_profit_alert.get(tk, 0)
                if now - last >= PROFIT_ALERT_COOLDOWN_S:
                    # format_profit_protect() now returns None instead of
                    # garbled "$nan" text when price/pnl data is missing
                    # (2026-09-22 fix) — only mark the cooldown and actually
                    # send when there's a real message to send, so a bad
                    # data tick doesn't burn the cooldown window on nothing.
                    msg = telegram_bridge.format_profit_protect(tk, review)
                    if msg:
                        _last_profit_alert[tk] = now
                        telegram_bridge.send("levels", msg)
        except Exception as e:
            print(f"[position_watcher] level check failed for {tk}: {e}")
            continue


DROP_DAY_PCT = float(os.environ.get("DROP_ALERT_DAY_PCT", "4"))      # today −4% or worse
DROP_LOSS_STEP = float(os.environ.get("DROP_ALERT_LOSS_STEP", "5"))  # every further −5% of your cost
SURGE_DAY_PCT = float(os.environ.get("SURGE_ALERT_DAY_PCT", "4"))    # 2026-10-10: held stock UP ≥4% today (MDB gap)


PULLBACK_PCT = float(os.environ.get("PULLBACK_ALERT_PCT", "4"))         # off the day's high
PULLBACK_MIN_RUN = float(os.environ.get("PULLBACK_ALERT_MIN_RUN", "3"))  # day high was at least +3% vs prev close


def _exchange_day(tk: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        tz = "Asia/Kuala_Lumpur" if tk.endswith(".KL") else "Asia/Hong_Kong" if tk.endswith(".HK") else "America/New_York"
        return datetime.now(ZoneInfo(tz)).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


def _check_drops(positions: list[dict]) -> None:
    """2026-10-09 owner: CRDO / PENG / NBIS fell hard and the only messages were 'HOLD' digests and level touches.
    Now: a held stock falling ≥ DROP_DAY_PCT today, or crossing each −DROP_LOSS_STEP% step of loss vs your cost,
    sends ⚠️ FALLING to the levels bot with the hold/sell engine verdict and the line where the idea is wrong.
    Once per ticker per step per day (deduped on disk)."""
    import telegram_bridge
    us = [p for p in positions if p.get("ticker") and not str(p["ticker"]).upper().endswith(".KL")]
    if not us:
        return
    snap = {}
    try:
        import moomoo_data
        for r in moomoo_data.snapshot_many([p["ticker"] for p in us]) or []:
            code = str(r.get("code") or "").split(".", 1)[-1]
            snap[code.upper()] = r
    except Exception as e:
        print(f"[position_watcher] drop check snapshot: {e!r}")
    try:
        import holdings_review
        hr = holdings_review.get(False)   # alerts = REAL holdings only (2026-10-30 demo split)
    except Exception:
        hr = {}
    sent = _sent_load()
    for p in us:
        tk = str(p["ticker"]).upper()
        if not market_open(tk):
            continue
        # 2026-10-13: the dedupe day must be the EXCHANGE's day — a US session runs 21:30–04:00 MYT, so a Malaysian
        # date rolled over at midnight and NBIS/IONQ/CRDO got the same "FALLING" alert twice in one session.
        today = _exchange_day(tk)
        r = snap.get(tk) or {}
        try:
            px = float(r.get("last_price") or p.get("current_price") or 0)
            prev = float(r.get("prev_close_price") or 0)
        except Exception:
            continue
        cost = float(p.get("cost_price") or 0)
        if not px:
            continue
        day = (px / prev - 1) * 100 if prev else None
        loss = (px / cost - 1) * 100 if cost else None
        if day is not None and day >= SURGE_DAY_PCT:
            skey = f"surge:{tk}:{today}:day{int(day // SURGE_DAY_PCT)}"
            if skey not in sent:
                v = hr.get(tk) or {}
                msg = [f"🚀 SURGING — {tk} (you hold this) ${px:,.2f}: up {day:.1f}% today"
                       + (f" · {loss:+.1f}% vs your cost ${cost:,.2f}" if loss is not None else "")]
                if v:
                    msg.append(f"Engine: {v.get('action') or v.get('verdict')} — {v.get('why', '')}")
                msg.append(f"Why? Text 'research {tk}' for news + chart. Don't chase a gap; decide trim / trail stop / hold.")
                try:
                    telegram_bridge.send("levels", "\n".join(msg))
                    sent[skey] = {"price": round(px, 2), "ts": time.time()}
                    _sent_save(sent)
                except Exception as e:
                    print(f"[position_watcher] surge alert {tk}: {e!r}")
        # 2026-10-14 MDB: spiked to ~$411 (+8%) at the open, SURGING alert fired, then it gave it all back and nothing said
        # "sell the spike". Pullback alert: day high was ≥ +PULLBACK_MIN_RUN% and price is ≥ PULLBACK_PCT below that high.
        try:
            hi = float(r.get("high_price") or 0)
            if hi and prev and (hi / prev - 1) * 100 >= PULLBACK_MIN_RUN and px <= hi * (1 - PULLBACK_PCT / 100):
                step = int(((hi - px) / hi * 100) // PULLBACK_PCT)
                pkey = f"pullback:{tk}:{today}:{step}"
                if pkey not in sent:
                    v = hr.get(tk) or {}
                    msg = [f"📉 GIVING BACK THE SPIKE — {tk} (you hold this) ${px:,.2f}: day high ${hi:,.2f} "
                           f"(+{(hi / prev - 1) * 100:.1f}%), now {(px / hi - 1) * 100:.1f}% off the high"
                           + (f", {day:+.1f}% on the day" if day is not None else "")]
                    if v:
                        msg.append(f"Engine: {v.get('action') or v.get('verdict')} — {v.get('why', '')}")
                    try:
                        import rotation_radar
                        rn = rotation_radar.card_note(tk)
                        if rn:
                            msg.append(f"🔄 {rn}")
                    except Exception:
                        pass
                    msg.append("A spike that fades is a sell-into-strength signal if you wanted out; trail a stop under the day's low.")
                    telegram_bridge.send("levels", "\n".join(msg))
                    sent[pkey] = {"price": round(px, 2), "ts": time.time()}
                    _sent_save(sent)
        except Exception as e:
            print(f"[position_watcher] pullback alert {tk}: {e!r}")
        reasons, keys = [], []
        if day is not None and day <= -DROP_DAY_PCT:
            step = int(-day // DROP_DAY_PCT)
            keys.append(f"drop:{tk}:{today}:day{step}")
            reasons.append(f"down {day:.1f}% today")
        if loss is not None and loss <= -DROP_LOSS_STEP:
            step = int(-loss // DROP_LOSS_STEP)
            keys.append(f"drop:{tk}:{today}:loss{step}")
            reasons.append(f"{loss:.1f}% below your cost ${cost:,.2f}")
        new = [k for k in keys if k not in sent]
        if not new:
            continue
        v = hr.get(tk) or {}
        lines = [f"⚠️ FALLING — {tk} (you hold this) ${px:,.2f}: " + " · ".join(reasons)]
        if v:
            lines.append(f"Engine: {v.get('action') or v.get('verdict')} — {v.get('why', '')}")
            for s in (v.get("steps") or [])[:2]:
                lines.append(f"• {s}")
            for a in (v.get("top_against") or [])[:3]:
                lines.append(f"✖ {a}")
        try:
            import rotation_radar
            rn = rotation_radar.card_note(tk)
            if rn:
                lines.append(f"🔄 {rn}")
        except Exception:
            pass
        lines.append("Decide now: is the reason you bought still true? If it closed below your line, cutting is the plan, not hoping.")
        try:
            telegram_bridge.send("levels", "\n".join(lines))
            for k in new:
                sent[k] = {"price": round(px, 2), "ts": time.time()}
            _sent_save(sent)
        except Exception as e:
            print(f"[position_watcher] drop alert {tk}: {e!r}")


def _check_news(positions: list[dict]) -> None:
    import market_pulse
    import telegram_bridge

    tickers = [p.get("ticker") for p in positions if p.get("ticker")]
    if not tickers:
        return
    try:
        pulse = market_pulse.build(tickers)
    except Exception as e:
        print(f"[position_watcher] news fetch failed: {e}")
        return
    # 2026-10-19: Google News fallback made this fire 3 headlines per holding on every restart, incl. evergreen pages
    # ("Stock Price, News, Quote & History", "Investor Relations", "Forecast and Price Target 2026"). Now: fresh (≤ 24h
    # when dated) real stories only, seen URLs + titles persisted to disk, max NEWS_PER_HOLDING_DAY (2) per holding/day.
    import re as _re, json, os
    from pathlib import Path
    from datetime import datetime as _dt, timezone as _tz
    junk = _re.compile(r"stock price,? news|investor relations|price target 20\d\d|stock forecast|forecast (and|&) price|"
                       r"quote,? price|analyst predictions|stock quote|historical (prices|data)|\bprofile\b", _re.I)
    path = Path(__file__).resolve().parent / "holding_news_seen.json"
    try:
        seen = json.loads(path.read_text())
    except Exception:
        seen = {"urls": [], "titles": [], "count": {}}
    urls, titles, count = set(seen.get("urls", [])), set(seen.get("titles", [])), dict(seen.get("count", {}))
    today = _dt.now().strftime("%Y-%m-%d")
    cap = int(os.environ.get("NEWS_PER_HOLDING_DAY", "2"))
    for h in pulse.get("holdings") or []:
        tk = h.get("ticker")
        for n in h.get("news") or []:
            url = n.get("url") or ""
            title = (n.get("title") or "").strip()
            key = _re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:90]
            if not url or url in urls or key in titles or url in _seen_news_urls:
                continue
            urls.add(url); titles.add(key); _seen_news_urls.add(url)
            if junk.search(title):
                continue
            d = n.get("date")
            if d:
                try:
                    if (_dt.now(_tz.utc) - _dt.fromisoformat(str(d).replace("Z", "+00:00"))).total_seconds() > 86400:
                        continue
                except Exception:
                    pass
            ck = f"{tk}|{today}"
            if count.get(ck, 0) >= cap:
                continue
            count[ck] = count.get(ck, 0) + 1
            telegram_bridge.send("news", telegram_bridge.format_news(tk, title, n.get("why", ""), url))
    count = {k: v for k, v in count.items() if k.endswith(today)}
    path.write_text(json.dumps({"urls": list(urls)[-3000:], "titles": list(titles)[-3000:], "count": count}))
    # Cap memory growth over a long-running process.
    if len(_seen_news_urls) > 2000:
        _seen_news_urls.clear()


def _digest_due(now) -> bool:
    global _last_digest_date
    if _last_digest_date == now.date():
        return False
    if now.weekday() >= 5:
        return False              # no daily check-in on Saturday/Sunday — nothing traded
    return now.strftime("%H:%M") >= DIGEST_TIME


def _daily_digest(positions: list[dict]) -> None:
    """Rates every open position fresh, once a day, and sends the full list
    to the 'levels' bot — worst-rated first — regardless of whether any
    level was actually touched today."""
    global _last_digest_date
    import analysis
    import telegram_bridge
    from atlas_bridge import get_stock_data

    reviews = []
    for p in positions:
        tk = p.get("ticker")
        if not tk:
            continue
        try:
            chart = get_stock_data(tk)
            cached_ta = _todays_debate(tk)  # free — only used if already paid for today
            reviews.append(apply_giveback(analysis.position_review(p, chart=chart, ta=cached_ta, intel=None)))
        except Exception as e:
            print(f"[position_watcher] digest: rating failed for {tk}: {e}")
    telegram_bridge.send("levels", telegram_bridge.format_daily_digest(reviews))
    _last_digest_date = datetime.now().date()


def run_once() -> None:
    import telegram_bridge
    if not (telegram_bridge.configured("news") or telegram_bridge.configured("levels")):
        return
    try:
        import moomoo_bridge
        positions = moomoo_bridge.get_positions() or []
    except Exception as e:
        print(f"[position_watcher] could not read positions: {e}")
        return
    if not positions:
        return
    # Fresh hold/sell/DCA verdict on every position, no tap needed.
    try:
        import holdings_review
        if holdings_review.age_s() > holdings_review.REFRESH_S:
            holdings_review.refresh(positions)
    except Exception as e:
        print(f"[position_watcher] holdings review failed: {e!r}")
    _check_levels(positions)
    try:
        _check_drops(positions)
    except Exception as e:
        print(f"[position_watcher] drop check failed: {e!r}")
    _check_news(positions)
    global _last_insider_check
    if time.time() - _last_insider_check > 3 * 3600:
        _last_insider_check = time.time()
        try:
            check_insiders(positions)
        except Exception as e:
            print(f"[position_watcher] insider check failed: {e!r}")
        try:
            check_catalysts(positions)
        except Exception as e:
            print(f"[position_watcher] catalyst check failed: {e!r}")
    if telegram_bridge.configured("levels") and _digest_due(datetime.now()):
        try:
            _daily_digest(positions)
        except Exception as e:
            print(f"[position_watcher] daily digest failed: {e}")


def _loop():
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[position_watcher] loop error: {e}")
        time.sleep(INTERVAL_S)


def start():
    """Starts the background watcher thread once. Safe to call multiple
    times — only the first call actually starts it. No-op if Telegram isn't
    configured, so an idle unconfigured install doesn't spin a useless loop."""
    global _started
    if _started:
        return
    import telegram_bridge
    if not (telegram_bridge.configured("news") or telegram_bridge.configured("levels")):
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[position_watcher] started — checking every {INTERVAL_S // 60} min, "
         f"touch threshold {TOUCH_PCT}%, level cooldown {ALERT_COOLDOWN_S // 60} min, "
         f"profit-protect at +{PROFIT_PROTECT_MIN_GAIN_PCT}% gain + SELL rating confirmed on "
         f"{SELL_CONFIRM_CHECKS} consecutive checks, daily digest at {DIGEST_TIME}")
