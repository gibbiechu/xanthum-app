"""
auto_scan.py — runs the morning scan automatically, once per weekday, so the
whole paper-trade loop is hands-off end to end:

    auto_scan (this file) → job_scan() picks the top 3 by conviction/RR/
    cross-method agreement → auto-adds all 3 to the paper trade ledger at
    scan-time price + suggested sizing (already built into job_scan(), see
    server.py) → paper_watcher.py / the Paper Trade tab's live polling →
    check_auto_close() in paper_trades.py closes each one the moment price
    actually crosses its target or its stop → paper_watcher pushes a
    Telegram alert when that happens.

Before this file, every link in that chain except the first one ("someone
opens the dashboard and clicks Run Morning Scan") was already automatic.
This is the missing link.

Off by default — set AUTO_SCAN_ENABLED=1 in .env to turn it on. Nothing
here ever touches real money or a real broker: it only calls the same
scan + paper-trade-ledger code the "Run Morning Scan" button already
calls, and that ledger is 100% simulated (see paper_trades.py).

Config (.env):
  AUTO_SCAN_ENABLED=1              turn this on (default off)
  AUTO_SCAN_TIMES=09:35            local server time, HH:MM 24h, comma-
                                   separated if you ever want more than one
                                   run/day (still honors AUTO_SCAN_TIME as a
                                   single-time fallback for anyone with the
                                   old key already set)
  AUTO_SCAN_MODE=both              buy | short | both (default both)

Turned on 2026-09-16, per direct instruction, at ONE scheduled run/day —
briefly set to two runs/day in the same change, then corrected the same day
after re-reading signal_confirm.py more carefully: its "seen on
BUY_CONFIRM_SCANS runs" gate already confirms a repeated ticker+direction
across SEPARATE DAYS' scans just as well as two same-day runs (it only
resets the counter if more than BUY_CONFIRM_STALE_DAYS days pass between
sightings — see signal_confirm.py's own docstring, "run today, tomorrow,
whenever you next run the scan, it doesn't matter"). So one scan a day is
enough for the confirm gate to work correctly across consecutive trading
days; a second daily run would only have doubled real LLM spend for no
real benefit. This file still supports multiple comma-separated times if
that's ever wanted for another reason, but the default is one.

After each run, if the 'top5' Telegram bot is configured, the scan's own
result (top cards + how many got auto-paper-traded) is pushed there — see
_send_telegram_summary() below. This is the SAME push whether the scan was
triggered by this scheduler or by a human clicking the button, so "did today's
manual scan also text me" and "did the auto scan text me" behave identically.

Runs at most once per listed time per calendar day, skips Sat/Sun. Fails
soft — one bad scan (network hiccup, data provider outage) never kills the
loop; it just tries again at the next scheduled time.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

ENABLED = os.environ.get("AUTO_SCAN_ENABLED", "0") == "1"
_raw_times = os.environ.get("AUTO_SCAN_TIMES") or os.environ.get("AUTO_SCAN_TIME", "09:35,14:00")
SCAN_TIMES = sorted({t.strip() for t in _raw_times.split(",") if t.strip()})
MODE = os.environ.get("AUTO_SCAN_MODE", "both")
if MODE not in ("buy", "short", "both"):
    MODE = "both"
CHECK_INTERVAL_S = 60

_last_run_key = None  # (date(), scan_time) of the last completed run THIS PROCESS — cheap fast-path only
_started = False

# 2026-09-17 fix: _last_run_key above lives only in memory, so every time the
# server process restarts (which happens constantly during normal dev work —
# every code change needs a restart to take effect) it resets to None. The
# very next loop tick after a restart then sees "hm >= 09:35 and
# _last_run_key != key" as true again and fires ANOTHER real scan + ANOTHER
# Telegram push for a slot that already genuinely ran earlier that same day —
# this is exactly why the user was getting repeat "Auto scan (09:35)" texts
# at 12:42pm, 3:33pm, 8:36pm etc. instead of just once at 09:35. Fixed by also
# persisting which (date, time) slots have already fired to a small state
# file on disk, so a restart can see "already ran 09:35 today" and skip it.
_STATE_PATH = Path(__file__).parent / "auto_scan_state.json"


def _load_ran_today() -> set[str]:
    """Returns the set of scan_time strings already fired today, from disk."""
    try:
        data = json.loads(_STATE_PATH.read_text())
        if data.get("date") == datetime.now().date().isoformat():
            return set(data.get("times_run") or [])
    except Exception:
        pass
    return set()


def _mark_ran(scan_time: str) -> None:
    today = datetime.now().date().isoformat()
    ran = _load_ran_today()
    ran.add(scan_time)
    try:
        _STATE_PATH.write_text(json.dumps({"date": today, "times_run": sorted(ran)}))
    except Exception as e:
        print(f"[auto_scan] could not persist state (non-fatal, may re-fire after a restart): {e}")


def _due(now: datetime) -> str | None:
    """Returns the scheduled time string that's due right now, or None. Each
    (date, time) slot fires at most once per calendar day — checked against
    disk (survives a server restart), not just this process's memory."""
    global _last_run_key
    if now.weekday() >= 5:  # Sat/Sun — US markets closed, nothing to scan
        return None
    hm = now.strftime("%H:%M")
    ran_today = _load_ran_today()
    for t in SCAN_TIMES:
        key = (now.date(), t)
        if hm >= t and _last_run_key != key and t not in ran_today:
            return t
    return None


def _send_telegram_summary(result: dict, scan_time: str) -> None:
    try:
        import telegram_bridge
        if not telegram_bridge.configured("top5"):
            return
        cards = (result or {}).get("cards") or []
        added = (result or {}).get("paper_added", 0)
        flagged = (result or {}).get("second_risk_flagged") or []
        lines = [f"📊 Auto scan ({scan_time}) — {len(cards)} card(s), {added} auto-paper-traded."]
        for c in cards[:5]:
            lines.append(f"  {c.get('ticker')} · {c.get('signal')} · conviction {c.get('conviction')}/10 "
                         f"· entry ${c.get('price')} stop ${c.get('stop')} T1 ${c.get('target_1')}")
        if flagged:
            lines.append(f"⚠ {len(flagged)} high-stakes card(s) held back by the second risk review — check the dashboard.")
        telegram_bridge.send("top5", "\n".join(lines))
    except Exception as e:
        print(f"[auto_scan] telegram summary failed (non-fatal): {e!r}")


def run_once(scan_time: str) -> None:
    """Runs one scan synchronously (this is already called from inside our
    own background thread, so there's no need to hand it off to server.py's
    run_bg() job-polling machinery — that's for the UI's progress bar)."""
    global _last_run_key
    from server import job_scan, new_job
    jid = new_job()
    print(f"[auto_scan] running scheduled morning scan (mode={MODE}, slot={scan_time})…")
    try:
        # If you already clicked Run Morning Scan today, job_scan returns that
        # cached result (no second debate charge) and scan_telegram won't
        # re-send it — the Telegram push now lives inside job_scan itself.
        result = job_scan(jid, MODE, source="auto", resume=True,   # 2026-10-12: after a crash, pick up today's
                          market=(os.environ.get("XANTHUM_MARKET") or "US"))  # saved charts instead of rebuilding
        n = result.get("paper_added", 0) if isinstance(result, dict) else 0
        print(f"[auto_scan] done — {n} signal(s) auto-added to Paper Trade "
              f"({'reused today’s scan, no extra cost' if isinstance(result, dict) and result.get('from_cache') else 'fresh scan'}).")
    except Exception as e:
        print(f"[auto_scan] scan failed, will retry at the next scheduled slot: {e}")
    # Mark this slot as attempted even on failure — an outage shouldn't cause
    # retries every minute for the rest of that slot's window. Persisted to
    # disk (not just _last_run_key in memory) so a server restart later today
    # still remembers this slot already ran — see the 2026-09-17 note above.
    _last_run_key = (datetime.now().date(), scan_time)
    _mark_ran(scan_time)


RETRY_MIN = int(os.environ.get("AUTO_SCAN_RETRY_MIN", "10"))
GIVE_UP = os.environ.get("AUTO_SCAN_GIVE_UP", "23:30")   # stop retrying for the day after this local time
_last_retry = 0.0


def _retry_if_unsent(now: datetime) -> None:
    """2026-10-12 (owner: "if the morning scan couldn't send at 7am, keep trying until it is sent that day").
    After today's slot has been attempted, every RETRY_MIN minutes until GIVE_UP:
      · Telegram already has today's scan → nothing to do;
      · today's scan finished but the message didn't go out → re-send the cached result (no new AI cost);
      · the scan itself failed / never finished → run it again (unless one is already running)."""
    global _last_retry
    if now.weekday() >= 5 or not SCAN_TIMES or now.strftime("%H:%M") < SCAN_TIMES[0] or now.strftime("%H:%M") > GIVE_UP:
        return
    if not _load_ran_today() or time.time() - _last_retry < RETRY_MIN * 60:
        return
    try:
        import scan_telegram
        import telegram_bridge
        if not telegram_bridge.configured("top5") or scan_telegram.sent_today():
            return
        _last_retry = time.time()
        import scan_progress
        if scan_progress.scan_running():
            return
        import scan_dedup
        mkt = os.environ.get("XANTHUM_MARKET") or "US"
        cached = scan_dedup.get_cached(MODE, mkt) or scan_dedup.get_cached("both", mkt)
        if cached:
            ok = scan_telegram.push(cached, "auto")
            print(f"[auto_scan] retry: re-sending today's scan to Telegram — {'sent' if ok else 'still failing, next try in ' + str(RETRY_MIN) + ' min'}")
        else:
            print("[auto_scan] retry: today's scan never finished — running it again")
            run_once("retry")
    except Exception as e:
        print(f"[auto_scan] retry check failed: {e!r}")


def _loop() -> None:
    while True:
        try:
            now = datetime.now()
            due_slot = _due(now)
            if due_slot:
                run_once(due_slot)
            else:
                _retry_if_unsent(now)
        except Exception as e:
            print(f"[auto_scan] loop error: {e}")
        time.sleep(CHECK_INTERVAL_S)


def start() -> None:
    """Safe to call multiple times — only the first call starts the thread.
    No-op unless AUTO_SCAN_ENABLED=1."""
    global _started
    # 2026-11-12 owner: "remove the market research" — the daily Morning Scan no longer runs by itself (its cards were
    # graded behind the index; Signals is the one list). MARKET_RESEARCH=1 brings the daily scan back.
    if _started or not ENABLED or os.environ.get("MARKET_RESEARCH", "0") != "1":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[auto_scan] started — will run once per weekday at each of {SCAN_TIMES} "
          f"local time (mode={MODE})")
