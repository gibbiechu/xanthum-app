#!/usr/bin/env python3
"""
XANTHUM local server — the persistent dashboard.

    python server.py            → http://localhost:8777 (opens your browser)
    python server.py --no-open  → start without opening a browser
    python server.py --port 9000

Open it any time; it stays running. Long jobs (morning scan, a single-ticker
debate, a Kronos forecast) run in background threads and the page polls for
progress, so nothing blocks and nothing pops up unannounced.

Uses only the Python standard library for HTTP — no Flask/FastAPI install
needed. Binds to 127.0.0.1 only: this is your machine, not a public service.

READ-ONLY, ALWAYS. There is no route here that places, modifies or cancels an
order, and none should ever be added — see CLAUDE.md.
"""
from __future__ import annotations

import sslfix  # noqa: F401  — must be first: macOS SSL cert fix

import json
import math
import os
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

# When launched via nohup / the LaunchAgent plist, stdout/stderr are piped to
# xanthum_server.log instead of a terminal — Python fully block-buffers a
# non-tty stream, so prints (including the startup banner and any crash
# traceback) can sit invisible in memory for a long time, making the log
# look empty even though the process is alive, or making a real crash
# untraceable because the log never got the traceback before the process
# died. Force line buffering unconditionally so the log always reflects
# what's actually happening in real time.
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

import webui

# Load .env HERE, at server startup, before anything else runs — previously
# server.py relied on other modules (moomoo_bridge, chat_bot, etc.) to load
# .env lazily on first use, which meant anything that runs at startup (like
# the Telegram listener/watcher below) checked os.environ before .env had
# ever been read, so a real, correctly-configured token silently looked
# unset. os.environ.setdefault() means a value already loaded some other way
# still wins, so this is safe to add without changing any existing behavior.
_ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_ENV_FILE):
    with open(_ENV_FILE) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip())

def _scrub_nan(obj):
    """Recursively replace any float('nan') with None. json.dumps() lets NaN
    through as a bare, non-standard token by default — invalid JSON that
    breaks the browser's JSON.parse(). Called on every response as a safety
    net (see _json below); ohlcv_payload also cleans NaN at the source."""
    if isinstance(obj, float):
        return None if obj != obj else obj  # obj != obj is the NaN check
    if isinstance(obj, dict):
        return {k: _scrub_nan(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub_nan(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# Job registry — background work with progress the UI can poll
# ---------------------------------------------------------------------------

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def new_job() -> str:
    jid = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None,
                     "result": None, "error": None, "started": datetime.now().isoformat(),
                     "cancel": False}
    return jid


def request_cancel(jid: str) -> bool:
    """Flags a running job to stop at its next checkpoint. Cooperative, not a
    hard kill — a job function has to actually check is_cancelled() at safe
    points for this to take effect. Returns False if the job id is unknown
    or already finished (nothing to cancel)."""
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if not j or j["state"] != "running":
            return False
        j["cancel"] = True
        return True


def is_cancelled(jid: str) -> bool:
    with JOBS_LOCK:
        j = JOBS.get(jid)
        return bool(j and j.get("cancel"))


def set_status(jid: str, status: str, pct: int | None = None, stage: int | None = None) -> None:
    """`stage` is an index into a job-specific pipeline-stage list (e.g.
    SCAN_STAGES below) so the UI can render a real staged pipeline view
    instead of just a spinner + percentage bar."""
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j:
            j["status"] = status
            if pct is not None:
                j["pct"] = pct
            if stage is not None:
                j["stage"] = stage


def finish(jid: str, result: dict) -> None:
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j:
            j["state"] = "done"
            j["result"] = result
            j["pct"] = 100


def fail(jid: str, err: str) -> None:
    with JOBS_LOCK:
        j = JOBS.get(jid)
        if j:
            j["state"] = "error"
            j["error"] = err


def run_bg(jid: str, fn) -> None:
    def wrapper():
        try:
            finish(jid, fn())
        except Exception as e:
            traceback.print_exc()
            fail(jid, f"{type(e).__name__}: {e}")
    threading.Thread(target=wrapper, daemon=True).start()


# ---------------------------------------------------------------------------
# Work functions
# ---------------------------------------------------------------------------

def _checklist_safe(card: dict) -> list[dict]:
    """Fails soft — a checklist bug should never break the whole card."""
    try:
        import checklist
        return checklist.build(card)
    except Exception:
        return []


def _synthesis_safe(card: dict) -> dict | None:
    """Fails soft — a synthesis bug should never break the whole card."""
    try:
        import synthesis
        return synthesis.synthesize(card)
    except Exception:
        return None


def _apply_catalyst_gate(cards: list[dict]) -> None:
    """Catalyst = a BONUS, not a requirement (owner 2026-10-02: "remove the catalyst thing, but it's very good if
    the stock has a catalyst"). Has a catalyst (insider/event/voices/news) -> +1 conviction (max 10), listed on the
    card. No catalyst -> no penalty, just flagged. REQUIRE_CATALYST=1 restores the old cap-at-5 rule."""
    try:
        import horizons
    except Exception:
        return
    strict = os.environ.get("REQUIRE_CATALYST", "0") == "1"
    bonus = int(os.environ.get("CATALYST_BONUS", "1"))
    for c in cards:
        if c.get("signal") not in ("LONG", "SHORT") or "catalyst_list" in c:
            continue
        try:
            cl = horizons.short_catalysts(c)
        except Exception:
            continue  # fail-soft: never block on a lookup error
        c["catalyst_list"] = cl
        is_etf = "ETF" in str(c.get("name") or "") or "ETF" in str(c.get("sector") or "")
        capped = any("capped at" in str(s_.get("detail", "")) for s_ in (c.get("lineage") or []))
        if cl:
            if bonus and (c.get("conviction") or 0) < 10 and not is_etf and not capped:
                before = c.get("conviction") or 0
                c["conviction_why"] = list(c.get("conviction_why") or []) + [
                    f"has a catalyst ({cl[0][:60]}) — +{bonus}"]
                c["conviction"] = min(10, before + bonus)
                c.setdefault("lineage", []).append({"stage": "catalyst", "verdict": None, "conviction": c["conviction"],
                                                    "detail": f"Conviction {before} → {c['conviction']}: catalyst — {cl[0][:80]}"})
            elif bonus and (is_etf or capped):
                c.setdefault("lineage", []).append({"stage": "catalyst", "verdict": None, "conviction": c.get("conviction"),
                                                    "detail": "Catalyst found but no bonus: " + ("an ETF — its holdings' news is indirect"
                                                              if is_etf else "an earlier check capped this card")})
        else:
            c["no_catalyst"] = True
            if strict and (c.get("conviction") or 0) > 5:
                c["conviction_why"] = list(c.get("conviction_why") or []) + [
                    f"no catalyst found — capped at 5 from {c['conviction']}"]
                c["conviction"] = 5


def _attach_chains(cards: list[dict]) -> None:
    """catalyst_chain.analyze on every LONG/SHORT card (cached from the debate when it already ran). Info only."""
    try:
        import catalyst_chain
        import concurrent.futures as _cf
    except Exception:
        return
    todo = [c for c in cards if c.get("signal") in ("LONG", "SHORT") and not c.get("chain")]
    with _cf.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(catalyst_chain.analyze, c["ticker"], c): c for c in todo}
        for f in _cf.as_completed(futs, timeout=240):
            c = futs[f]
            try:
                r = f.result()
                if r:
                    c["chain"] = {"conclusion": r.get("conclusion"), "chain": (r.get("chain") or [])[-12:],
                                  "context": r.get("context")}
                    c["chain_line"] = catalyst_chain.short_line(r)
            except Exception as e:
                print(f"[job_scan] chain failed for {c.get('ticker')}: {e!r}")


def _apply_quality_gate(cards: list[dict]) -> None:
    """2026-10-13 owner: "keep up the MRVL / MRNA quality". Study of every closed LONG paper trade (post_mortems, 56,
    Jul 30–Oct 12): above BOTH 50- and 200-day and not chasing → 63% win, median +5.0%; NOT above both → 12% win
    (2/16); already ≥ +15% in 5 days → 25% win (3/12), median −4.3%. The conviction number itself did NOT separate
    winners (8 = 50%, 6 = 47%). So: cards are still SHOWN (CHART_RULES=0 owner rule — nothing blocked), but a LONG
    that is not above both averages is capped at 5 and a ≥15% 5-day chase at 6, so only MRVL-type cards reach the top
    and the auto-paper-trade floor. QUALITY_GATE=0 turns it off. n is small — re-check as the record grows."""
    # 2026-10-13 owner: "you can't fix hard rules" → INFO ONLY by default (grade shown, conviction untouched).
    # QUALITY_GATE=1 re-enables the caps.
    enforce = os.environ.get("QUALITY_GATE", "0") == "1"
    import re as _re
    for c in cards:
        if c.get("signal") != "LONG":
            continue
        try:
            ser = [x for x in (c.get("series") or []) if isinstance(x, (int, float))]
            px = float(c.get("price") or (ser[-1] if ser else 0))
            if not px:
                continue
            ctx = str((c.get("ta") or {}).get("xanthum_context") or "")
            m50 = _re.search(r"SMA50: \$([\d.]+)", ctx)
            m200 = _re.search(r"SMA200: \$([\d.]+)", ctx)
            s50 = float(m50.group(1)) if m50 else (sum(ser[-50:]) / 50 if len(ser) >= 50 else None)
            s200 = float(m200.group(1)) if m200 else None
            run5 = (ser[-1] / ser[-6] - 1) * 100 if len(ser) >= 6 and ser[-6] else None
            before = c.get("conviction") or 0
            cap, why = None, None
            below = [n for n, s in (("50-day", s50), ("200-day", s200)) if s and px <= s]
            if below:
                cap, why = 5, f"price ${px} not above its {' and '.join(below)} — live record: 2 of 16 such trades won"
            elif run5 is not None and run5 >= 15:
                cap, why = 6, f"already {run5:+.0f}% in 5 days (chasing) — live record: 3 of 12 such trades won"
            c["quality"] = {"above_50": bool(s50 and px > s50), "above_200": bool(s200 and px > s200) if s200 else None,
                            "run_5d_pct": round(run5, 1) if run5 is not None else None,
                            "grade": "A" if not cap else "C"}
            if cap is not None:
                c["quality"]["note"] = why
            if enforce and cap is not None and before > cap:
                c["conviction"] = cap
                c["conviction_why"] = list(c.get("conviction_why") or []) + [f"quality gate: {why} — capped at {cap}"]
                c.setdefault("lineage", []).append({"stage": "quality", "verdict": None, "conviction": cap,
                                                    "detail": f"Conviction {before} → {cap}: {why} (capped at {cap})"})
        except Exception:
            continue   # fail-soft


def apply_insider_event_gate(pool: list[dict]) -> None:
    try:
        import holding_engine as _he
        import catalysts as _cat
    except Exception:
        _he = _cat = None
    for c in pool:
        if not _he:
            break
        if any(s.get("stage") == "insider_events" for s in c.get("lineage") or []) or "insider_read" in c:
            continue  # already gated — never apply the same penalties twice
        tk, before = c["ticker"], c.get("conviction") or 0
        notes, delta, cap = [], 0, None
        try:
            ins = _he._insider_lens(tk)
            det = _he.insider_detail(tk, 90)
        except Exception:
            ins, det = None, None
        if ins:
            v, why = ins
            c["insider_read"] = {"vote": round(v, 2), "why": why,
                                 "sellers": (det or {}).get("sellers", [])[:5],
                                 "buyers": (det or {}).get("buyers", [])[:5]}
            if c.get("signal") == "LONG":
                if v <= -0.75:
                    delta -= 2; cap = 6; notes.append(f"heavy insider selling ({why})")
                elif v <= -0.4:
                    delta -= 1; notes.append(f"insider selling ({why})")
                elif v >= 0.4:
                    delta += 1; notes.append(f"insiders buying ({why})")
            elif c.get("signal") == "SHORT" and v <= -0.4:
                delta += 1; notes.append(f"insider selling supports the short ({why})")
        # Options flow: extreme put buying against a LONG (PGEN 2026-09-29:
        # put/call 19.4 while scored 8/10) or call buying against a SHORT.
        try:
            import openbb_bridge as _ob
            of = _ob.options_flow_summary(tk)
            if of and of.get("put_call_ratio") is not None:
                c["options_read"] = of
                pcr, pv, cv = of["put_call_ratio"], of.get("put_volume", 0), of.get("call_volume", 0)
                if c.get("signal") == "LONG" and pcr >= 3 and pv >= 1000:
                    delta -= 1; notes.append(f"heavy put buying (put/call {pcr}, {pv:,} puts vs {cv:,} calls)")
                elif c.get("signal") == "SHORT" and pcr <= 0.33 and cv >= 1000:
                    delta -= 1; notes.append(f"heavy call buying against the short (put/call {pcr})")
        except Exception:
            pass
        try:
            ev = _cat.get(tk)
            c["catalysts"] = {"recent": ev.get("recent", [])[:4], "upcoming": ev.get("upcoming", [])[:3],
                              "earnings_history": ev.get("earnings_history")}
            bad = [x for x in ev.get("recent", []) if x.get("impact") == "bearish" and (x.get("magnitude") or 0) >= 3]
            good = [x for x in ev.get("recent", []) if x.get("impact") == "bullish" and (x.get("magnitude") or 0) >= 3]
            soon = [u for u in ev.get("upcoming", []) if u.get("imminent") or
                    (u.get("days_away") is not None and 0 <= u["days_away"] <= 3)]
            if bad and c.get("signal") == "LONG":
                cap = min(cap or 10, 5); notes.append(f"major bad news: {bad[0].get('event')}")
            if good and c.get("signal") == "SHORT":
                cap = min(cap or 10, 5); notes.append(f"major good news: {good[0].get('event')}")
            if soon:
                delta -= 1
                flag = f"{soon[0].get('event')} within 3 days — binary risk"
                notes.append(flag)
                c.setdefault("risk_flags", []).append(flag)
        except Exception:
            pass
        # No-chase (2026-09-29, CAAP): buying the close of a +9% gap day is
        # chasing — wait for the pullback. Uses the card's own daily series.
        try:
            ser = [x for x in (c.get("chart") or {}).get("series") or c.get("series") or [] if isinstance(x, (int, float))]
            if len(ser) >= 16:
                moves = [abs(ser[i] / ser[i - 1] - 1) for i in range(len(ser) - 15, len(ser))]
                typical = sorted(moves)[len(moves) // 2] or 0.01
                last = ser[-1] / ser[-2] - 1
                if (c.get("signal") == "LONG" and last >= max(0.06, 3 * typical)) or \
                   (c.get("signal") == "SHORT" and last <= -max(0.06, 3 * typical)):
                    delta -= 1
                    notes.append(f"chasing — last day {last*100:+.1f}% (≈{abs(last)/typical:.0f}× a normal day); "
                                 f"better entry on a pullback")
        except Exception:
            pass
        # 8+/10 must be backed by the cross-check, not just the chart + debate:
        # if a lens that had an opinion DISAGREED, cap at 7 (CAAP: backtested
        # strategies voted SHORT, still scored 8).
        conf = (c.get("confluence") or {}).get("lenses") or {}
        if any(isinstance(v, dict) and v.get("agrees") is False for v in conf.values()):
            cap = min(cap or 10, 7)
            notes.append("a cross-check lens disagreed — capped at 7")
        after = max(1, min(9, before + delta))
        if cap is not None:
            after = min(after, cap)
        c["conviction"] = after
        if notes:
            c.setdefault("lineage", []).append({
                "stage": "insider_events", "verdict": None, "conviction": after,
                "detail": f"Conviction {before} → {after}: " + "; ".join(notes)})


_TRACK_CACHE: dict = {"at": 0, "rows": []}


def _conviction_track(conv) -> dict | None:
    """Real results of past paper trades at this conviction level, so every
    card shows how often this kind of call has actually worked — not a
    promise, just the record so far."""
    import time as _t
    try:
        if _t.time() - _TRACK_CACHE["at"] > 600:
            import paper_trades as pt
            _TRACK_CACHE.update(at=_t.time(), rows=pt.category_breakdown().get("by_conviction", []))
        c = int(conv or 0)
        key = "8-10 (high)" if c >= 8 else "6-7 (medium)" if c >= 6 else "≤5 (low)"
        row = next((r for r in _TRACK_CACHE["rows"] if r.get("key") == key), None)
        if row:
            return {"bucket": key, "trades": row.get("trades"), "win_rate": row.get("win_rate"),
                    "total_pnl": row.get("total_pnl"), "reliable": (row.get("trades") or 0) >= 20}
    except Exception:
        pass
    return None


def _risk_plan_safe(card: dict):
    try:
        import risk_engine
        return risk_engine.plan(card)
    except Exception as e:
        print(f"[risk_engine] plan failed for {card.get('ticker')}: {e!r}")
        return None


def card_payload(card: dict) -> dict:
    """Trims a signal card down to what the UI needs (and adds levels)."""
    import analysis
    chart = card.get("chart") or {}
    series = chart.get("series") or []
    price = chart.get("price") or card.get("price")
    return {
        "ticker": card.get("ticker"),
        "name": card.get("name"),
        "signal": card.get("signal"),
        "conviction": card.get("conviction"),
        "score": card.get("score"),
        "price": price,
        "stop": card.get("stop"),
        "target_1": card.get("target_1"),
        "target_2": card.get("target_2"),
        "rr_t1": card.get("rr_t1"),
        "reason": card.get("reason"),
        "trend": card.get("trend"),
        "momentum": card.get("momentum"),
        "technicals_gauge": card.get("technicals_gauge"),
        "synthesis": _synthesis_safe(card),
        "sentiment_velocity": card.get("sentiment_velocity"),
        "cross_listing": card.get("cross_listing"),
        "series": series[-90:],
        "levels": analysis.support_resistance(series, price) if series else None,
        "ta": card.get("ta"),
        "intel": card.get("intel"),
        "source": chart.get("source"),
        "sizing": card.get("sizing"),
        "risk_plan": card.get("risk_plan") or _risk_plan_safe(card),
        "confluence": card.get("confluence"),
        "checklist": _checklist_safe(card),
        "horizon_pref": card.get("horizon_pref"),
        "max_hold_days_pref": card.get("max_hold_days_pref"),
        "confirm": card.get("confirm"),
        "risk_flags": card.get("risk_flags"),
        "insider_read": card.get("insider_read"),
        "audit": card.get("audit"),
        "track_record": _conviction_track(card.get("conviction")),
        "fact_check": card.get("fact_check"),
        "voices_read": card.get("voices_read"),
        "insider_cluster": card.get("insider_cluster"),
        "options_read": card.get("options_read"),
        "catalysts": card.get("catalysts"),
        "sector": card.get("sector"),
        "below_bar": card.get("below_bar"),
        "below_bar_reason": card.get("below_bar_reason"),
        "lineage": card.get("lineage"),
        # Quant-validated tier fields (added 2026-09-09) — None for a
        # normal AI-debated card, populated for a strategy_rank.py card so
        # the UI can badge/evidence it distinctly and never blend the two.
        "tier": card.get("tier"),
        "strategy_id": card.get("strategy_id"),
        "strategy_name": card.get("strategy_name"),
        "win_rate": card.get("win_rate"),
        "profit_factor": card.get("profit_factor"),
        "pooled_trades": card.get("pooled_trades"),
    }


# Named pipeline stages the morning scan moves through — exposed via the job's
# "stage" field so the UI can render an actual staged pipeline (numbered
# steps that light up/complete in order) instead of a bare spinner. Keep this
# list and the set_status(..., stage=N) calls below in sync.
SCAN_STAGES = [
    "Build Universe",         # 0 — movers, Reddit, news scrape
    "Fetch Chart Data",       # 1 — per-ticker OHLC + indicators
    "Score & Rank",           # 2 — pick a wider debate pool by conviction/R:R/sentiment
    "TradingAgents Debate",   # 3 — bull vs bear, the slow part — runs on the whole pool
    "Cross-Check Confluence", # 4 — Kronos + backtested strategies vs the debate, per candidate
    "News & Sentiment",       # 5 — per-ticker intel, only for the FINAL top N
    "Auto Paper-Trade",       # 6 — log signals + open paper positions
]


# ---------------------------------------------------------------------------
# Gold/Crypto tab watchlist — customizable, persisted to a small local JSON
# file (separate from watchlist.json, which is the unrelated stocks-scan
# pinning file from the CLAUDE.md workflow). Nothing here calls a paid API —
# same free openbb_bridge.get_quote() every other price in the app uses.
# ---------------------------------------------------------------------------

from pathlib import Path as _Path

GOLD_WATCHLIST_FILE = _Path(__file__).parent / "gold_watchlist.json"

DEFAULT_WATCHLIST_GROUPS = [
    ("Futures", [("GC=F", "Gold"), ("SI=F", "Silver")]),
    ("Forex", [("EURUSD=X", "EUR/USD"), ("GBPUSD=X", "GBP/USD"), ("JPY=X", "USD/JPY")]),
    ("Crypto", [("BTC-USD", "Bitcoin"), ("ETH-USD", "Ethereum")]),
    ("Indices", [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^DJI", "Dow")]),
]
DEFAULT_WATCHLIST_SYMBOLS = {sym for _, syms in DEFAULT_WATCHLIST_GROUPS for sym, _ in syms}


def _load_watchlist_prefs() -> dict:
    """{"custom": [{"symbol","name"}], "hidden": ["SYM", ...]}. Fails soft to
    an empty-but-valid shape — a corrupted/missing file never breaks the tab,
    it just resets to defaults."""
    try:
        if GOLD_WATCHLIST_FILE.exists():
            data = json.loads(GOLD_WATCHLIST_FILE.read_text())
            return {"custom": data.get("custom", []), "hidden": data.get("hidden", [])}
    except Exception:
        pass
    return {"custom": [], "hidden": []}


def _save_watchlist_prefs(prefs: dict) -> None:
    GOLD_WATCHLIST_FILE.write_text(json.dumps(prefs, indent=2))


def build_watchlist_groups() -> list[tuple[str, list[tuple[str, str]]]]:
    """Default groups minus anything you've removed, plus a 'Your Watchlist'
    group for anything you've searched and added."""
    prefs = _load_watchlist_prefs()
    hidden = set(prefs.get("hidden", []))
    groups = []
    for label, syms in DEFAULT_WATCHLIST_GROUPS:
        kept = [(s, n) for s, n in syms if s not in hidden]
        if kept:
            groups.append((label, kept))
    custom = [(c["symbol"], c.get("name") or c["symbol"]) for c in prefs.get("custom", [])
              if c.get("symbol") not in hidden]
    if custom:
        groups.append(("Your Watchlist", custom))
    return groups


def size_paper_positions(cards: list[dict], alloc_pct: float = 0.20) -> dict[str, dict]:
    """Decides how many shares to auto-paper-trade per signal — AND returns
    enough detail (dollars, % of buying power, basis) for the UI to show its
    work, not just apply a silent number.

    Sizing logic: pulls real buying power from your connected MooMoo account
    (read-only — this only reads a number, never touches the account) and
    deploys `alloc_pct` of it (default 20%) across the tradeable cards,
    weighted by each card's TradingAgents conviction score — a 9/10 call
    gets proportionally more paper capital than a 5/10 call, same way a real
    discretionary sizing decision would lean on conviction. If MooMoo isn't
    connected, falls back to a flat $1,000 notional per card so the feature
    still works without a live account.

    Returns {ticker: {"qty", "notional", "pct_of_power", "basis"}}. "basis"
    is "moomoo" (real buying power used) or "flat" (no live account found —
    fixed $1,000/pick fallback), so the UI can be honest about which one
    produced the number instead of presenting both as equally grounded.

    Weighting, changed 2026-09-10 per direct instruction ("conviction 9-10
    can papertrade buy more, 8 also can buy more, sometimes rise a lot buy
    too less very waste"): conviction weight is now squared instead of
    linear, so the gap between an 8 and a 10 actually shows up in size, not
    just a token ~25% difference. 6->36, 7->49, 8->64, 9->81, 10->100 — a
    10/10 gets ~1.56x the capital of an 8/10 for the same deployable pool,
    versus only 1.25x under the old linear weighting. Applied identically
    to the live-buying-power path AND the flat-$1,000 fallback (the
    fallback used to ignore conviction entirely, sizing an 8 and a 10 the
    same — fixed here too)."""
    tradeable = [c for c in cards if c.get("signal") in ("LONG", "SHORT") and c.get("price")]
    if not tradeable:
        return {}

    def _weight(c: dict) -> float:
        return max(c.get("conviction", 0), 1) ** 2

    # 2026-10-03 (owner: "why only 20%, can use all"): size like a real account instead of "20% of buying power
    # split across today's cards". Capital = your MooMoo total assets (last good reading if OpenD is down) or
    # PAPER_CAPITAL. Each trade risks PAPER_RISK_PCT of capital (default 1.5%; conviction 9-10 ×1.33, 6 ×0.67)
    # to its stop, max 20% of capital per stock, and never more than the paper cash still free — so the whole
    # account can be used, but one bad trade can't sink it. PAPER_SIZING=legacy restores the old 20% split.
    if os.environ.get("PAPER_SIZING", "risk") != "legacy":
        try:
            import risk_engine
            import paper_trades as _pt
            cap, basis = risk_engine.equity()
            open_cost = sum(float(t.get("notional") or 0) for t in _pt.list_trades()
                            if t.get("status") == "open" and t.get("market", "US") == os.environ.get("XANTHUM_MARKET", "US"))
            free = max(0.0, cap - open_cost)
            base_risk = float(__import__("controls").get("PAPER_RISK_PCT", "1.5")) / 100
            out = {}
            for c in sorted(tradeable, key=lambda c: -(c.get("conviction") or 0)):
                px, stop = float(c["price"]), c.get("stop")
                if not stop or float(stop) == px:
                    continue
                stop_pct = abs(px - float(stop)) / px
                conv = c.get("conviction") or 6
                mult = 1.33 if conv >= 9 else 1.0 if conv >= 7 else 0.67
                dollars = min(cap * base_risk * mult / max(stop_pct, 0.02), cap * 0.20, free)
                qty = int(dollars / px)
                if qty < 1:
                    continue
                notional = round(qty * px, 2)
                free -= notional
                out[c["ticker"]] = {"qty": qty, "notional": notional, "pct_of_power": round(notional / cap * 100, 2),
                                    "basis": "risk", "capital": round(cap, 2), "capital_basis": basis,
                                    "risk_pct": round(base_risk * mult * 100, 2)}
            return out
        except Exception as e:
            print(f"[paper sizing] risk sizing failed, using legacy: {e!r}")

    import moomoo_bridge
    power = None
    try:
        summary = moomoo_bridge.get_account_summary()
        power = summary.get("power") if summary else None
    except Exception:
        power = None
    try:   # a market terminal can run on a virtual paper account (e.g. Malaysia: RM100,000)
        _pc = float(os.environ.get("PAPER_CAPITAL", "0") or 0)
        if _pc > 0:
            power = _pc
    except Exception:
        pass

    result: dict[str, dict] = {}
    if power and power > 0:
        total_weight = sum(_weight(c) for c in tradeable)
        deployable = power * alloc_pct
        for c in tradeable:
            weight = _weight(c) / total_weight
            dollars = deployable * weight
            qty = int(dollars / c["price"])
            if qty >= 1:
                notional = qty * c["price"]
                result[c["ticker"]] = {
                    "qty": qty,
                    "notional": round(notional, 2),
                    "pct_of_power": round(notional / power * 100, 2),
                    "basis": "moomoo",
                }
    else:
        # No live account data — $1,000 is the baseline for an 8/10 (64),
        # scaled by the same squared-conviction curve so a 10/10 still gets
        # noticeably more paper capital than an 8/10 even without a live
        # buying-power number to split.
        for c in tradeable:
            base_notional = 1000 * (_weight(c) / 64)
            qty = round(base_notional / c["price"], 4)
            if qty > 0:
                result[c["ticker"]] = {
                    "qty": qty,
                    "notional": round(qty * c["price"], 2),
                    "pct_of_power": None,
                    "basis": "flat",
                }
    return result


def setup_auto_tradeable(c: dict) -> bool:
    """2026-10-03 (owner target: 20%/yr). Portfolio backtest Jul 2021-Oct 2026: auto-trading ONLY the
    volume-confirmed breakout setup at 2% risk = ~22%/yr (max drop -18%); both setups at 1% = ~12.5%/yr.
    Morning Scan trend-rule cards are still shown and Telegrammed — just not auto-paper-traded.
    AUTO_TRADE_SETUPS=all restores the old behaviour. Voices/Serenity picks (origin set) are unaffected."""
    # 2026-10-18: tested setups SHOCK + LEADER DIP (research/us_swing_refine_20261018.py) are auto-paper-traded too.
    allowed = os.environ.get("AUTO_TRADE_SETUPS", "leader_dip,etf_dip")
    if allowed == "all" or c.get("origin"):
        return True
    names = {("breakout_volume" if x.strip() == "breakout" else x.strip()) for x in allowed.split(",")}
    return c.get("setup") in names


def paper_data_lane(cards: list[dict]) -> list[str]:
    """2026-10-19 (owner: "paper trade data too slow — we need more swing trades to collect data").
    Every Morning Scan LONG/SHORT card that the tested-setup gate did NOT auto-trade (trend cards etc.)
    gets a small fixed-size paper trade in its OWN category "Swing data lane" (strategy_id scan:data),
    so the tested lanes' records stay clean while the engine collects many more graded swing outcomes.
    Same audit/blocked/below-bar gates, card stop/targets, time exit DATA_LANE_HOLD sessions.
    DATA_LANE=0 off, DATA_LANE_USD (default 500), DATA_LANE_MIN_CONV (default 5)."""
    if os.environ.get("DATA_LANE", "1") == "0":
        return []
    added = []
    try:
        import paper_trades as pt
        usd = float(os.environ.get("DATA_LANE_USD", "500"))
        floor = int(os.environ.get("DATA_LANE_MIN_CONV", "5"))
        hold = int(os.environ.get("DATA_LANE_HOLD", "10"))
        open_now = {t["ticker"].upper() for t in pt.list_trades() if t["status"] == "open"}
        today = datetime.now().strftime("%Y-%m-%d")
        done_today = {t["ticker"].upper() for t in pt.list_trades()
                      if str(t.get("strategy_id") or "") == "scan:data" and str(t.get("entry_date") or "")[:10] == today}
        for c in cards:
            tk = (c.get("ticker") or "").upper()
            if c.get("signal") not in ("LONG", "SHORT") or not c.get("price") or not c.get("stop"):
                continue
            if tk in open_now or tk in done_today or c.get("origin") or setup_auto_tradeable(c):
                continue
            if (c.get("audit") or {}).get("blocked") or (c.get("conviction") or 0) < floor:
                continue
            qty = round(usd / float(c["price"]), 4) if not tk.endswith(".KL") else max(100, int(usd * 4 / float(c["price"]) // 100 * 100))
            if qty <= 0:
                continue
            trade = pt.add_trade(tk, c["price"], qty, name=c.get("name") or tk,
                                 source=f"Auto · Swing data lane {c['signal']} · conviction {c.get('conviction')}/10 · ${usd:,.0f}",
                                 direction="SHORT" if c["signal"] == "SHORT" else "LONG",
                                 stop=c.get("stop"), target_1=c.get("target_1"), target_2=c.get("target_2"),
                                 strategy_id="scan:data",
                                 extra={"hold_days": int(round(hold * 1.4)), "exit_rule": f"time exit ({hold} sessions, data lane)",
                                        "setup": c.get("setup") or "trend"})
            open_now.add(tk)
            added.append(trade["id"])
            try:
                import post_mortem
                post_mortem.snapshot(trade["id"], c)
            except Exception:
                pass
        if added:
            print(f"[paper] data lane: {len(added)} extra swing paper trade(s)")
    except Exception as e:
        print(f"[paper] data lane failed (non-fatal): {e!r}")
    return added


def paper_backfill_today() -> list[str]:
    """Every card recommended TODAY (US and Malaysia scans, plus the NV+PM picks)
    that clears the auto-trade gates must be paper-traded — whichever code path
    or cached scan produced it. Skips anything already open. Idempotent."""
    added = []
    try:
        import paper_trades as pt
        import scan_dedup
        floor = int(os.environ.get("AUTO_TRADE_MIN_CONVICTION", "6"))
        open_now = {(t["ticker"].upper(), (t.get("direction") or "LONG")) for t in pt.list_trades()
                    if t["status"] == "open" and t.get("horizon") != "LONG"}
        cards = []
        for k, v in (scan_dedup._load() or {}).items():
            if k.startswith(scan_dedup._today() + "|"):
                cards += (v.get("result") or {}).get("cards", []) or []
        try:
            import voices_pick
            cards += [p["card"] for p in voices_pick.today().get("picks", []) if p.get("card")]
        except Exception:
            pass
        try:
            import serenity_desk
            cards += serenity_desk.researched_cards_today()
        except Exception:
            pass
        top = [c for c in cards if c.get("signal") in ("LONG", "SHORT") and c.get("price")]
        sizing = size_paper_positions([c for c in top if not (c.get("sizing") or {}).get("qty")]) if any(
            not (c.get("sizing") or {}).get("qty") for c in top) else {}
        for c in top:
            if c.get("below_bar") or (c.get("audit") or {}).get("blocked") or c.get("tier") == "quant_validated" or (c.get("conviction") or 0) < floor:
                continue
            if c.get("origin") in ("NV+PM", "SERENITY") and os.environ.get("VOICES_AUTOTRADE", "0") == "0":
                continue  # Notable Voices picks are never paper-traded (owner 2026-11-04)
            if not setup_auto_tradeable(c):
                continue  # shown, but only breakout setups are auto-paper-traded (AUTO_TRADE_SETUPS)
            if (c.get("conviction") or 0) < int(os.environ.get("CONFIRM_GATE_BYPASS_CONVICTION", "7")) and not (c.get("confirm") or {}).get("confirmed", True):
                continue  # conviction 6 still needs the 2-scan confirm
            d = "SHORT" if c["signal"] == "SHORT" else "LONG"
            if (c["ticker"].upper(), d) in open_now:
                continue
            info = c.get("sizing") or sizing.get(c["ticker"]) or {}
            if not info.get("qty"):
                continue
            tag = {"NV+PM": "Notable Voices + Prediction pick", "SERENITY": "Serenity pick"}.get(c.get("origin"), "Morning Scan")
            trade = pt.add_trade(c["ticker"], c["price"], info["qty"], name=c.get("name") or c["ticker"],
                                 source=f"Auto · {tag} {c['signal']} · conviction {c['conviction']}/10 · {info['qty']} shares "
                                        f"(${info.get('notional', 0):,.0f})",
                                 direction=d, stop=c.get("stop"), target_1=c.get("target_1"), target_2=c.get("target_2"),
                                 strategy_id=c.get("strategy_id"),
                                 extra=({"hold_days": int(round(c["hold_days"] * 1.4)), "exit_rule": f"time exit ({c['hold_days']} sessions, tested {c.get('setup')})",
                                         "setup": c.get("setup")} if c.get("hold_days") else None))
            open_now.add((c["ticker"].upper(), d))
            added.append(trade["id"])
            try:
                import post_mortem
                post_mortem.snapshot(trade["id"], c)
            except Exception:
                pass
        added += paper_data_lane(top)
        # LONG-term ideas (3-6 months) — own gate, own dedupe key, own horizon tag
        try:
            import horizons
            long_floor = horizons.LONG_MIN_CONVICTION
            open_long = {t["ticker"].upper() for t in pt.list_trades()
                         if t["status"] == "open" and t.get("horizon") == "LONG"}
            for k, v in (scan_dedup._load() or {}).items():
                if not k.startswith(scan_dedup._today() + "|"):
                    continue
                for c in (v.get("result") or {}).get("long_cards", []) or []:
                    tk = c["ticker"].upper()
                    q = (c.get("sizing") or {}).get("qty")
                    if tk in open_long or not q or (c.get("conviction") or 0) < long_floor:
                        continue
                    trade = pt.add_trade(tk, c["price"], q, name=c.get("name") or tk,
                                         source=f"Auto · Long-term LONG · conviction {c['conviction']}/10 · {q} shares "
                                                f"(${(c.get('sizing') or {}).get('notional', 0):,.0f})",
                                         direction="LONG", stop=c.get("stop"), target_1=c.get("target_1"),
                                         target_2=c.get("target_2"), horizon="LONG")
                    open_long.add(tk)
                    added.append(trade["id"])
        except Exception as e:
            print(f"[paper] long-horizon backfill failed (non-fatal): {e!r}")
        if added:
            print(f"[paper] backfilled {len(added)} of today's recommended trades")
    except Exception as e:
        print(f"[paper] backfill failed (non-fatal): {e!r}")
    return added


def job_scan(jid: str, mode: str = "both", risk: str | None = None,
             sector: str | None = None, horizon: str | None = None,
             max_hold_days: int | None = None, resume: bool = False,
             market: str = "US", source: str = "manual"):
    """ONE scan per day, one list (2026-09-28). The web "Buy ideas" button and
    the 09:35 auto scan used to be two separate runs with two separate paid
    debates — same day, MU came out 7/10 in one and 5/10 in the other, so the
    dashboard and the Telegram message showed different lists. Now every
    scan runs as "both" (cached once per day) and buy/short just FILTER that
    same result, so web and Telegram always agree."""
    result = _job_scan_core(jid, "both", risk, sector, horizon, max_hold_days, resume, market)
    if isinstance(result, dict) and result.get("cards") is not None and "insider_buys" not in result \
            and not result.get("cancelled") and (market or "US").upper() == "US":
        # A scan cached before scan_extras existed — add insider buying +
        # voices now (insider/drift is free data; voices uses its cache/budget).
        try:
            import scan_extras, special_setups, scan_dedup
            uni = [c["ticker"] for c in result["cards"]] + special_setups._universe()
            ex = scan_extras.gather(uni, progress=lambda m, p: set_status(jid, m, p))
            scan_extras.annotate(result["cards"], ex)
            result.update({"insider_buys": ex["insider_buys"], "earnings_drift": ex["earnings_drift"], "congress_buys": ex.get("congress_buys", []),
                           "voices": ex["voices"]})
            scan_dedup.save("both", "US", {k: v for k, v in result.items() if k != "from_cache"}, source="extras")
            import scan_telegram
            scan_telegram.push_extras(result)
        except Exception as e:
            print(f"[job_scan] late scan extras failed: {e!r}")
    if isinstance(result, dict) and result.get("cards") is not None and not result.get("cancelled") \
            and (market or "US").upper() == "US" and os.environ.get("ROTATION_PICKS", "1") != "0":
        # 2026-10-15: sector-rotation buy list + holdings check ride in every scan (cached per day; refreshed if older than 3h)
        try:
            _rot = result.get("rotation") or {}
            _age = (datetime.now() - datetime.fromisoformat(_rot["at"])).total_seconds() if _rot.get("at") else 1e9
            if _age > 3 * 3600:
                import rotation_picks, scan_dedup
                set_status(jid, "Sector rotation: where the money is going…", 96)
                result["rotation"] = rotation_picks.run_for_scan()
                if result["rotation"]:
                    scan_dedup.save("both", "US", {k: v for k, v in result.items() if k != "from_cache"}, source="rotation")
        except Exception as e:
            print(f"[job_scan] rotation picks failed (non-fatal): {e!r}")
    if isinstance(result, dict) and result.get("cards") is not None and not result.get("cancelled") \
            and (market or "US").upper() == "US" and os.environ.get("MARKET_BRAIN", "1") != "0":
        # 2026-10-18: market brain — regime + tested playbook + economist note on every scan; per-card regime line
        try:
            import market_brain, scan_dedup
            set_status(jid, "Market brain: reading the whole market…", 97)
            if not result.get("brain") or (result["brain"].get("at") or "")[:10] != datetime.now().strftime("%Y-%m-%d"):
                result["brain"] = market_brain.for_scan()
            market_brain.attach(result.get("cards") or [])
            try:                                                # 2026-10-19 pipeline card: sector money-flow line per card
                import rotation_radar
                for _c in result.get("cards") or []:
                    _c["rotation_note"] = rotation_radar.card_note(_c.get("ticker", ""))
            except Exception:
                pass
            try:   # 2026-10-19 owner prompts on every card: peer comparison + bear case (data-ranked, no AI cost)
                import peer_bear
                set_status(jid, "Peer comparison + bear case on each card…", 98)
                peer_bear.attach(result.get("cards") or [])
            except Exception as e:
                print(f"[job_scan] peer/bear failed (non-fatal): {e!r}")
            if result.get("brain"):
                scan_dedup.save("both", "US", {k: v for k, v in result.items() if k != "from_cache"}, source="brain")
        except Exception as e:
            print(f"[job_scan] market brain failed (non-fatal): {e!r}")
    if isinstance(result, dict):
        unaudited = [c for c in result.get("cards") or [] if not c.get("audit")]
        if unaudited:
            try:
                import signal_audit
                signal_audit.audit_cards(unaudited, source="cached-scan")
                result["cards"].sort(key=lambda c: (bool(c.get("below_bar")), -(c.get("conviction") or 0)))
            except Exception as e:
                print(f"[job_scan] audit of cached cards failed: {e!r}")
        for c in result.get("cards") or []:
            if not c.get("risk_plan") or c.get("audit", {}).get("fixes"):
                c["risk_plan"] = _risk_plan_safe(c)
            c["track_record"] = _conviction_track(c.get("conviction"))
        # Same scan → Telegram once a day, whoever triggered it (2026-09-29).
        if not result.get("cancelled") and not result.get("error") and ((market or "US").upper() == "US" or (market or "").upper() == "MY"):
            try:
                import scan_telegram
                scan_telegram.push(result, source)
                # Researched Voices/Prediction pick(s) join the scan, once a day. PDF only on request.
                if os.environ.get("VOICES_PICK_AFTER_SCAN", "0") == "1":
                    import voices_pick
                    voices_pick.run_async(result)
            except Exception as e:
                print(f"[job_scan] telegram push failed (non-fatal): {e!r}")
    if isinstance(result, dict) and not result.get("cancelled"):
        paper_backfill_today()
    if not isinstance(result, dict) or mode not in ("buy", "short"):
        return result
    for c in result.get("cards") or []:
        if not c.get("risk_plan"):
            c["risk_plan"] = _risk_plan_safe(c)
    want = "LONG" if mode == "buy" else "SHORT"
    out = dict(result)
    out["cards"] = [c for c in (result.get("cards") or []) if c.get("signal") == want]
    out["filtered_from_daily_scan"] = True
    return out


def _job_scan_core(jid: str, mode: str = "both", risk: str | None = None,
             sector: str | None = None, horizon: str | None = None,
             max_hold_days: int | None = None, resume: bool = False,
             market: str = "US"):
    """Full morning scan: universe → chart signals → debates → intel → auto
    paper trade. Every stage reports both a status line and a `stage` index
    (see SCAN_STAGES) so the UI can show a real pipeline, not just a spinner.

    mode: "buy" (LONG only), "short" (SHORT only), or "both" (default — no
    filter, same as before this parameter existed). Filtering happens BEFORE
    ranking/top-N selection, not after, so e.g. "buy" mode actually finds
    the top 5 LONG setups rather than filtering a top-5-of-everything list
    down to however many happened to be LONG.

    The four params below are all optional — leaving them all unset is the
    "General" scan mode (identical behavior to before this existed). Setting
    any of them is "Custom" mode:
      risk: "low" (require conviction>=7 and R:R>=2 — fewer, higher-bar
            setups), "medium" (default thresholds, no extra filter), "high"
            (allow conviction>=5 — more, looser setups). Real filters, not
            cosmetic — they actually change what gets shown.
      sector: substring match against each ticker's real sector (via
            openbb_bridge), case-insensitive. A ticker whose sector can't be
            looked up is excluded when this filter is set, rather than
            silently let through — a filter that sometimes doesn't filter
            isn't a filter.
      horizon / max_hold_days: attached to each card as a label only —
            XANTHUM's chart read is Daily/4H either way, there's no separate
            short-vs-long-term scanning engine yet, so these are shown
            plainly as "your stated preference" rather than pretending they
            changed the underlying scan."""
    import os
    import run as runner
    from atlas_bridge import get_stock_data, atlas_health_check
    from scanner import run_scan, score_candidate
    from intel import get_intel
    import scan_progress

    from scanner import MARKET_CURRENCY, MARKET_SYMBOL

    resumed = False
    saved = scan_progress.load_for_resume(mode, risk, sector, horizon, max_hold_days, market) if resume else None
    if saved:
        resumed = True
        market = (market or "US").upper()
        currency, currency_symbol = MARKET_CURRENCY.get(market, "USD"), MARKET_SYMBOL.get(market, "$")
        universe = saved["universe"]
        reddit_counts = saved["reddit_counts"]
        cards = saved["cards"]
        start_index = saved["next_index"]
        set_status(jid, f"Resuming — {start_index}/{len(universe)} tickers already read, "
                        "picking up where it stopped…", 10, stage=1)
    else:
        # Dedup gate, added 2026-09-17: don't burn a second full paid debate
        # run for a mode/market combo already scanned today — see
        # scan_dedup.py's own docstring for why (mode, market) is the cache
        # key and risk/sector/horizon deliberately aren't. Only a fresh,
        # non-resumed scan attempt hits this — resume is continuing
        # unfinished work, not a redundant repeat of finished work.
        import scan_dedup
        cached = scan_dedup.get_cached(mode, market)
        if cached:
            set_status(jid, "Already scanned today for this mode/market — showing this morning's "
                            "result (no repeat debate run, no extra cost).", 100,
                       stage=len(SCAN_STAGES) - 1)
            return {**cached, "from_cache": True}

        market = (market or "US").upper()
        universe_desc = ("movers, Reddit and news" if market == "US"
                         else f"today's curated {market} large-cap list")
        set_status(jid, f"Building today's universe from {universe_desc}…", 8, stage=0)
        scan = run_scan(dry_run=False, market=market)
        universe = scan["universe"]
        reddit_counts = scan["reddit_counts"]
        currency, currency_symbol = scan["currency"], scan["currency_symbol"]

        # Log today's mention counts for sentiment-velocity tracking — see
        # sentiment_history.py. Only meaningful for the US market, since
        # HK/MY don't have a reddit_counts source at all yet (empty dict is
        # harmless to log, just contributes nothing).
        try:
            import sentiment_history
            sentiment_history.record(reddit_counts)
        except Exception as e:
            print(f"[job_scan] sentiment_history.record failed (non-fatal): {e!r}")

        if sector:
            set_status(jid, f"Filtering universe to '{sector}' sector…", 9, stage=0)
            import openbb_bridge
            kept = []
            for tk in universe:
                try:
                    fund = openbb_bridge.get_fundamentals(tk)
                    if fund and fund.get("sector") and sector.lower() in fund["sector"].lower():
                        kept.append(tk)
                except Exception:
                    pass  # unlookupable ticker — excluded, not silently kept
            universe = kept

        cards = []
        start_index = 0
        scan_progress.start(mode, risk, sector, horizon, max_hold_days, universe, reddit_counts, market)

    atlas_health_check()
    data_gaps: list[dict] = []
    for i in range(start_index, len(universe)):
        if is_cancelled(jid):
            # Chart-read is the cheap, no-LLM stage — nothing spent on the
            # tickers from here on, and everything read so far is saved so
            # "Resume" picks up exactly at this ticker, not from scratch.
            scan_progress.save_tick(cards, i, status="cancelled")
            return {"cards": [], "universe": len(universe), "paper_added": 0,
                    "cancelled": True, "cancelled_at_stage": "chart read",
                    "progress": {"done": i, "total": len(universe)}}
        tk = universe[i]
        set_status(jid, f"Reading charts… {i + 1}/{len(universe)} ({tk})",
                   10 + int(25 * (i + 1) / max(1, len(universe))), stage=1)
        chart = get_stock_data(tk)
        # Bad-price guard, added 2026-09-18: a chart fetch that errors
        # outright was already handled (falls back to the "unavailable"
        # stub, see get_stock_data), but one that returns a *malformed*
        # price — NaN from a pandas op on incomplete data, rather than a
        # clean None/exception — slipped straight through into a full
        # signal card and got pushed to Telegram as "Entry $nan · Stop
        # $None · T1 $None" (SDGR/GNRC/VICR/BHVN/TEM, 2026-09-18 09:35 and
        # 14:26 auto/on-demand scans). Catch it here, before a card is even
        # built, and drop the ticker from this scan the same way a fully
        # failed fetch already is — better to silently skip one candidate
        # than show a garbage NO TRADE card with a price that isn't real.
        _price = chart.get("price") if isinstance(chart, dict) else None
        if _price is None or not isinstance(_price, (int, float)) or not math.isfinite(_price):
            # 2026-09-30 (MU): never drop a stock silently. Retry once after a
            # pause; if it still has no price it goes on the DATA GAPS list that
            # is shown in the scan, the Telegram summary and the PDF.
            import time as _t
            _t.sleep(1.5)
            chart = get_stock_data(tk)
            _price = chart.get("price") if isinstance(chart, dict) else None
        if _price is None or not isinstance(_price, (int, float)) or not math.isfinite(_price):
            data_gaps.append({"ticker": tk, "why": (chart or {}).get("error") or "no usable price from any source"})
            scan_progress.save_tick(cards, i + 1, status="running")
            continue
        c = runner.build_signal_card(tk, chart, False)
        c["score"] = score_candidate(c["conviction"], c["rr_t1"], reddit_counts.get(tk, 0), 0)
        c["market"] = market
        c["currency"] = currency
        c["currency_symbol"] = currency_symbol
        try:
            import sentiment_history
            c["sentiment_velocity"] = sentiment_history.velocity_for(tk, reddit_counts.get(tk, 0))
        except Exception:
            c["sentiment_velocity"] = None
        # Cross-listing divergence — only returns non-None for the small,
        # curated set of tickers that are genuinely dual-listed (see
        # cross_listing.py); every other ticker gets None at effectively
        # zero cost (a dict lookup) so this is safe to run on every card.
        try:
            import cross_listing
            c["cross_listing"] = cross_listing.check_divergence(tk)
        except Exception:
            c["cross_listing"] = None
        # Remember every ticker the morning scan actually reads a chart for
        # (not just ones you later click into Research) — same local memory
        # the autocomplete box checks, so a ticker the scan surfaced days ago
        # is just as findable by name as one you searched by hand.
        try:
            import researched_tickers
            researched_tickers.record(tk, name=c.get("name") or "")
        except Exception:
            pass
        if horizon:
            c["horizon_pref"] = horizon
        if max_hold_days:
            c["max_hold_days_pref"] = max_hold_days
        cards.append(c)
        scan_progress.save_tick(cards, i + 1, status="running")

    if is_cancelled(jid):
        scan_progress.save_tick(cards, len(universe), status="cancelled")
        return {"cards": [], "universe": len(universe), "paper_added": 0,
                "cancelled": True, "cancelled_at_stage": "chart read",
                "progress": {"done": len(universe), "total": len(universe)}}

    set_status(jid, f"Scoring and ranking {len(cards)} candidates…", 35, stage=2)
    # 'Setups forming' tier (2026-09-27): charts that are ONE condition away
    # from a LONG, with the exact trigger to watch — so even a day with no
    # buy still gives a real watchlist. Never auto-alerted or paper-traded.
    if data_gaps and len(data_gaps) / max(1, len(universe)) > 0.05:
        try:
            import telegram_bridge
            telegram_bridge.send("top5", f"🚨 DATA OUTAGE: {len(data_gaps)} of {len(universe)} scan stocks returned no price "
                                         f"({', '.join(g['ticker'] for g in data_gaps[:12])}). Today's scan is incomplete — treat 'no signal' as unknown.")
        except Exception:
            pass
    forming = []
    for c in cards:
        f = c.get("forming")
        if f:
            sma = (c.get("chart") or {}).get("sma") or {}
            above200 = bool(sma.get("SMA200") and c.get("price") and c["price"] > sma["SMA200"])
            forming.append({"ticker": c["ticker"], "name": c.get("name") or c["ticker"],
                            "price": c.get("price"), "currency_symbol": c.get("currency_symbol", "$"),
                            "kind": f["kind"], "trigger": f["trigger"], "level": f["level"],
                            "above_200d": above200})
    forming.sort(key=lambda x: (not x["above_200d"], x["kind"] != "wait_pullback"))
    forming = forming[:12]
    if mode == "buy":
        cards = [c for c in cards if c.get("signal") == "LONG"]
    elif mode == "short":
        cards = [c for c in cards if c.get("signal") == "SHORT"]
    if risk == "low":
        cards = [c for c in cards if c.get("conviction", 0) >= 7 and (c.get("rr_t1") or 0) >= 2]
    elif risk == "high":
        cards = [c for c in cards if c.get("conviction", 0) >= 5]
    cards.sort(key=lambda c: c["score"], reverse=True)

    # Buy-side stricter engine, added 2026-09-05: don't waste a debate slot
    # (or an alert) on a ticker you already hold. A fresh "STRONG BUY" on
    # something already sitting in your MooMoo portfolio isn't a new idea —
    # it's noise duplicating what position_watcher.py already tracks for
    # held positions (level touches, daily digest, profit-protect). Morning
    # Scan's job is surfacing NEW ideas; ongoing management of what you
    # already hold is position_watcher's job, which now runs its own
    # stricter debate-aware check. Dropped BEFORE the debate runs, not after,
    # so the freed slot goes to a genuinely new candidate instead of paying
    # for a debate on a card that would be suppressed anyway.
    try:
        import moomoo_bridge
        held = {p.get("ticker") for p in (moomoo_bridge.get_positions() or []) if p.get("ticker")}
    except Exception:
        held = set()
    if held:
        cards = [c for c in cards if c.get("ticker") not in held]

    # Final top-N shown — raised 3->5 on 2026-09-17 per direct request now
    # that per-debate LLM cost (Qwen) is low enough that 5 a scan is no
    # longer a real concern. The DEBATE pool is wider than that —
    # CONFLUENCE_POOL_N candidates all get the full debate AND a cross-check
    # against Kronos + the 11 backtested strategies, and only the ones with
    # the strongest cross-method agreement make it into the final top N.
    # This is the extra process asked for: more candidates go through more
    # independent checks, and only the ones multiple methods actually agree
    # on get promoted — not just whichever scored highest on the initial
    # chart-rules pass. Costs more (a wider debate pool = more LLM calls) —
    # the DeepSeek-first cost-saver escalation in run.py already offsets
    # most of that if DEEPSEEK_API_KEY is set.
    top_n = int(os.environ.get("TA_TOP_N", "5"))
    pool_n = max(top_n, int(os.environ.get("CONFLUENCE_POOL_N", "5")))
    # 2026-10-19 (owner: Qwen/AI cost too high, "AI debate top 3 only but the rest must still have the pipeline —
    # insider, news, catalyst, all"): only the DEBATE_TOP_N best-scoring candidates get the paid multi-agent
    # AI debate; the next ones up to SCAN_CARDS_N still become full cards through every non-debate step
    # (confluence of backtested strategies, insider/event gate, catalyst gate, chain, market brain, risk flags,
    # audit) — they just show "AI debate not run" and cannot score above UNDEBATED_MAX_CONV.
    # DEBATE_TOP_N=0 restores the old behaviour (debate everything in the pool).
    _debate_n = int(os.environ.get("DEBATE_TOP_N", "3"))
    if _debate_n > 0:
        cards_n = max(top_n, int(os.environ.get("SCAN_CARDS_N", "8")))
        _bo = [c for c in cards if c.get("setup") == "breakout_volume" and c.get("signal") == "LONG"][:_debate_n]
        _rest = [c for c in cards if c not in _bo]
        debate_pool = (_bo + _rest)[:_debate_n]
        # 2026-11-01 (owner: "turn off daily debate"): SCAN_DEBATE=0 -> no AI debate in the Morning Scan at all;
        # every card still runs all non-debate steps, capped at UNDEBATED_MAX_CONV. Manual Research still debates.
        if os.environ.get("SCAN_DEBATE", "1") == "0":
            debate_pool = []
        _extra = [c for c in cards if c not in debate_pool and c.get("signal") in ("LONG", "SHORT")]
        _extra = _extra[:max(0, cards_n - len(debate_pool))]
        _undeb_cap = int(os.environ.get("UNDEBATED_MAX_CONV", "7"))
        for c in _extra:
            c["debated"] = False
            before = c.get("conviction")
            if (c.get("conviction") or 0) > _undeb_cap:
                c["conviction"] = _undeb_cap
            c.setdefault("lineage", []).append({
                "stage": "debate", "verdict": "not_run", "conviction": c.get("conviction"),
                "detail": f"AI debate not run — it is switched off (or limited to the top {_debate_n}) to keep AI cost down. Everything else (insiders, catalysts, news, market, backtested "
                          f"strategies) still ran. Conviction is capped at {_undeb_cap}/10 without a debate"
                          + (f" (was {before})." if before != c.get("conviction") else "."),
            })
        pool = debate_pool + _extra
        top_n = cards_n
    else:
        _bo_max = int(os.environ.get("BREAKOUT_DEBATE_MAX", "8"))
        _bo = [c for c in cards if c.get("setup") == "breakout_volume" and c.get("signal") == "LONG"][:_bo_max]
        _rest = [c for c in cards if c not in _bo]
        pool = _bo + _rest[:max(0, pool_n - len(_bo))]
        debate_pool = pool
        top_n = max(top_n, len(_bo))          # let every debated breakout reach the final cards

    if is_cancelled(jid):
        # Not resumable past this point — the debate pool below is one batch
        # call, there's no "N of M tickers debated" checkpoint inside it —
        # but stopping here still saves the entire debate stage's LLM cost,
        # which is the expensive part.
        scan_progress.save_tick(cards, len(universe), status="cancelled")
        return {"cards": [], "universe": len(universe), "paper_added": 0,
                "cancelled": True, "cancelled_at_stage": "before debate"}

    set_status(jid, f"Running the 4-analyst bull/bear debate on {len(debate_pool)} tickers "
                    "— this is the slow part…", 42, stage=3)
    on_date = datetime.now().strftime("%Y-%m-%d")
    if debate_pool:
        runner.run_debates(debate_pool, on_date)

    # Cache every successful debate from the pool (not just the final top N)
    # so looking any of these tickers up again today — Research tab, a
    # position deep-dive — reuses this result instantly instead of re-running
    # the whole debate from scratch.
    import debate_cache
    for c in debate_pool:
        debate_cache.save(c["ticker"], on_date, c.get("ta"))

    # Resolve any past-scan tickers that now have enough real price history —
    # XANTHUM has no fixed watchlist, so a ticker's pending Track Record entry
    # only ever gets a chance to resolve when it happens to be re-scanned or
    # a sweep like this runs. Piggybacked on every morning scan; fails soft
    # and never blocks the scan itself if it errors.
    try:
        import track_record
        track_record.resolve_all_pending()
    except Exception:
        pass

    # Same opportunistic sweep as track_record above, but for the per-lens
    # hit-rate tracker (lens_track_record.py, added 2026-09-18) — resolves
    # any Kronos/TradingAgents/strategies/SMC votes logged HOLD_DAYS+ ago
    # against real price now available, so "is Kronos really accurate"
    # has a real, growing answer instead of a guess.
    try:
        import lens_track_record
        lens_track_record.resolve_all_pending()
    except Exception:
        pass

    # Same pattern again for the Bursa pre-earnings volume-anomaly watcher
    # (pre_earnings_watch.py, rebuilt 2026-09-19): one tick per mid-cap
    # ticker checking for a confirmed near-report volume spike, plus a
    # resolve sweep so its real win rate accumulates from actual outcomes
    # instead of the backtest assumption that motivated the tightened rule.
    # This never feeds into conviction/confluence/paper-trading above —
    # it's watch-only until pre_earnings_watch.win_rate() has enough
    # resolved samples to trust.
    try:
        if os.environ.get("XANTHUM_MARKET", "US") == "MY":   # 2026-10-08: Bursa Watch belongs to the MY terminal only
            import pre_earnings_watch
            pre_earnings_watch.resolve_all_pending()
            pre_earnings_watch.scan_watchlist()
    except Exception:
        pass

    set_status(jid, f"Cross-checking {len(pool)} candidates against Kronos "
                    "+ 11 backtested strategies…", 70, stage=4)
    import confluence
    for c in pool:
        try:
            c["confluence"] = confluence.check(c["ticker"], c.get("signal"), c.get("ta"))
        except Exception as e:
            c["confluence"] = {"agree": 0, "total": 0, "lenses": {}, "note": f"confluence check failed: {e}"}
        conf = c["confluence"]
        c.setdefault("lineage", []).append({
            "stage": "confluence", "verdict": None, "conviction": c.get("conviction"),
            "detail": f"{conf.get('agree', 0)}/{conf.get('total', 0)} independent lenses "
                      f"cross-checks that had an opinion (backtested rules, SMC, AI debate) agreed with the chart-read direction.",
        })
        # Log every lens's vote on this ticker now, so it can be graded
        # against real price in ~lens_track_record.HOLD_DAYS days. Logged
        # for every candidate in the debate pool, not just the final top-N —
        # a lens's accuracy shouldn't only be measured on the picks that
        # happened to also pass every other filter, or the sample would be
        # biased toward cases where the lenses already agreed with the
        # chart read.
        try:
            import lens_track_record
            lens_track_record.log_votes(c["ticker"], c.get("price"), conf, on_date)
        except Exception:
            pass

    # Fold confluence into conviction itself, added 2026-09-18: before this,
    # conviction only ever reflected a 2-way check (chart vs. debate
    # agreement — see merge_tradingagents()), while the stronger 4-lens
    # majority check further below only acted as a silent gate AFTER the
    # number was already set. That let a card show conviction 8/10 on the
    # dashboard/Telegram (SMCI, 2026-09-18) while only 1/3 of the wider
    # confluence panel actually agreed, and never get auto-paper-traded
    # despite the visible score implying it should — a real trust problem
    # for a number the user manually trades off of. Now: any card where
    # fewer than half the lenses that returned an opinion agree gets its
    # conviction capped the same way merge_tradingagents() already caps a
    # debate disagreement (down to 5, comfortably below the auto-trade
    # floor) — BEFORE it's displayed, ranked, or pushed to Telegram. So an
    # 8/10 you actually see from now on is guaranteed confluence-backed,
    # not just chart+debate-backed.
    for c in pool:
        lenses = (c.get("confluence") or {}).get("lenses") or {}
        opinions = [v.get("agrees") for v in lenses.values() if isinstance(v, dict) and v.get("agrees") is not None]
        if opinions and sum(1 for o in opinions if o) < (len(opinions) / 2.0):
            before = c.get("conviction")
            c["conviction"] = min(c.get("conviction") or 0, 5)
            if c["conviction"] != before:
                c.setdefault("lineage", []).append({
                    "stage": "confluence_cap", "verdict": None, "conviction": c["conviction"],
                    "detail": f"Conviction capped {before} -> {c['conviction']}/10 — fewer than half of "
                              f"the confluence lenses that had an opinion agreed with the chart-read "
                              f"direction. A score this low never clears the auto-paper-trade floor.",
                })

    # Snapshot of every ticker that actually got a real, paid-for debate —
    # taken right after run_debates() and confluence.check(), before any of
    # the discipline filters below (mode-agreement, majority-confluence,
    # macro dampening, conviction floor, sector cap) can drop anything. Added
    # 2026-09-07 after a real scan ran, charged for 3 full debates, and
    # returned zero cards because every candidate happened to fail one of the
    # stacked filters — the debates still cost real money whether or not a
    # card clears the bar, so "you paid, here's why nothing qualified" is the
    # honest result, not a blank screen with no explanation.
    # Insider + company-event gate (2026-09-29). Before this, insider data
    # was only DISPLAYED on the card — PGEN scored 8/10 on 2026-09-29 while
    # 4 insiders had sold $4.5M (0.16% of the company) in 90 days, the same
    # blind spot as MDB. Now it moves conviction, visibly, in the lineage:
    #   heavy insider selling  → −1 / −2 (LONG capped at 6 if severe)
    #   insider cluster buying → +1
    #   fresh major bad news (CEO exit, guidance cut) → LONG capped at 5
    #   binary event (earnings / investor day) within 3 days → −1 + flag
    set_status(jid, f"Checking insider trades + company events on {len(pool)} candidates…", 74, stage=4)
    apply_insider_event_gate(pool)

    debated_pool = [dict(c) for c in pool]

    # "Buy ideas only" (or "short ideas only") means exactly that — a card
    # whose OWN debate came back and disagreed with the direction has no
    # business being called a buy idea, even though it passed the pre-debate
    # chart filter above. Without this, mode="buy" could still promote a
    # LONG-signal card into the top 5 after TradingAgents' risk manager
    # explicitly recommended SELL on it — the badge said BUY, the Executor's
    # Call said SELL, same card. Drop anything the debate actively disagreed
    # with before ranking, unless doing so would wipe out the whole pool (in
    # which case we'd rather show an honest "nothing agreed today" set than
    # silently return zero).
    if mode in ("buy", "short"):
        agreeing = [c for c in pool
                    if c["confluence"].get("lenses", {}).get("trading_agents", {}).get("agrees") is not False]
        if agreeing:
            pool = agreeing

    # Stronger cross-method agreement, added 2026-09-05: before this, a card
    # only needed the debate itself to not actively disagree — it could still
    # get promoted with just 1 of several confluence lenses (Kronos,
    # backtested strategies) on its side. Now requires a genuine MAJORITY of
    # the independent lenses that actually returned an opinion to agree with
    # the chart-read direction, not just "didn't disagree." A card that fails
    # this is dropped rather than merely deprioritized by the sort below —
    # same "no clean setup, no trade" discipline as the conviction floor,
    # just checking agreement instead of magnitude.
    def _majority_agrees(c: dict) -> bool:
        lenses = (c.get("confluence") or {}).get("lenses") or {}
        opinions = [v.get("agrees") for v in lenses.values() if isinstance(v, dict) and v.get("agrees") is not None]
        if not opinions:
            return True  # no lens had an opinion — don't penalize for missing data
        return sum(1 for o in opinions if o) >= (len(opinions) / 2.0)
    strict_pool = [c for c in pool if _majority_agrees(c)]
    if strict_pool:
        pool = strict_pool

    # Re-rank by cross-method agreement first (how many of TradingAgents /
    # Kronos / backtested-strategies independently agree with the chart-read
    # direction), conviction second, raw score last as the final tiebreak.
    # Disagreement is never hidden — it's just not promoted to the final N.
    pool.sort(key=lambda c: (c["confluence"].get("agree", 0), c.get("conviction", 0), c.get("score", 0)),
              reverse=True)

    # Earnings/macro-risk dampening, added 2026-09-05: earnings_flag() and
    # macro_risk_flag() used to only get pulled AFTER a card already made the
    # final top-N, purely for display — a pick sitting 2 days before
    # earnings, or scanned during a known Fed/CPI/NFP week, got exactly the
    # same conviction and the same shot at the top slot as a totally clean
    # setup. Pulled here instead, before the floor/top-N cut, so a flagged
    # pick has to clear the bar on a DAMPENED score, not its raw one — same
    # network cost as before (one earnings-calendar lookup per candidate),
    # just moved earlier so it can actually change the outcome instead of
    # only annotating it after the fact.
    import intel as _intel
    for c in pool:
        try:
            risk_flags = [f for f in (_intel.earnings_flag(c["ticker"]), _intel.macro_risk_flag()) if f]
        except Exception:
            risk_flags = []
        c["risk_flags"] = risk_flags
        if risk_flags:
            c["conviction"] = max(1, (c.get("conviction") or 0) - len(risk_flags))
    pool.sort(key=lambda c: (c["confluence"].get("agree", 0), c.get("conviction", 0), c.get("score", 0)),
              reverse=True)

    # Conviction floor — added 2026-09-05 after the first real category
    # breakdown (paper_trades.category_breakdown) showed conviction<=5
    # trades were the ONE bucket actually losing money (30% win rate,
    # negative total P&L) while 6-7 and 8-10 were both profitable. This is
    # the FINAL post-debate conviction (after the +2 agree-bump / cap-at-5
    # disagree penalty already applied above), the same number the paper
    # trade's `source` field records — so this filter is validated against
    # the exact data it's meant to improve, not a guess. A card below the
    # floor still gets its NO-TRADE-equivalent treatment: dropped before
    # ranking, no alert, no auto paper trade, no signals_log entry — same as
    # "no clean setup," which is a valid outcome, not a bug.
    min_conviction = int(os.environ.get("MIN_SIGNAL_CONVICTION", "6"))
    for c in pool:
        c.setdefault("lineage", []).append({
            "stage": "conviction_floor", "verdict": None, "conviction": c.get("conviction"),
            "detail": f"Post-debate conviction {c.get('conviction', 0)}/10 vs the "
                      f"{min_conviction}/10 floor — "
                      + ("cleared." if (c.get("conviction") or 0) >= min_conviction else "did not clear."),
        })
    pool = [c for c in pool if (c.get("conviction") or 0) >= min_conviction]

    # Sector exposure cap, added 2026-09-05: 3 "different" ideas that are
    # secretly all the same semiconductor/energy/whatever bet aren't 3
    # independent shots, they're 1 concentrated bet wearing 3 tickers — if
    # that sector turns, all 3 lose together. Caps how many of the final
    # top-N can share a sector. Honest limitation worth knowing: since the
    # debate POOL is already capped to exactly TA_TOP_N/CONFLUENCE_POOL_N
    # candidates (the cost cap from 2026-09-04 — no wider pool to fall back
    # into), there's no "next-best diversified" candidate waiting in reserve
    # once the pool itself is used up. This can only ever REDUCE how many
    # cards you see (trims the worst case of "all 3 are secretly the same
    # bet" down to fewer, more genuinely independent ones) — it can't
    # replace a dropped pick with a different-sector one unless you widen
    # CONFLUENCE_POOL_N past top_n (costs more debates). Default of 2 (not
    # 1) only trims the most extreme case; raise CONFLUENCE_POOL_N if you
    # want real backfill instead of just trimming. Pure lookup (yfinance
    # .info), no extra LLM cost. Unknown/missing sector never blocks a
    # pick — better to show an unlabeled idea than drop it over missing
    # metadata.
    max_per_sector = int(os.environ.get("MAX_PICKS_PER_SECTOR", "2"))
    sector_counts: dict[str, int] = {}
    top: list[dict] = []
    for c in pool:
        if len(top) >= top_n:
            break
        sector = None
        try:
            import openbb_bridge
            fund = openbb_bridge.get_fundamentals(c["ticker"])
            sector = fund.get("sector") if fund else None
        except Exception:
            sector = None
        c["sector"] = sector
        if sector and sector_counts.get(sector, 0) >= max_per_sector:
            continue  # would over-concentrate this sector — skip, let a more diversified idea take the slot
        top.append(c)
        if sector:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1

    # Zero-cards fallback, added 2026-09-07: if every real, debated candidate
    # got filtered out (conviction floor, confluence majority, sector cap,
    # etc.), don't return a silent empty result — the debates already ran
    # and were already billed. Show the best of what was actually debated,
    # clearly marked as below the bar, with the specific reason it didn't
    # qualify, so the scan explains what happened to the money it just
    # spent instead of looking like nothing ran at all. These never get
    # auto-alerted, auto-paper-traded, or written to signals_log — same
    # "no clean setup" treatment as before, just visible instead of hidden.
    if not top and debated_pool:
        min_conviction_shown = int(os.environ.get("MIN_SIGNAL_CONVICTION", "6"))
        debated_pool.sort(key=lambda c: (c.get("conviction", 0), c.get("score", 0)), reverse=True)
        for c in debated_pool[:top_n]:
            conf = c.get("confluence") or {}
            reasons = []
            if (c.get("conviction") or 0) < min_conviction_shown:
                reasons.append(f"conviction {c.get('conviction', 0)}/10 is below the {min_conviction_shown}/10 floor")
            ta = c.get("ta") or {}
            if isinstance(ta, dict) and ta.get("agree") is False:
                reasons.append(f"the AI debate disagreed with the chart-read direction (rated {ta.get('rating')})")
            if conf.get("total") and conf.get("agree", 0) < conf.get("total", 0) / 2.0:
                reasons.append(f"only {conf.get('agree', 0)}/{conf.get('total', 0)} confluence checks agreed")
            c["below_bar"] = True
            c["below_bar_reason"] = ("Reviewed and debated, but didn't clear today's bar — "
                                     + ("; ".join(reasons) if reasons else "didn't meet this scan's discipline filters")
                                     + ". Not auto-alerted or auto-paper-traded.")
            top.append(c)

    # Same-day multi-scan confirmation, added 2026-09-05 — see
    # signal_confirm.py. A fresh idea that's only shown up once this scan
    # gets tagged "not yet confirmed" and is excluded from auto-alert /
    # auto-paper-trade / signals_log below, but the card itself is still
    # shown — nothing is hidden, it's just not acted on until it repeats.
    try:
        import signal_confirm
        for c in top:
            if c.get("below_bar"):
                c["confirm"] = {"confirmed": False, "times_seen": 0, "needed": 0}
                continue  # never counts toward same-signal confirmation — it didn't qualify in the first place
            c["confirm"] = signal_confirm.check(c["ticker"], c.get("signal") or "")
    except Exception:
        for c in top:
            c["confirm"] = {"confirmed": not c.get("below_bar"), "times_seen": 1, "needed": 1}

    # Final lineage entry — confirmation stage, plus below_bar for cards that
    # never cleared. Appended last so the trace on every card in `top`
    # (whether it made the real top-N or came from the below-bar fallback)
    # ends at the same place: what actually happened at the end of the
    # pipeline, not just where it started.
    for c in top:
        c.setdefault("lineage", [])
        if c.get("below_bar"):
            c["lineage"].append({
                "stage": "result", "verdict": "below_bar", "conviction": c.get("conviction"),
                "detail": c.get("below_bar_reason", "Didn't clear this scan's discipline filters."),
            })
        else:
            conf = c.get("confirm") or {}
            bypassed = (c.get("conviction") or 0) >= int(os.environ.get("CONFIRM_GATE_BYPASS_CONVICTION", "7"))
            confirmed_or_bypassed = conf.get("confirmed") or bypassed
            detail = (f"Seen {conf.get('times_seen', 0)}/{conf.get('needed', 0)} required scans — "
                      + ("confirmed, eligible for auto-alert/auto-paper-trade." if conf.get("confirmed")
                         else f"conviction {c.get('conviction')}/10 skips the confirm-scan wait, eligible for "
                              "auto-alert/auto-paper-trade." if bypassed
                         else "not yet confirmed, shown but not acted on."))
            c["lineage"].append({
                "stage": "confirmation",
                "verdict": "confirmed" if confirmed_or_bypassed else "not_yet_confirmed",
                "conviction": c.get("conviction"),
                "detail": detail,
            })

    # Quant-validated tier, added 2026-09-09 — the coverage fix for "why is
    # there barely ever more than 1 high-conviction card": the debate above
    # only ever evaluates TA_TOP_N/CONFLUENCE_POOL_N (default 3) tickers,
    # capped for real LLM cost. strategy_rank.py separately backtests every
    # strategy pooled across the WHOLE day's universe (30ish tickers, zero
    # LLM cost) and only marks a strategy "active" if it clears a real,
    # empirically-measured profit-factor bar (see strategy_rank.py's own
    # docstring for why Holly's literal "60% win rate AND 2:1 R:R" bar
    # turned out to be near-unreachable for a daily-swing system and what
    # bar is used instead). These cards are NEVER blended with the debated
    # ones above — always tagged tier="quant_validated" and clearly labeled
    # "no live AI debate on this one" in `reason`, same transparency norm as
    # below_bar/lineage elsewhere in this function. Manual trigger only (see
    # strategy_rank.py) — this reads whatever was last run today, it never
    # triggers a fresh rank itself, so a scan never silently gets slower or
    # costs more because of this tier.
    try:
        import strategy_rank
        quant_rank = strategy_rank.todays_rank()
    except Exception:
        quant_rank = None
    if quant_rank and quant_rank.get("results") and os.environ.get("QUANT_ONLY_CARDS", "0") == "1":
        import signal_confirm
        existing_tickers = {c["ticker"] for c in top}
        quant_max = int(os.environ.get("QUANT_MAX_CARDS", "5"))
        added = 0
        for r in quant_rank["results"]:
            if added >= quant_max:
                break
            tk = r.get("ticker")
            if not tk or tk in existing_tickers or not r.get("price"):
                continue
            card = _quant_card_from_rank_result(r)
            try:
                card["confirm"] = signal_confirm.check(tk, card["signal"])
            except Exception:
                card["confirm"] = {"confirmed": True, "times_seen": 1, "needed": 1}
            conf = card["confirm"]
            card["lineage"].append({
                "stage": "confirmation",
                "verdict": "confirmed" if conf.get("confirmed") else "not_yet_confirmed",
                "conviction": card["conviction"],
                "detail": f"Seen {conf.get('times_seen', 0)}/{conf.get('needed', 0)} scans.",
            })
            top.append(card)
            existing_tickers.add(tk)
            added += 1

    if is_cancelled(jid):
        scan_progress.save_tick(cards, len(universe), status="cancelled")
        return {"cards": [], "universe": len(universe), "paper_added": 0,
                "cancelled": True, "cancelled_at_stage": "after debate"}

    for i, c in enumerate(top):
        set_status(jid, f"Pulling news & Reddit for {c['ticker']}…",
                   80 + int(8 * (i + 1) / max(1, len(top))), stage=5)
        try:
            c["intel"] = get_intel(c["ticker"])
        except Exception:
            c["intel"] = None

    # Insider/options conflict check, added 2026-09-22 — same rationale as
    # the chart-vs-debate disagreement cap in merge_tradingagents(): a real
    # card showed 8/10 Long conviction while its own intel block showed
    # heavy insider selling AND heavy opposing put flow, and nothing
    # reconciled the two into the conviction number itself. Runs AFTER intel
    # is fetched (needs it) and BEFORE signals_log/sizing/auto-trade below,
    # so a genuine conflict caps conviction the same way any other
    # disagreement does, and that capped number is what actually gets
    # logged, sized, and (if still >= the auto-trade floor) traded — not a
    # cosmetic-only flag shown after the fact.
    import intel as intel_mod
    for c in top:
        if c.get("signal") not in ("LONG", "SHORT"):
            continue
        try:
            conflict = intel_mod.signal_conflict(c["signal"], c.get("intel"))
        except Exception:
            conflict = None
        if conflict:
            before = c["conviction"]
            c["conviction"] = min(c["conviction"], 5)
            c.setdefault("lineage", []).append({
                "stage": "insider_options_conflict",
                "verdict": "conflict",
                "conviction": c["conviction"],
                "detail": conflict["detail"] + (f" (was {before})" if before != c["conviction"] else ""),
            })
            c["conflict_flag"] = conflict

    # keep signals_log.md up to date, same as the CLI flow. Changed
    # 2026-09-09: this used to skip any card that wasn't yet confirmed (seen
    # on >=BUY_CONFIRM_SCANS runs) or was below the conviction bar — which
    # meant a ticker you'd actually SEEN on the dashboard (e.g. tagged "not
    # yet confirmed (1/2 runs today)") could be completely absent from
    # History, with no way to tell it had ever appeared. Now every card in
    # `top` gets logged, tagged with its real status, so History shows the
    # full, honest record of what the scan actually surfaced — a card that
    # never got acted on (not confirmed / below the bar) still shows up,
    # just clearly marked as such, instead of silently vanishing.
    # Fixed 2026-09-09: this used to wrap the WHOLE loop in one
    # try/except: pass — one bad card (e.g. a missing field on a new card
    # shape, like the quant-validated tier added the same day) silently
    # dropped LOGGING FOR EVERY CARD IN THE SCAN, with zero trace anywhere
    # of what broke or that anything broke at all. This is almost certainly
    # why signals_log.md hadn't been written to in days despite scans
    # visibly running — a real bug, not swallowed on purpose. Now: each
    # card is logged in its OWN try/except, so one bad card can't wipe out
    # the rest, and any failure prints the actual ticker + exception to the
    # server log instead of disappearing without a trace.
    # Same CONFIRM_GATE_BYPASS_CONVICTION threshold used by the actual
    # auto-paper-trade gate further below — read once here too so this
    # status text and the real trading decision can never say different
    # things about the same card again (found 2026-09-22: an MSTR card at
    # conviction 8 showed "STATUS: not yet confirmed... not acted on yet" in
    # signals_log/History, even though the auto-paper-trade step a few lines
    # down was already treating conviction>=8 as bypassing the confirm gate
    # — the status text just didn't know about that bypass).
    _status_bypass_conviction = int(os.environ.get("CONFIRM_GATE_BYPASS_CONVICTION", "7"))
    for c in top:
        try:
            conf = c.get("confirm") or {}
            bypassed = (c.get("conviction") or 0) >= _status_bypass_conviction
            if c.get("below_bar"):
                status_line = f"STATUS: below the bar — {c.get('below_bar_reason', 'did not clear this scan.')}"
            elif conf.get("confirmed", True) or bypassed:
                status_line = ("STATUS: confirmed — eligible for auto-alert / auto-paper-trade."
                                if not bypassed or conf.get("confirmed", True) else
                                f"STATUS: conviction {c.get('conviction')}/10 — skips the confirm-scan wait, "
                                "eligible for auto-alert / auto-paper-trade.")
            else:
                status_line = (f"STATUS: not yet confirmed ({conf.get('times_seen', 0)}/"
                              f"{conf.get('needed', 0)} scans) — shown, not acted on yet.")
            card_text = runner.print_signal_card(c, c.get("intel"))
            runner.log_signal(status_line + "\n" + card_text, c["ticker"])
        except Exception as e:
            print(f"[job_scan] failed to log {c.get('ticker', '?')} to signals_log.md: {e!r}")

    # Final signal audit (signal_audit.py) — re-checks every finished card
    # against hard rules and fixes it BEFORE sizing / auto-paper-trade /
    # Telegram. Blocked cards become below-bar and are never auto-traded.
    set_status(jid, "Auditing every card before anything is traded or sent…", 89, stage=6)
    _attach_chains(top)         # 2026-10-13: every feed joined into one chain + conclusion (info, never a gate)
    _apply_quality_gate(top)    # 2026-10-13: MRVL/MRNA study — trend + no-chase quality cap (shown, not blocked)
    _apply_catalyst_gate(top)   # 2026-10-05: BEFORE the audit (GXPT: bonus after audit undid its 8→7 cap)
    audit_summary = None
    try:
        import signal_audit
        audit_summary = signal_audit.audit_cards(top, source="scan")
    except Exception as e:
        print(f"[job_scan] signal audit failed (cards NOT trusted for auto-trade): {e!r}")
        for c in top:
            c["below_bar"] = True
            c["below_bar_reason"] = "Signal audit could not run — not auto-traded."
    # Lock every issued card into the tamper-proof ledger (signal_ledger.py).
    try:
        import signal_ledger
        for c in top:
            signal_ledger.record(c, source="morning_scan")
    except Exception as e:
        print(f"[job_scan] ledger record failed (non-fatal): {e!r}")
    set_status(jid, "Sizing positions off your real MooMoo buying power…", 90, stage=6)
    sizing = size_paper_positions(top)
    for c in top:
        c["sizing"] = sizing.get(c["ticker"])  # attach BEFORE card_payload trims the card

    set_status(jid, "Auto-adding tradeable signals to your paper trade ledger…", 92, stage=6)
    paper_added = []
    second_risk_flagged = []
    try:
        import paper_trades as pt
        # Explicit conviction gate, added 2026-09-10 per direct instruction:
        # 8+ = auto-bought (paper); 6-7 = shown on the dashboard but never
        # auto-added — "ball on your court", click "Paper trade this"
        # yourself if you want it; below 6 was already dropped entirely
        # before this point (the conviction_floor filter earlier in this
        # function, default MIN_SIGNAL_CONVICTION=6). This is a real gate on
        # top of confirm/sizing below, not a relabeling.
        # Lowered 8->7 on 2026-09-14, per direct instruction: waiting only
        # for 9-10 starves conviction_calibration()/exit_review.py of closed
        # trades to learn from (both need MIN_TRADES_FOR_VERDICT/
        # CALIBRATION_MIN_TRADES = 5-8+ per bucket before they'll say
        # anything at all) — a real days-9-10-never-showed-up problem, not
        # just impatience. This does NOT touch the extra bar on the highest
        # stakes trades: second_risk_review.py's HIGH_STAKES_CONVICTION stays
        # at 9, so 9-10 (or oversized) trades still pay the stricter,
        # independent check before auto-adding — only 7s now get the SAME
        # treatment 8s always had, nothing about how 9-10s are handled changed.
        # Lowered 7->6 on 2026-09-16, per direct instruction ("6-10 one all
        # must paper trade or else i dont have enough data") — every card
        # that clears the scan's conviction floor now auto-trades; there is
        # no conviction tier left that's shown-but-not-traded. The confirm
        # gate (signal_confirm.py, 2 scans/day) and second_risk_review.py's
        # extra check on 9-10/oversized trades both still apply unchanged.
        AUTO_TRADE_MIN_CONVICTION = int(os.environ.get("AUTO_TRADE_MIN_CONVICTION", "6"))
        try:
            import second_risk_review
            _open_trades_for_review = pt.list_trades()
        except Exception:
            second_risk_review = None
            _open_trades_for_review = []
        # Confirm-gate bypass for conviction 8+, added 2026-09-22 per direct
        # instruction. A conviction of 8-10 already REQUIRES trend alignment
        # across 2+ timeframes AND momentum confirmation AND the AI debate
        # agreeing with the chart (see CLAUDE.md's conviction rules +
        # merge_tradingagents()'s min(8, conviction+2) only-on-agreement
        # bump) — that's already a materially stronger bar than a single
        # noisy technical reading, which is what the 2-scan confirm gate
        # exists to filter out. So an 8-10 card skips the repeat-sighting
        # wait and can auto-paper-trade on its first appearance; 6-7
        # conviction cards (which can arise from a single clean-but-
        # unconfirmed technical read) still require BUY_CONFIRM_SCANS
        # repeat sightings, unchanged.
        CONFIRM_GATE_BYPASS_CONVICTION = int(os.environ.get("CONFIRM_GATE_BYPASS_CONVICTION", "7"))
        for c in top:
            if c.get("below_bar") or (c.get("audit") or {}).get("blocked"):
                continue  # below the bar or blocked by the signal audit — never auto-traded
            if (c.get("conviction") or 0) < AUTO_TRADE_MIN_CONVICTION:
                continue  # below the auto-trade bar — shown, left for you to decide manually
            if not setup_auto_tradeable(c):
                continue  # trend-rule card: shown, not auto-traded — only breakouts are (AUTO_TRADE_SETUPS)
            skip_confirm_gate = (c.get("conviction") or 0) >= CONFIRM_GATE_BYPASS_CONVICTION
            if not skip_confirm_gate and not c.get("confirm", {}).get("confirmed", True):
                continue  # not yet confirmed across BUY_CONFIRM_SCANS runs today — shown, not acted on
            info = sizing.get(c["ticker"])
            if not info or not info.get("qty"):
                continue
            # Second, independent risk-manager pass — added 2026-09-13,
            # additive only. Only the highest-stakes trades (conviction 9-10,
            # or an unusually large position) pay this extra check; anything
            # flagged is skipped here (still visible on the dashboard, still
            # manually "Paper trade this"-able) instead of auto-added. This
            # never loosens AUTO_TRADE_MIN_CONVICTION, the confirm gate, or
            # sizing above — it can only add friction, never remove it.
            if second_risk_review is not None and second_risk_review.is_high_stakes(c, info):
                verdict = second_risk_review.review(
                    c, info, _open_trades_for_review, sector_for=_sector_for)
                if verdict["flagged"]:
                    second_risk_flagged.append({"ticker": c["ticker"], "reasons": verdict["reasons"]})
                    continue  # held back — shown on dashboard, not auto-added; see second_risk_review_log.json
            # True scan-time price — the exact figure the entry/stop/target
            # math and the sizing math both used, so the paper fill matches
            # what the card actually showed, not a re-fetched later price.
            trade = pt.add_trade(
                c["ticker"], c["price"], info["qty"],
                name=c.get("name") or c["ticker"],
                source=f"Auto · Morning Scan {c['signal']} · conviction {c['conviction']}/10 · "
                       f"{info['qty']} shares (${info['notional']:,.0f}"
                       + (f", {info['pct_of_power']}% of buying power)" if info.get("pct_of_power") is not None
                          else ", flat $1,000 sizing — MooMoo not connected)"),
                direction="SHORT" if c.get("signal") == "SHORT" else "LONG",
                stop=c.get("stop"), target_1=c.get("target_1"), target_2=c.get("target_2"),
                strategy_id=c.get("strategy_id"),
            )
            paper_added.append(trade["id"])
            try:
                import post_mortem
                post_mortem.snapshot(trade["id"], c)   # freeze the evidence for the post-mortem
            except Exception as e:
                print(f"[job_scan] snapshot failed (non-fatal): {e!r}")
    except Exception:
        pass

    try:
        paper_added += paper_data_lane(top)
    except Exception:
        pass

    # Insider buying + Notable Voices, every scan (scan_extras.py).
    extras = {}
    try:
        import scan_extras
        extras = scan_extras.gather(universe, progress=lambda m, p: set_status(jid, m, p, stage=6))
        scan_extras.annotate(top, extras)
    except Exception as e:
        print(f"[job_scan] scan extras failed (non-fatal): {e!r}")

    scan_progress.mark_done()
    result = {"cards": [card_payload(c) for c in top], "universe": len(universe),
              "paper_added": len(paper_added), "resumed": resumed,
              "second_risk_flagged": second_risk_flagged, "forming": forming, "data_gaps": data_gaps,
              "insider_buys": extras.get("insider_buys", []), "earnings_drift": extras.get("earnings_drift", []), "congress_buys": extras.get("congress_buys", []),
              "voices": extras.get("voices")}
    try:
        # 2026-10-13 owner: the Morning Scan (auto + manual) is SWING ONLY. Long-term ideas are built only when the
        # owner clicks "Long-term · 3–6 months" (AI Berkshire, /api/scan/long-berkshire). SCAN_LONG_CARDS=1 restores.
        result["long_cards"] = _long_cards_for(result, market) if os.environ.get("SCAN_LONG_CARDS", "0") == "1" else []
    except Exception as e:
        print(f"[job_scan] long-horizon pass failed (non-fatal): {e!r}")
        result["long_cards"] = []
    try:
        import scan_dedup
        scan_dedup.save(mode, market, result)
    except Exception as e:
        print(f"[job_scan] scan_dedup.save failed (non-fatal): {e}")
    return result


def _long_cards_for(result: dict, market: str = "US", use_debate: bool = True) -> list[dict]:
    """LONG-TERM (3-6 month) ideas — separate rules from the swing cards (horizons.py)."""
    import horizons
    ex = {"insider_clusters": [], "earnings_drift": [], "voices_buys": []}
    try:
        ss = (json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "special_setups_cache.json"))).get("result") or {})
        ex["insider_clusters"] = ss.get("insider_clusters", []) or []
        ex["earnings_drift"] = ss.get("earnings_drift", []) or []
    except Exception:
        pass
    for k in ("insider_buys", "earnings_drift"):
        for r in result.get(k) or []:
            if isinstance(r, dict) and r.get("ticker"):
                ex["insider_clusters" if k == "insider_buys" else "earnings_drift"].append(r)
    try:
        v = result.get("voices") or {}
        ex["voices_buys"] = [b.get("ticker") for b in (v.get("buy_list") or v.get("buys") or []) if isinstance(b, dict) and b.get("ticker")]
    except Exception:
        pass
    cards = result.get("cards") or []
    cand = [c["ticker"] for c in cards if c.get("signal") != "SHORT"]
    for k in ("insider_clusters", "earnings_drift"):
        cand += [r["ticker"] for r in ex[k] if r.get("ticker")]
    cand += ex["voices_buys"]
    if (market or "US").upper() == "MY":
        cand = [t for t in cand if t.upper().endswith(".KL")]
    return horizons.scan(cand, ex, cards, use_debate=use_debate)


def _run_debate_bounded(card: dict, on_date: str, jid: str | None = None) -> None:
    """Runs merge_tradingagents() with a hard wall-clock cap — same TA_TIMEOUT
    used by the batch morning-scan debate (run.py's run_debates()), just
    applied to the single-ticker Research/position debate paths, which had
    NO timeout at all before this: a stalled analyst (rate-limited data
    source, slow model call) could hang the Research tab indefinitely with
    no way to bail out except manually killing the job. On timeout, attaches
    an error `ta` to the card (same shape analyze_full() itself returns on
    failure) instead of leaving `ta` unset, so the UI shows a clear
    "Debate failed: timed out" instead of silently spinning forever.

    If `jid` is given, waits in short slices and checks is_cancelled(jid)
    between them, so a Stop click on the Research tab is noticed within a
    couple seconds instead of only at the full timeout — the in-flight LLM
    call itself can't be un-sent, but this stops the UI from sitting there
    burning the whole TA_TIMEOUT window waiting on it, and stops any further
    stage (news/Reddit pull, signals_log write) from running at all."""
    import concurrent.futures as cf
    import run as runner

    timeout = int(os.environ.get("TA_TIMEOUT", "420"))
    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(runner.merge_tradingagents, card, on_date)
    try:
        if jid is None:
            fut.result(timeout=timeout)
        else:
            waited = 0.0
            slice_s = 2.0
            while True:
                try:
                    fut.result(timeout=slice_s)
                    break
                except cf.TimeoutError:
                    waited += slice_s
                    if is_cancelled(jid):
                        card["ta"] = {"ticker": card.get("ticker"),
                                      "cancelled": True,
                                      "error": "Stopped — the debate call already in flight can't "
                                               "be un-sent, but no further stage ran. Chart-based "
                                               "signal still stands."}
                        return
                    if waited >= timeout:
                        raise cf.TimeoutError()
    except cf.TimeoutError:
        card["ta"] = {"ticker": card.get("ticker"),
                       "error": f"Debate timed out after {timeout}s — a data source or model "
                                f"call stalled. Chart-based signal still stands. Raise it with "
                                f"TA_TIMEOUT=900 in .env if this keeps happening, or set HF_TOKEN "
                                f"in .env if you're seeing Hugging Face rate-limit warnings in the terminal."}
    except Exception as e:
        card["ta"] = {"ticker": card.get("ticker"), "error": str(e)}
    finally:
        # Same reasoning as run_debates(): don't block on a still-running
        # thread, just stop waiting for it — the abandoned thread finishes
        # on its own eventually (harmless, just wasted work) rather than
        # hanging this function.
        pool.shutdown(wait=False, cancel_futures=True)


def job_analyze(jid: str, ticker: str):
    """On-demand full analysis of ANY ticker — not just the morning top N."""
    import run as runner
    from atlas_bridge import get_stock_data
    from intel import get_intel

    if is_cancelled(jid):
        return {"cancelled": True}

    set_status(jid, f"Fetching chart data for {ticker}…", 15)
    chart = get_stock_data(ticker)
    if chart.get("price") is None:
        return {"error": f"No price data found for {ticker}. Check the symbol "
                         "(Bursa needs the .KL suffix, e.g. 1155.KL)."}

    card = runner.build_signal_card(ticker, chart, False)
    card["score"] = 0

    if is_cancelled(jid):
        return {"cancelled": True}

    import debate_cache
    on_date = datetime.now().strftime("%Y-%m-%d")
    cached = debate_cache.get(ticker, on_date)
    if cached:
        set_status(jid, "Already debated this ticker in today's scan — reusing it…", 35)
        card["ta"] = cached
    else:
        set_status(jid, "Running the 4-analyst bull/bear debate — a few minutes…", 35)
        _run_debate_bounded(card, on_date, jid=jid)
        if (card.get("ta") or {}).get("cancelled"):
            return {"cancelled": True}
        debate_cache.save(ticker, on_date, card.get("ta"))

    if is_cancelled(jid):
        return {"cancelled": True}

    set_status(jid, "Pulling news & Reddit…", 85)
    try:
        card["intel"] = get_intel(ticker)
    except Exception:
        card["intel"] = None

    try:
        import signal_audit
        apply_insider_event_gate([card])
        signal_audit.audit_card(card)
    except Exception as e:
        print(f"[job_analyze] audit failed: {e!r}")
    try:
        import signal_ledger
        signal_ledger.record(card, source="research")
    except Exception:
        pass
    try:   # 2026-11-10 owner: every researched ticker shows in History, labelled Research
        import engine_log
        engine_log.log(ticker, "Research", str(card.get("signal") or "NO TRADE"), card=card)
    except Exception as e:
        print(f"[job_analyze] history log failed: {e!r}")
    out = card_payload(card)
    out["audit"] = card.get("audit")
    out["position_plan"] = _held_plan(ticker, jid)
    try:
        import exports
        exports.remember_research(out)
    except Exception:
        pass
    return out


def _held_plan(ticker: str, jid: str | None = None):
    """If you already hold `ticker`: SELL OFF / TRIM / HOLD / DCA with share
    counts and new average cost (holding_engine.position_plan)."""
    try:
        import holding_engine
        p = holding_engine.held_position(ticker)
        if not p or not p.get("qty") or not p.get("cost_price"):
            return None
        if jid:
            set_status(jid, "You hold this — working out sell off vs DCA…", 92)
        return holding_engine.position_plan(ticker, p["qty"], p["cost_price"])
    except Exception as e:
        return {"error": f"position plan failed: {e!r}"}


def job_deep_dive(jid: str, ticker: str, lang: str = "en"):
    """Deep Dive equity research report — added 2026-09-16. Reuses the exact
    same chart-read + debate-cache + get_intel flow as job_analyze() above
    (so a same-day Research run on this ticker isn't re-debated a second
    time — debate_cache already prevents that double spend), then hands the
    assembled card to deep_dive.generate_report() for one synthesis LLM call
    that writes the long-form report. Real, on-demand, background job (like
    Research) since the underlying debate can take a few minutes."""
    import run as runner
    from atlas_bridge import get_stock_data
    from intel import get_intel

    if is_cancelled(jid):
        return {"cancelled": True}

    set_status(jid, f"Fetching chart data for {ticker}…", 10)
    chart = get_stock_data(ticker)
    if chart.get("price") is None:
        return {"error": f"No price data found for {ticker}. Check the symbol "
                         "(Bursa needs the .KL suffix, e.g. 1155.KL)."}

    card = runner.build_signal_card(ticker, chart, False)
    card["score"] = 0

    if is_cancelled(jid):
        return {"cancelled": True}

    import debate_cache
    on_date = datetime.now().strftime("%Y-%m-%d")
    cached = debate_cache.get(ticker, on_date)
    if cached:
        set_status(jid, "Already debated this ticker today — reusing it…", 25)
        card["ta"] = cached
    else:
        set_status(jid, "Running the 4-analyst bull/bear debate — a few minutes…", 25)
        _run_debate_bounded(card, on_date, jid=jid)
        if (card.get("ta") or {}).get("cancelled"):
            return {"cancelled": True}
        debate_cache.save(ticker, on_date, card.get("ta"))

    if is_cancelled(jid):
        return {"cancelled": True}

    set_status(jid, "Pulling insider/institutional flow, options flow, and news…", 70)
    try:
        card["intel"] = get_intel(ticker)
    except Exception:
        card["intel"] = None

    if is_cancelled(jid):
        return {"cancelled": True}

    try:
        import signal_audit
        apply_insider_event_gate([card])
        signal_audit.audit_card(card)
    except Exception as e:
        print(f"[job_deep_dive] audit failed: {e!r}")

    set_status(jid, "Writing the deep dive report…", 88)
    import deep_dive
    result = deep_dive.generate_report(card, ticker, lang=lang)

    return {"card": card_payload(card), "position_plan": _held_plan(ticker, jid),
            "report": result.get("report"), "header": result.get("header") or {},
            "provider": result.get("provider"), "error": result.get("error")}


def job_position(jid: str, ticker: str):
    """Deep dive on a position you hold: levels, news, Reddit, hold-vs-sell —
    deliberately WITHOUT the TradingAgents bull/bear debate, so every click is
    instant and free (levels are pure math, news/Reddit are unauthenticated
    public feeds with no API key or cost). Debate is a separate, on-demand
    action — see job_position_debate() — since it's the one step that spends
    real LLM tokens and shouldn't fire just from opening the page."""
    import analysis
    import moomoo_bridge
    from atlas_bridge import get_stock_data
    from intel import get_intel

    set_status(jid, "Reading your position from MooMoo…", 15)
    pos = next((p for p in (__import__("moomoo_bridge").get_positions() or [])
                if p["ticker"].upper() == ticker.upper()), None)
    if not pos:
        return {"error": f"{ticker} isn't in your MooMoo positions right now."}

    set_status(jid, f"Fetching chart data and levels for {ticker}…", 40)
    chart = get_stock_data(ticker)

    set_status(jid, "Pulling the latest news & Reddit mentions…", 75)
    try:
        intel = get_intel(ticker)
    except Exception:
        intel = None

    set_status(jid, "Weighing the hold-vs-sell case…", 95)
    review = analysis.position_review(pos, chart=chart, ta=None, intel=intel)
    review["series"] = (chart.get("series") or [])[-90:]
    review["debate_available"] = True  # UI shows a "Run Bull/Bear Debate" button
    return review


def job_position_debate(jid: str, ticker: str):
    """On-demand only: runs the TradingAgents bull/bear debate for a held
    position. Separated from job_position() above so the debate — the one
    step that actually costs LLM tokens — only runs when you explicitly press
    the button, not every time you open a position's deep-dive."""
    import run as runner
    import moomoo_bridge
    from atlas_bridge import get_stock_data

    set_status(jid, "Reading your position…", 10)
    pos = next((p for p in (__import__("moomoo_bridge").get_positions() or [])
                if p["ticker"].upper() == ticker.upper()), None)
    if not pos:
        return {"error": f"{ticker} isn't in your MooMoo positions right now."}

    set_status(jid, f"Fetching chart data for {ticker}…", 25)
    chart = get_stock_data(ticker)

    import debate_cache
    on_date = datetime.now().strftime("%Y-%m-%d")
    cached = debate_cache.get(ticker, on_date)
    if cached:
        set_status(jid, "Already debated this ticker in today's scan — reusing it…", 45)
        return {"ticker": ticker, "ta": cached}

    set_status(jid, "Running the bull/bear debate on your holding…", 45)
    card = runner.build_signal_card(ticker, chart, False)
    _run_debate_bounded(card, on_date)
    debate_cache.save(ticker, on_date, card.get("ta"))

    return {"ticker": ticker, "ta": card.get("ta")}


def paper_live_prices(tickers: list[str]) -> dict[str, float | None]:
    """Fetches just the current price for each ticker (used to mark paper
    trades to market).

    Previously this called atlas_bridge.get_stock_data() per ticker — the
    same heavyweight puller used for full signal cards, which on the OpenBB/
    yfinance fallback path pulls 365 days of daily bars + 200 days of 15m
    bars + 400 days of hourly bars just to read off a current price. Across
    a paper-trade list with 20+ open tickers, done one at a time, that's easily
    a multi-minute hang with the page just showing "fetching live prices…"
    the whole time.

    A live price is all this needs, so it now uses the same lightweight
    quote lookup (single yfinance .info-style call, OpenBB quote fallback)
    that already backs the fast ~2s MooMoo quote-tick loop — and fetches all
    tickers concurrently instead of one network round-trip at a time."""
    import openbb_bridge
    import time as _time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    out: dict[str, float | None] = {tk: None for tk in tickers}
    if not tickers:
        return out
    key = ",".join(sorted(tickers))                     # 20 s cache: dashboard polling + paper_watcher must not each hit the sources
    hit = _PAPER_PX_CACHE.get(key)
    if hit and _time.time() - hit[0] < 20:
        return dict(hit[1])
    res = _paper_live_prices_uncached(tickers, out)
    _PAPER_PX_CACHE[key] = (_time.time(), dict(res))
    return res


_PAPER_PX_CACHE: dict = {}


def _paper_live_prices_uncached(tickers: list[str], out: dict) -> dict:
    import openbb_bridge
    from concurrent.futures import ThreadPoolExecutor, as_completed
    # 2026-10-07: Yahoo was rate-limiting ("Too Many Requests") so paper trades showed no price/return. Moomoo (US LV3,
    # real-time, no rate limit) first for US tickers, then Yahoo for the rest, then the last good price we saw.
    try:
        import moomoo_data
        # US plus Bursa (.KL → MY.xxxx). Bursa only returns rows if the Moomoo account has the MY quote right;
        # without it OpenD refuses and those tickers simply fall through to Yahoo below.
        import moomoo_feed
        for grp in ([t for t in tickers if "." not in t],                 # US first
                    [t for t in tickers if t.upper().endswith(".KL")],    # Bursa in its OWN call: a MY refusal must not kill US prices
                    [t for t in tickers if t.upper().endswith(".HK")]):   # Hong Kong (account has HK LV1 quotes)
            if not grp:
                continue
            for r in moomoo_data.snapshot_many(grp):
                try:
                    mk, cd = str(r["code"]).split(".", 1)
                    tk = cd + ".KL" if mk == "MY" else (f"{int(cd):04d}.HK" if mk == "HK" and cd.isdigit() else cd)
                    px, _src = moomoo_feed.best_price(r)     # pre-market / after-hours price when outside regular hours
                    if px:
                        out[tk] = px
                except Exception:
                    continue
    except Exception:
        pass
    todo = [t for t in tickers if not out.get(t)]
    if todo:                                            # ONE batched Yahoo call for everything Moomoo couldn't price (.KL etc.)
        try:
            import yfinance as yf
            df = yf.download(todo, period="1d", interval="1m", progress=False, threads=False, auto_adjust=True, group_by="ticker")
            if df is None or df.empty:
                df = yf.download(todo, period="5d", interval="1d", progress=False, threads=False, auto_adjust=True, group_by="ticker")
            for tk in todo:
                try:
                    try:                                # yfinance returns (ticker, field) columns even for ONE ticker
                        col = df[tk]["Close"].dropna()
                    except Exception:
                        col = df["Close"].dropna()
                    if len(col):
                        out[tk] = float(col.iloc[-1])
                except Exception:
                    continue
        except Exception as e:
            print(f"[paper_live_prices] batch yahoo failed: {e!r}")
        todo = [t for t in tickers if not out.get(t)]
        if todo:                                        # 2026-10-18: thin names (1929.KL) have no 1-minute bars → daily bars
            try:
                import yfinance as yf
                df = yf.download(todo, period="5d", interval="1d", progress=False, threads=False, auto_adjust=True, group_by="ticker")
                for tk in todo:
                    try:
                        try:
                            col = df[tk]["Close"].dropna()
                        except Exception:
                            col = df["Close"].dropna()
                        if len(col):
                            out[tk] = float(col.iloc[-1])
                    except Exception:
                        continue
            except Exception:
                pass
            todo = [t for t in tickers if not out.get(t)]
    def _one(tk):
        try:
            q = openbb_bridge.get_quote(tk)
            return tk, (q.get("price") if q else None)
        except Exception:
            return tk, None
    if todo:
        ex = ThreadPoolExecutor(max_workers=min(8, len(todo)))
        futs = [ex.submit(_one, tk) for tk in todo]
        try:
            for f in as_completed(futs, timeout=30):
                try:
                    tk, price = f.result()
                    if price:
                        out[tk] = price
                except Exception:
                    pass
        except Exception:                                   # timeout: keep what we have instead of losing every price
            pass
        ex.shutdown(wait=False)
    from pathlib import Path
    cache_f = Path(__file__).parent / "paper_price_cache.json"
    try:
        last = json.loads(cache_f.read_text())
    except Exception:
        last = {}
    for tk in tickers:
        if out.get(tk):
            last[tk] = out[tk]
        elif last.get(tk):
            out[tk] = last[tk]                              # stale but better than a blank row
    try:
        cache_f.write_text(json.dumps(last))
    except Exception:
        pass
    return out


_PX_BG: dict = {"prices": {}, "ts": 0.0, "busy": False}


def _refresh_paper_prices_bg(tickers: list[str]) -> None:
    """2026-10-09: /api/paper waited for every live price (Moomoo → Yahoo batch → per-ticker), up to ~60 s with 45+
    open US trades, so the browser timed out (BrokenPipe in the log) and prices never appeared. Prices now refresh in a
    background thread; the page answers instantly with the newest prices it has."""
    import threading, time as _t
    if _PX_BG["busy"]:
        return
    _PX_BG["busy"] = True
    def _run():
        try:
            _PX_BG["prices"] = paper_live_prices(tickers)
            _PX_BG["ts"] = _t.time()
        except Exception as e:
            print(f"[paper] price refresh failed: {e!r}")
        finally:
            _PX_BG["busy"] = False
    threading.Thread(target=_run, daemon=True, name="paper-prices").start()


def paper_payload() -> dict:
    """List of paper trades marked to the newest live prices (refreshed in the background, never blocks the page)."""
    import paper_trades as pt
    import time as _t
    trades = pt.list_trades()
    tickers = sorted({t["ticker"] for t in trades if t["status"] == "open"})
    if tickers and _t.time() - _PX_BG["ts"] > 15:
        _refresh_paper_prices_bg(tickers)
    prices = dict(_PX_BG["prices"])
    if tickers and not prices:                      # very first load: show last known prices from disk right away
        try:
            from pathlib import Path
            last = json.loads((Path(__file__).parent / "paper_price_cache.json").read_text())
            prices = {k: v for k, v in last.items() if k in tickers}
        except Exception:
            prices = {}
    prices = {k: v for k, v in prices.items() if k in tickers}
    # Auto-close any trade whose live price has actually crossed the
    # analyst's own target or stop from the signal card that opened it —
    # simulated, same as XANTHUM's read-only rule everywhere else (this
    # only ever writes to paper_trades.json, never touches a real broker).
    if prices and _t.time() - _PX_BG["ts"] < 120:   # only fresh prices may trigger stops/targets
        pt.check_auto_close(prices)
        trades = pt.list_trades()  # re-read — check_auto_close may have closed some
    return pt.mark_to_market(trades, prices)


def _quant_card_from_rank_result(r: dict) -> dict:
    """Builds a quant_validated signal card from one strategy_rank.py result
    row. Factored out of job_scan so job_quant_debate (the on-demand 'run an
    AI debate on this quant card too' action) can build the exact same card
    shape without duplicating it."""
    tk = r.get("ticker")
    price = r.get("price")
    direction = 1 if r.get("signal") == "LONG" else -1
    # Starts at the 3.0/6.0 strategy_rank.py originally backtested with, but
    # auto_tune.py can widen either number for THIS strategy specifically
    # once Exit Review has enough closed trades from it to justify moving —
    # see auto_tune.py's docstring for the full self-improvement loop.
    try:
        import auto_tune
        stop_pct, target_pct = auto_tune.get_quant_levels(r.get("strategy_id"))
    except Exception:
        stop_pct, target_pct = 3.0, 6.0
    stop = round(price * (1 - stop_pct / 100) if direction == 1 else price * (1 + stop_pct / 100), 2)
    t1 = round(price * (1 + target_pct / 100) if direction == 1 else price * (1 - target_pct / 100), 2)
    try:
        import openbb_bridge
        name = openbb_bridge.company_name(tk)
    except Exception:
        name = tk
    return {
        "ticker": tk, "name": name, "signal": r.get("signal"),
        "conviction": r.get("conviction"), "price": price,
        "stop": stop, "target_1": t1, "target_2": None,
        "rr_t1": round(target_pct / stop_pct, 2),
        "reason": (f"Quant-validated, not AI-debated: the {r.get('strategy_name')} strategy cleared a real "
                  f"profit-factor bar ({r.get('profit_factor')}, pooled over {r.get('pooled_trades')} trades "
                  f"across today's whole universe, {r.get('win_rate')}% win rate) and is firing on this "
                  f"ticker right now. No live AI debate ran on this one — see Strategy Lab to check it "
                  f"yourself."),
        "chart": {}, "ta": None, "confluence": None,
        "tier": "quant_validated",
        "strategy_id": r.get("strategy_id"), "strategy_name": r.get("strategy_name"),
        "win_rate": r.get("win_rate"), "profit_factor": r.get("profit_factor"),
        "pooled_trades": r.get("pooled_trades"),
        "lineage": [{
            "stage": "quant_rank", "verdict": r.get("signal"), "conviction": r.get("conviction"),
            "detail": (f"{r.get('strategy_name')} pooled profit factor {r.get('profit_factor')} over "
                      f"{r.get('pooled_trades')} trades ({r.get('win_rate')}% win rate), live-triggering "
                      f"on {tk} now. No AI debate run on this card."),
        }],
    }


def job_quant_debate(jid: str, ticker: str, strategy_id: str):
    """On-demand second opinion for a quant-validated card: runs the same
    live TradingAgents debate the Morning Scan runs on its top 5, then merges
    it with the quant evidence already on the card into one final verdict
    (see run.py's merge_quant_with_debate for the combination rule). Costs
    one real debate — same as clicking Research on any other ticker — so
    this only ever runs when explicitly clicked, never automatically."""
    import run as runner
    import strategy_rank

    set_status(jid, f"Looking up today's quant rank for {ticker}…", 10)
    rank = strategy_rank.todays_rank()
    if not rank or not rank.get("results"):
        return {"error": "No quant rank has been run today yet — run Quant Rank in Strategy Lab first."}
    row = next((r for r in rank["results"]
                if r.get("ticker") == ticker and r.get("strategy_id") == strategy_id), None)
    if not row:
        return {"error": f"{ticker} / {strategy_id} isn't in today's quant rank results "
                          "(it may have stopped triggering since the last rank run)."}

    card = _quant_card_from_rank_result(row)
    if is_cancelled(jid):
        return {"cancelled": True}

    import debate_cache
    on_date = datetime.now().strftime("%Y-%m-%d")
    cached = debate_cache.get(ticker, on_date)
    if cached:
        set_status(jid, "Already debated this ticker in today's scan — reusing it…", 40)
        card["ta"] = cached
        ta_direction = runner.TA_RATING_DIRECTION.get(cached.get("rating"), "NEUTRAL")
        before = card["conviction"]
        agree = ta_direction == card["signal"]
        cached["agree"] = agree
        if agree:
            card["conviction"] = min(10, before + 2)
            card["tier"] = "quant_validated+debate_confirmed"
        else:
            card["conviction"] = min(before, 4)
            card["tier"] = "quant_validated+debate_conflict"
        card["lineage"].append({
            "stage": "debate_on_quant", "verdict": cached.get("rating"),
            "conviction": card["conviction"],
            "detail": f"Reused today's cached debate ({cached.get('rating')}, {ta_direction}) for this ticker.",
        })
    else:
        set_status(jid, "Running the 4-analyst bull/bear debate — a few minutes…", 40)
        runner.merge_quant_with_debate(card, on_date)
        if (card.get("ta") or {}).get("cancelled"):
            return {"cancelled": True}
        if card.get("ta") and not card["ta"].get("error"):
            debate_cache.save(ticker, on_date, card["ta"])

    set_status(jid, "Done.", 100)
    return card_payload(card)


def job_exit_review(jid: str):
    """Manual-trigger self-improvement report on stop/target timing — see
    exit_review.py's own docstring for the full reasoning. Pure arithmetic
    over closed paper trades plus real historical price bars (zero LLM
    cost), but does make one real network call per unique ticker/exit-date,
    so this is a background job with progress, not something recomputed on
    every page load."""
    import exit_review

    set_status(jid, "Reading closed paper trades…", 10)
    trades = None
    try:
        import paper_trades as pt
        trades = pt.list_trades()
    except Exception:
        pass
    set_status(jid, "Checking what happened to price after each exit — this takes a bit "
                    "(one real price fetch per trade)…", 30)
    result = exit_review.review(trades)

    # Self-improvement loop, added 2026-09-10: every run now actually feeds
    # its findings back into the engine (auto_tune.py) instead of only ever
    # producing a report someone has to act on by hand — bounded, logged,
    # per-run nudges only (see auto_tune.py's own docstring for the bounds
    # and why they're deliberately small). `changes` is always shown back
    # in the response so nothing here is silent.
    set_status(jid, "Feeding findings back into the engine…", 90)
    try:
        import auto_tune
        result["auto_tune_changes"] = auto_tune.apply_exit_review(result)
    except Exception as e:
        result["auto_tune_changes"] = []
        result["auto_tune_error"] = str(e)

    set_status(jid, "Done.", 100)
    return result


def job_quant_rank(jid: str):
    """Manual-trigger nightly quant re-rank (strategy_rank.py) — see that
    module's docstring for the full reasoning. Builds today's scan universe
    the same way the Morning Scan does (scanner.run_scan — movers/Reddit/
    news, ~30 tickers, zero LLM cost), then backtests every strategy pooled
    across it and benches anything that doesn't clear a real profit-factor
    bar. Manual only, same as the Morning Scan itself — never runs on a
    schedule, only when this job is explicitly started."""
    from scanner import run_scan
    import strategy_rank

    set_status(jid, "Building today's universe from movers, Reddit and news…", 10)
    scan = run_scan(dry_run=False)
    universe = scan["universe"]
    set_status(jid, f"Backtesting every strategy, pooled across {len(universe)} tickers "
                    "— this takes a minute…", 30)
    result = strategy_rank.rank_universe(universe)
    set_status(jid, "Done.", 100)
    return result


def job_backtest(jid: str, symbol: str, strategy: str, period: str,
                 stop_pct: float, target_pct: float, allow_short: bool):
    """Backtest one strategy, and also rank every strategy on the same bars."""
    import backtest as bt
    import strategies as st

    set_status(jid, f"Fetching {period} of history for {symbol}…", 20)
    data = ohlcv_payload(symbol, period=period)
    if data.get("error"):
        return {"error": data["error"]}
    bars = data["bars"]
    if len(bars) < 60:
        return {"error": f"Only {len(bars)} bars — need at least 60 to backtest."}

    # Ask-before-guessing, added 2026-09-08 (inspired by qanat's
    # backtest_conditions tool — github.com/fidetolabs/qanat): yfinance
    # silently returns however much history actually exists for a symbol
    # (e.g. a recent IPO requesting period="5y" just gets what's there, no
    # error, no warning). Surfacing the REAL first/last bar date the backtest
    # actually ran over — instead of only echoing back the requested period
    # string — means a user comparing two tickers' backtests can immediately
    # see if one only covers 8 months, not silently assume both cover 5
    # years just because they both asked for "5y".
    actual_start, actual_end = bars[0]["t"], bars[-1]["t"]

    set_status(jid, f"Running {strategy} over {len(bars)} bars…", 50)
    if strategy == "all":
        res = {"comparison": bt.compare_all(bars, stop_pct=stop_pct,
                                            target_pct=target_pct,
                                            allow_short=allow_short)}
    else:
        res = bt.run(strategy, bars, stop_pct=stop_pct, target_pct=target_pct,
                     allow_short=allow_short)
        if res.get("error"):
            return res
        set_status(jid, "Ranking every strategy for comparison…", 80)
        res["comparison"] = bt.compare_all(bars, stop_pct=stop_pct,
                                           target_pct=target_pct,
                                           allow_short=allow_short)

    set_status(jid, "Building the volume profile…", 92)
    res["volume_profile"] = st.volume_profile(bars)
    res["bars"] = bars[-250:]
    res["indicators"] = indicators([b["c"] for b in bars])
    res["symbol"] = symbol
    res["period"] = period
    res["bar_count"] = len(bars)
    res["requested_period"] = period
    res["actual_date_range"] = {"start": actual_start, "end": actual_end}

    # Action-delay sensitivity, added 2026-09-08 (inspired by qanat's
    # rebalance/decay sensitivity tables — github.com/fidetolabs/qanat, which
    # showed the SAME strategy swinging from +23% to -27% net just by
    # changing --rebalance/--decay). Stocks here don't have a rebalance knob,
    # but embargo_bars (task above, backtest.py) is the equivalent honesty
    # check: how much does this strategy's edge depend on acting the instant
    # a signal fires vs. a realistic delay (scan → read the card → place the
    # order)? Only run for a single named strategy — "all" comparison mode
    # already runs every strategy once, running each at 3 embargo levels too
    # would triple the compute for a table nobody asked to see that big.
    if strategy != "all" and not res.get("error"):
        set_status(jid, "Checking sensitivity to action delay…", 96)
        sensitivity = []
        for label, eb in (("Instant (0 bars)", 0), ("+1 bar delay", 1), ("+3 bar delay", 3)):
            try:
                r = bt.run(strategy, bars, stop_pct=stop_pct, target_pct=target_pct,
                          allow_short=allow_short, embargo_bars=eb)
                if r.get("error"):
                    continue
                m = r["metrics"]
                sensitivity.append({
                    "label": label, "embargo_bars": eb,
                    "trades": m.get("total_trades", 0),
                    "return_pct": m.get("return_pct"),
                    "win_rate": m.get("win_rate"),
                    "max_drawdown_pct": m.get("max_drawdown_pct"),
                    "beat_buy_hold": m.get("beat_buy_hold"),
                })
            except Exception as e:
                sensitivity.append({"label": label, "embargo_bars": eb, "error": str(e)})
        res["sensitivity"] = sensitivity

    return res


def job_nl_strategy(jid: str, symbol: str, description: str, period: str,
                    stop_pct: float, target_pct: float, allow_short: bool):
    """Natural-language strategy authoring: describe an idea in English, get
    real generated Python code and a real backtest on real bars — see
    nl_strategy.py for the sandboxing this relies on."""
    import nl_strategy

    set_status(jid, f"Fetching {period} of history for {symbol}…", 15)
    data = ohlcv_payload(symbol, period=period)
    if data.get("error"):
        return {"error": data["error"]}
    bars = data["bars"]
    if len(bars) < 60:
        return {"error": f"Only {len(bars)} bars — need at least 60 to backtest."}

    set_status(jid, "Asking the AI to write your strategy as code…", 35)
    res = nl_strategy.build_and_backtest(
        description, bars, stop_pct=stop_pct, target_pct=target_pct, allow_short=allow_short)
    if res.get("error"):
        return res

    set_status(jid, "Backtest complete — building the chart…", 85)
    res["bars"] = bars[-250:]
    res["indicators"] = indicators([b["c"] for b in bars])
    res["symbol"] = symbol
    res["period"] = period
    res["bar_count"] = len(bars)
    return res


def job_kronos(jid: str, symbol: str):
    return {"error": "Kronos was removed from XANTHUM (2026-10-05) — it showed no forecasting edge."}


def search_symbols(q: str, limit: int = 8) -> list[dict]:
    """Resolve a company NAME to tickers — 'maybank' → 1155.KL — so you don't
    have to know exchange suffixes. Uses Yahoo's public symbol-search endpoint
    (the same one that powers their site's search box)."""
    if not q or len(q) < 2:
        return []
    try:
        import json as _json
        import urllib.parse
        import urllib.request
        url = ("https://query2.finance.yahoo.com/v1/finance/search?q="
               + urllib.parse.quote(q) + f"&quotesCount={limit}&newsCount=0")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            data = _json.loads(r.read().decode())
        out = []
        for it in data.get("quotes", [])[:limit]:
            sym = it.get("symbol")
            if not sym:
                continue
            out.append({
                "symbol": sym,
                "name": it.get("longname") or it.get("shortname") or "",
                "exchange": it.get("exchDisp") or it.get("exchange") or "",
                "type": it.get("quoteType") or "",
            })
        return out
    except Exception:
        return []


def ohlcv_payload(symbol: str, period: str = "1y", interval: str = "1d") -> dict:
    """Real OHLC bars + indicators, so charts can be actual candlesticks with
    RSI / Bollinger / MACD rather than a bare line."""
    try:
        import yfinance as yf
        import symbol_aliases
        norm = symbol_aliases.normalize_symbol(symbol)  # XAUUSD -> XAUUSD=X, etc.
        df = yf.Ticker(norm).history(period=period, interval=interval)
        if df.empty:
            return {"error": f"No data for {symbol}"}
        # Thin/illiquid symbols and holiday-adjacent bars can carry NaN OHLC
        # values from yfinance. json.dumps() emits a bare NaN token for those
        # by default, which is invalid JSON and breaks JSON.parse() in the
        # browser ("Unexpected token 'N'..."). Drop any bar missing a real
        # close (unusable for the chart anyway); null out any other NaN field.
        def _n(x):
            try:
                xf = float(x)
                return None if xf != xf else xf  # xf != xf is the NaN check
            except (TypeError, ValueError):
                return None
        bars = []
        for i, r in df.iterrows():
            c = _n(r["Close"])
            if c is None:
                continue
            o, h, l = _n(r["Open"]), _n(r["High"]), _n(r["Low"])
            v = _n(r.get("Volume", 0)) or 0
            bars.append({"t": str(i)[:10],
                         "o": round(o, 2) if o is not None else round(c, 2),
                         "h": round(h, 2) if h is not None else round(c, 2),
                         "l": round(l, 2) if l is not None else round(c, 2),
                         "c": round(c, 2), "v": v})
        closes = [b["c"] for b in bars]
        return {"symbol": symbol, "bars": bars, "indicators": indicators(closes, bars)}
    except Exception as e:
        return {"error": str(e)}


def indicators(closes: list[float], bars: list[dict] | None = None) -> dict:
    """RSI(14), SMA 20/50/200, Bollinger(20,2), MACD(12,26,9), and ATR(14) —
    computed here so the chart can overlay them and the bias read can cite
    them. ATR needs full OHLC (not just closes) — used for volatility-scaled
    stops instead of a flat 3% everywhere, which was the same stop distance
    whether a symbol was calm or wild. That mismatch is a real part of why
    gold/crypto signals felt unreliable — a flat % stop is too tight in a
    volatile regime and too loose in a calm one."""
    def sma(vals, n):
        return [None] * (n - 1) + [round(sum(vals[i - n + 1:i + 1]) / n, 2)
                                   for i in range(n - 1, len(vals))] if len(vals) >= n else []

    def ema(vals, n):
        if len(vals) < n:
            return []
        k, out = 2 / (n + 1), [None] * (n - 1)
        prev = sum(vals[:n]) / n
        out.append(round(prev, 4))
        for v in vals[n:]:
            prev = v * k + prev * (1 - k)
            out.append(round(prev, 4))
        return out

    # RSI (Wilder smoothing)
    rsi: list = [None] * len(closes)
    if len(closes) > 14:
        gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
        losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
        ag, al = sum(gains[:14]) / 14, sum(losses[:14]) / 14
        for i in range(14, len(closes)):
            if i > 14:
                ag = (ag * 13 + gains[i - 1]) / 14
                al = (al * 13 + losses[i - 1]) / 14
            rs = ag / al if al else 100.0
            rsi[i] = round(100 - 100 / (1 + rs), 1)

    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)

    # Bollinger on the 20SMA
    bb_u: list = [None] * len(closes)
    bb_l: list = [None] * len(closes)
    if s20:
        for i in range(19, len(closes)):
            window = closes[i - 19:i + 1]
            m = sum(window) / 20
            sd = (sum((x - m) ** 2 for x in window) / 20) ** 0.5
            bb_u[i], bb_l[i] = round(m + 2 * sd, 2), round(m - 2 * sd, 2)

    e12, e26 = ema(closes, 12), ema(closes, 26)
    macd: list = [None] * len(closes)
    if e12 and e26:
        for i in range(len(closes)):
            if i < len(e12) and i < len(e26) and e12[i] is not None and e26[i] is not None:
                macd[i] = round(e12[i] - e26[i], 3)

    atr_series: list = [None] * len(closes)
    if bars and len(bars) == len(closes):
        try:
            import strategies as _st
            atr_series = _st.atr(bars, 14)
        except Exception:
            pass

    return {"rsi": rsi, "sma20": s20, "sma50": s50, "sma200": s200,
            "bb_upper": bb_u, "bb_lower": bb_l, "macd": macd, "atr": atr_series}


def bias_read(bars: list[dict], ind: dict, symbol: str | None = None) -> dict:
    """A transparent, rules-based LONG / SHORT / NEUTRAL read with the exact
    reasons, so the chart page answers 'where do I long or short' instead of
    just drawing lines. Every point is checkable against the chart."""
    if not bars:
        return {"bias": "NEUTRAL", "reasons": [], "score": 0}
    px = bars[-1]["c"]
    reasons, score = [], 0

    # Candlestick pattern — real named patterns (engulfing/hammer/shooting
    # star/doji), the piece that was missing for "any github candle trading"
    # requests. Informational in the reasons list; doesn't move the score on
    # its own (avoids double-counting against SMA/RSI/MACD which already
    # capture trend/momentum) but is a genuine, checkable read of the last
    # candle's shape.
    pattern = None
    try:
        import candles
        pattern = candles.detect_last(bars)
    except Exception:
        pattern = None
    if pattern:
        reasons.append(f"Candlestick: {pattern['name']} — {pattern['note']}")

    # Volatility-event flag — gold/crypto move hardest around Fed/CPI/NFP,
    # and every real gold-trading source checked flags indicator signals as
    # unreliable in that window. Doesn't suppress the signal outright (that
    # was a deliberate choice — the rules engine already has a NO TRADE path
    # for weak setups, this shouldn't silently double up), but surfaces it so
    # you know to size down / skip.
    macro_note = None
    try:
        import intel
        flag = intel.macro_risk_flag()
        if flag:
            macro_note = flag
            reasons.append(f"{flag} — indicator reliability drops around high-impact releases; "
                           "consider sizing down or waiting for the print to pass.")
    except Exception:
        pass

    def last(key):
        arr = ind.get(key) or []
        for v in reversed(arr):
            if v is not None:
                return v
        return None

    s20, s50, s200, r, mac = (last("sma20"), last("sma50"), last("sma200"),
                              last("rsi"), last("macd"))
    bbu, bbl = last("bb_upper"), last("bb_lower")

    for name, val in (("20SMA", s20), ("50SMA", s50), ("200SMA", s200)):
        if val:
            if px > val:
                score += 1
                reasons.append(f"Price {px:,.2f} is above the {name} ({val:,.2f}) — bullish.")
            else:
                score -= 1
                reasons.append(f"Price {px:,.2f} is below the {name} ({val:,.2f}) — bearish.")
    if s20 and s50:
        if s20 > s50:
            score += 1
            reasons.append("20SMA above 50SMA — short-term trend leads the medium term.")
        else:
            score -= 1
            reasons.append("20SMA below 50SMA — short-term momentum has rolled over.")
    if r is not None:
        if r >= 70:
            score -= 1
            reasons.append(f"RSI {r} is overbought — poor entry for a fresh long.")
        elif r <= 30:
            score += 1
            reasons.append(f"RSI {r} is oversold — stretched to the downside.")
        else:
            reasons.append(f"RSI {r} is neutral.")
    if mac is not None:
        if mac > 0:
            score += 1
            reasons.append(f"MACD {mac:+.3f} above zero — momentum positive.")
        else:
            score -= 1
            reasons.append(f"MACD {mac:+.3f} below zero — momentum negative.")
    if bbu and bbl:
        if px >= bbu:
            reasons.append(f"Price is riding the upper Bollinger ({bbu:,.2f}) — extended.")
        elif px <= bbl:
            reasons.append(f"Price is at the lower Bollinger ({bbl:,.2f}) — stretched.")

    bias = "LONG" if score >= 2 else "SHORT" if score <= -2 else "NEUTRAL"

    import analysis
    closes = [b["c"] for b in bars]
    lv = analysis.support_resistance(closes, px)
    sup = lv["support"][0]["price"] if lv["support"] else None
    res = lv["resistance"][0]["price"] if lv["resistance"] else None

    # ATR-based stop cap, replacing the old flat 3%. A fixed % stop is the
    # same distance whether the symbol is calm or wild — gold/crypto swing
    # between volatility regimes constantly, so a flat cap was either too
    # tight (stopped out on normal noise) or too loose (bad R:R) depending on
    # the day. 2x ATR(14) is a standard volatility-scaled stop distance.
    atr_val = last("atr")
    atr_mult = float(os.environ.get("ATR_STOP_MULT", "2.0"))
    if atr_val:
        cap_dn, cap_up = round(px - atr_mult * atr_val, 2), round(px + atr_mult * atr_val, 2)
    else:
        cap_dn, cap_up = round(px * 0.97, 2), round(px * 1.03, 2)  # fallback if ATR unavailable

    if bias == "LONG":
        # Whichever is tighter — structure or the ATR-scaled cap — same
        # "don't let a far-off support level wreck the R:R" logic as before,
        # just with a volatility-aware cap instead of a flat one.
        stop = max(sup, cap_dn) if sup else cap_dn
        entry, target = px, res or round(px * 1.05, 2)
    elif bias == "SHORT":
        stop = min(res, cap_up) if res else cap_up
        entry, target = px, sup or round(px * 0.95, 2)
    else:
        entry = stop = target = None

    rr = None
    if entry and stop and target and abs(entry - stop) > 0:
        rr = round(abs(target - entry) / abs(entry - stop), 2)

    # Project rule (CLAUDE.md): don't issue a directional call below 1.5 R:R.
    # A skipped trade is a valid signal — better than a bad one.
    if rr is not None and rr < 1.5 and bias in ("LONG", "SHORT"):
        reasons.append(f"Setup rejected: R:R of {rr} is below the 1.5 minimum — "
                       "the nearest target isn't far enough past the stop to justify the risk.")
        bias, entry, stop, target = "NEUTRAL", None, None, None

    # Multiple take-profits: TP1/TP2/TP3 as 1R / (structural target) / 2x that
    # distance, expressed as multiples of the stop distance (risk) off entry.
    # TP1 = quick partial (1R), TP2 = the structural target itself, TP3 =
    # a stretch target at 2x TP2's distance. Skipped entirely if no trade.
    targets = []
    why = {}
    if entry and stop and target:
        risk = abs(entry - stop)
        direction = 1 if bias == "LONG" else -1
        tp1 = round(entry + direction * risk, 2)          # 1R — quick partial
        tp2 = round(target, 2)                              # structural level
        tp3 = round(entry + direction * abs(target - entry) * 2, 2)  # stretch
        targets = [tp1, tp2, tp3]
        why = {
            "entry": f"Current price ({entry:,.2f}) — the {bias.lower()} bias is live right now, "
                     f"so entry is where price already is.",
            "stop": f"{stop:,.2f} — placed just past the nearest {'support' if bias=='LONG' else 'resistance'} "
                    f"level (or {atr_mult}x ATR, whichever is tighter — volatility-scaled, not a flat %). "
                    f"If price trades through this, the structure that justified the trade is broken.",
            "tp1": f"{tp1:,.2f} — 1R (equal to your risk distance). A common spot to take a partial "
                   f"and move the stop to breakeven.",
            "tp2": f"{tp2:,.2f} — the nearest structural {'resistance' if bias=='LONG' else 'support'} "
                   f"level from price history; the original target.",
            "tp3": f"{tp3:,.2f} — a stretch target (2x the distance to TP2) for any portion left running "
                   f"if the move keeps trending.",
        }

    return {"bias": bias, "score": score, "reasons": reasons, "levels": lv,
            "entry": entry, "stop": stop, "target": target, "targets": targets,
            "why": why, "rr": rr,
            "rsi": r, "macd": mac, "sma20": s20, "sma50": s50, "sma200": s200,
            "bb_upper": bbu, "bb_lower": bbl, "atr": atr_val, "atr_mult": atr_mult,
            "pattern": pattern, "macro_note": macro_note}


def job_chat(jid: str, message: str, history: list[dict]):
    """Routes a chat message to a real dashboard action, or to a grounded
    Ask-XANTHUM answer over the user's own data (paper trades, positions,
    conviction history, live ticker snapshots), then — for actions — asks
    the same LLM to summarize the real result in plain language. Runs on
    whatever LLM_PROVIDER is configured (Alibaba/Qwen by default, matching
    the main scan), no separate Gemini key needed anymore."""
    import chat_bot

    if not chat_bot.chatbot_available():
        return {"reply": chat_bot.NO_KEY_MESSAGE, "action": "none"}

    set_status(jid, "Reading your message…", 15)
    try:
        routed = chat_bot.route(message, history)
    except Exception as e:
        return {"reply": f"Couldn't reach the chat model: {e}", "action": "none"}

    action, args, say = routed["action"], routed.get("args", {}), routed.get("say", "")

    if action == "none":
        return {"reply": say or "Not sure how to help with that.", "action": "none"}

    set_status(jid, say or f"Running {action}…", 30)
    try:
        if action == "scan":
            result = job_scan(jid)
        elif action == "analyze":
            tk = str(args.get("ticker", "")).upper().strip()
            if not tk:
                return {"reply": "Which ticker did you mean?", "action": "none"}
            result = job_analyze(jid, tk)
        elif action == "position":
            tk = str(args.get("ticker", "")).upper().strip()
            if not tk:
                return {"reply": "Which of your positions did you mean?", "action": "none"}
            result = job_position(jid, tk)
        elif action == "backtest":
            import backtest as bt
            sym = str(args.get("symbol", "GC=F"))
            strat = str(args.get("strategy", "trend_pullback"))
            period = str(args.get("period", "5y"))
            data = ohlcv_payload(sym, period=period)
            if data.get("error"):
                return {"reply": f"Couldn't get data for {sym}: {data['error']}", "action": "none"}
            result = (bt.run(strat, data["bars"], stop_pct=3, target_pct=6)
                     if strat != "all" else
                     {"comparison": bt.compare_all(data["bars"], stop_pct=3, target_pct=6)})
        elif action == "kronos":
            result = job_kronos(jid, str(args.get("symbol", "GC=F")))
        elif action == "portfolio":
            result = portfolio_payload()
        elif action == "earnings_summary":
            tk = str(args.get("ticker", "")).upper().strip()
            if not tk:
                return {"reply": "Which ticker's earnings did you mean?", "action": "none"}
            import earnings_summary
            result = earnings_summary.summarize(tk)
            if result.get("summary"):
                # This module already produces the exact reply text — no need
                # for a second LLM pass to re-summarize a summary.
                return {"reply": result["summary"], "action": action, "data": result}
            return {"reply": result.get("error") or f"No earnings data found for {tk}.",
                    "action": action, "data": result}
        elif action == "past_scan":
            import scan_history
            phrase = str(args.get("date_phrase", "")).strip()
            date_str = scan_history.resolve_date_phrase(phrase) if phrase else None
            if not date_str:
                return {"reply": "Which day did you mean? Try something like \"yesterday\", "
                                  "\"last Monday\", or a date like 2026-09-15.", "action": "none"}
            entries = scan_history.get_day(date_str)
            if not entries:
                return {"reply": f"No scan is logged for {date_str} — either the scan didn't run "
                                  f"that day, or it's outside what's kept in signals_log.md.",
                        "action": action, "data": {"date": date_str}}
            entries.sort(key=lambda e: e["conviction"], reverse=True)
            lines = [f"Scan from {date_str} — {len(entries)} ticker(s) looked at:"]
            for e in entries:
                status = "confirmed" if e["confirmed"] else (e.get("status") or "unconfirmed")
                lines.append(f"  {e['ticker']} ({e.get('name') or e['ticker']}) — {e['signal']}, "
                             f"conviction {e['conviction']}/10, {status}")
            # Full card text for the top 3 by conviction, so a follow-up like
            # "what was the reasoning on the top one" doesn't need a second round trip.
            lines.append("\nFull detail on the top 3:")
            for e in entries[:3]:
                lines.append(f"\n--- {e['ticker']} ---\n{e['text'][:1200]}")
            return {"reply": "\n".join(lines), "action": action, "data": {"date": date_str, "entries": entries}}
        elif action == "todays_debate":
            import scan_dedup
            cached = scan_dedup.get_cached("both", "US") or scan_dedup.get_cached("buy", "US") \
                or scan_dedup.get_cached("short", "US")
            if not cached or not cached.get("cards"):
                return {"reply": "No scan has run yet today — run the morning scan first "
                                  "(reply \"scan\" or wait for the auto scan) and I'll have "
                                  "a debate to show you.", "action": action}
            lines = ["Today's debate on the top picks:"]
            for c in cached["cards"][:3]:
                ta = c.get("ta") or {}
                lines.append(f"\n{c.get('signal')} {c.get('ticker')} — conviction {c.get('conviction')}/10")
                if ta.get("error") or not ta:
                    lines.append("  No AI debate ran on this ticker today — outside today's debate "
                                  "pool, or it timed out.")
                    continue
                rating = ta.get("rating")
                agree = ta.get("agree")
                agree_txt = ("agrees with" if agree is True else "disagrees with" if agree is False
                             else "has no chart direction to compare against")
                lines.append(f"  TradingAgents rated this {rating} — {agree_txt} the chart read.")
                counter = (ta.get("bear_case") if c.get("signal") == "LONG"
                           else ta.get("bull_case") if c.get("signal") == "SHORT"
                           else ta.get("judge_decision")) or "No debate text captured."
                label = ("bear case" if c.get("signal") == "LONG"
                         else "bull case" if c.get("signal") == "SHORT" else "debate summary")
                lines.append(f"  What the {label} says: {counter[:400]}")
            return {"reply": "\n".join(lines), "action": action, "data": cached}
        elif action == "todays_news":
            import market_pulse
            held = []
            try:
                import moomoo_bridge
                if moomoo_bridge.moomoo_available():
                    held = [p.get("ticker") for p in (moomoo_bridge.get_positions() or [])
                            if p.get("ticker")]
            except Exception:
                held = []
            pulse = market_pulse.build(held)
            lines = ["Worth reading today:"]
            macro_items = [it for it in (pulse.get("market_news") or []) if it.get("macro")][:3]
            other_items = [it for it in (pulse.get("market_news") or []) if not it.get("macro")][:3]
            if macro_items:
                lines.append("\nMacro / market-moving:")
                for it in macro_items:
                    lines.append(f"  • {it.get('title')}\n    {it.get('url')}")
            if other_items:
                lines.append("\nGeneral market:")
                for it in other_items:
                    lines.append(f"  • {it.get('title')}\n    {it.get('url')}")
            for h in (pulse.get("holdings") or [])[:5]:
                if not h.get("news"):
                    continue
                lines.append(f"\n{h['ticker']} (you hold this):")
                for it in h["news"][:2]:
                    lines.append(f"  • {it.get('title')}\n    {it.get('url')}")
            if len(lines) == 1:
                lines.append("Nothing notable found right now.")
            return {"reply": "\n".join(lines), "action": action, "data": pulse}
        elif action == "screen_market":
            query = str(args.get("query", "")).strip()
            if not query:
                return {"reply": "What should I screen for? e.g. \"oversold semiconductors\" "
                                  "or \"large caps below their 50-day average\".", "action": "none"}
            import screener
            set_status(jid, f"Screening the market for: {query}…", 40)
            result = screener.run_screen(query)
            if result.get("error"):
                return {"reply": result["error"], "action": action, "data": result}
            matches = result.get("matches") or []
            if not matches:
                return {"reply": f"Screened {result.get('scanned', 0)} tickers against "
                                  f"\"{query}\" and none matched right now. Try loosening the "
                                  f"condition (e.g. a wider RSI band or a different sector).",
                        "action": action, "data": result}
            lines = [f"Screened {result.get('scanned', 0)} tickers for \"{query}\" — "
                     f"{len(matches)} match(es) right now:"]
            for m in matches:
                bits = [f"${m['price']}"]
                if m.get("rsi_daily") is not None:
                    bits.append(f"RSI {m['rsi_daily']}")
                if m.get("sector"):
                    bits.append(m["sector"])
                lines.append(f"  {m['ticker']} — " + ", ".join(bits))
            return {"reply": "\n".join(lines), "action": action, "data": result}
        else:
            result = {"note": "Unknown action"}
    except Exception as e:
        return {"reply": f"That action hit an error: {e}", "action": action}

    set_status(jid, "Summarizing…", 90)
    reply = chat_bot.summarize(message, action, result)
    return {"reply": reply, "action": action, "data": result}


_SIMPLE_LAST: dict = {}


def simple_payload() -> dict:
    """Simple mode data: mood, my stocks (action + price step), today's picks, urgent alerts.
    2026-10-27b: every block runs in its own thread with a hard deadline (SIMPLE_BLOCK_SEC, default 6) so one slow source
    (OpenD, Yahoo, market_brain) can never keep the page on 'Loading'; a block that misses the deadline serves its last good value."""
    import concurrent.futures as _cf
    import time

    def mood():
        import market_brain
        c = market_brain._j(market_brain.CACHE, {}) if hasattr(market_brain, "_j") else {}
        if not c.get("stance"):
            c = market_brain.build(max_age_min=720, ai=False) or {}
        st = c.get("stance") or {}
        return {"label": st.get("label"), "plan": st.get("plan"), "size": st.get("sizing")}

    def stocks():
        pf = portfolio_payload()
        import holdings_review
        hr = holdings_review.get() or {}
        res = []
        for p in (pf.get("positions") or []):
            r = hr.get(p.get("ticker")) or {}
            act = r.get("action") or r.get("verdict") or "HOLD"
            step = (r.get("steps") or [""])[0]
            res.append({"ticker": p.get("ticker"), "action": act, "price": p.get("current_price"),
                        "pnl": p.get("pnl_dollar"), "pnl_pct": p.get("pnl_pct"), "step": step,
                        "why": r.get("why"), "warn": (r.get("risk") or [""])[0]})
        order = {"SELL OFF": 0, "SELL": 0, "TRIM": 1, "TAKE SOME PROFIT": 1, "DCA": 2, "ADD": 2}
        res.sort(key=lambda x: order.get(x["action"], 3))
        return res

    def picks():
        import market_cfg
        import scan_dedup
        res = scan_dedup.get_cached("both", market_cfg.MARKET or "US") or {}
        out = []
        for c in (res.get("cards") or []):
            try:
                conv = int(float(c.get("conviction") or 0))
            except Exception:
                conv = 0
            if conv >= 5 and c.get("signal") in ("LONG", "SHORT"):
                out.append({"ticker": c.get("ticker"), "name": c.get("name"), "side": c.get("signal"), "conviction": conv,
                            "entry": c.get("price"), "stop": c.get("stop"), "t1": c.get("target_1"), "t2": c.get("target_2")})
        out.sort(key=lambda x: -x["conviction"])
        return out

    def urgent():
        import notify_hub
        d = notify_hub.items(limit=80)
        return {"unread": d.get("unread", 0),
                "urgent": [{"id": x["id"], "at": x["at"], "title": x["title"], "tickers": x.get("tickers", [])[:3]}
                           for x in d["items"] if x.get("kind") == "urgent"][:3]}

    def cockpit():
        # 2026-10-28 Investor Cockpit (cockpit.py): account, ranked to-do with Moomoo how-to, x-ray, week, changes, record
        import cockpit as ck
        import holdings_review
        pf = portfolio_payload()
        hr = holdings_review.get() or {}
        acct = ck.account(pf)
        td, fine = ck.todo(pf, hr)
        held = {str(p.get("ticker") or "").upper() for p in (pf.get("positions") or [])}
        import market_cfg
        import scan_dedup
        cards = (scan_dedup.get_cached("both", market_cfg.MARKET or "US") or {}).get("cards") or []
        res = {"account": acct, "todo": td, "fine": fine, "ideas": ck.ideas(cards, acct, held)}
        for k, f in (("week", lambda: ck.week(pf)), ("changes", lambda: ck.changes(held)),
                     ("xray", ck.xray), ("record", ck.record)):
            try:
                res[k] = f()
            except Exception as e:
                res[k + "_error"] = repr(e)[:80]
        res["hr_at"] = hr.get("_at")
        return res

    out: dict = {"mood": None, "stocks": [], "picks": [], "urgent": [], "unread": 0, "slow": []}
    jobs = {"mood": mood, "stocks": stocks, "picks": picks, "urgent": urgent, "cockpit": cockpit}
    ex = _cf.ThreadPoolExecutor(max_workers=5)
    futs = {k: ex.submit(f) for k, f in jobs.items()}
    dl = float(os.environ.get("SIMPLE_BLOCK_SEC", "8"))
    t0 = time.time()
    for k, f in futs.items():
        try:
            v = f.result(timeout=max(0.2, dl - (time.time() - t0)))
            _SIMPLE_LAST[k] = v
        except Exception as e:
            v = _SIMPLE_LAST.get(k)
            out["slow"].append(k)
            out[k + "_error"] = (type(e).__name__ + " " + str(e))[:80]
        if k == "urgent":
            if v:
                out["urgent"], out["unread"] = v["urgent"], v["unread"]
        elif v is not None:
            out[k] = v
    ex.shutdown(wait=False)
    return out


def events_payload() -> dict:
    """Pro mode calendar: macro releases / Fed / auctions + earnings (Moomoo calendar) with 'held' flags."""
    ev: list = []
    held: set = set()
    try:
        pf = portfolio_payload()
        held = {p.get("ticker") for p in (pf.get("positions") or [])}
    except Exception:
        pass
    try:
        import macro_calendar
        _bigre = __import__("re").compile(r"CPI|consumer price|payroll|NFP|employment situation|PCE|FOMC|rate decision|GDP|minutes", __import__("re").I)
        for e in macro_calendar.upcoming(14):
            if not _bigre.search(str(e.get("name", "")) + " " + str(e.get("what", ""))):
                continue   # 2026-11-03: JOLTS-type "minor event, no action" rows removed (owner: calendar is spam)
            ev.append({**{k: e.get(k) for k in ("term", "rid", "et", "local") if e.get(k) is not None},
                       "date": e["date"], "time": (e.get("local") or "")[11:16], "kind": e.get("kind", "macro"),
                       "name": e["name"], "what": e.get("what", ""), "held": False})
    except Exception as e:
        ev.append({"date": "", "time": "", "kind": "error", "name": f"macro calendar unavailable: {str(e)[:60]}", "what": "", "held": False})
    try:
        # 2026-10-31: full Moomoo calendar — every holding that reports + the 40 biggest-swing names (was top 25 only)
        rows = []
        try:
            cal = json.loads((_Path(os.getcwd()) / "earnings_calendar.json").read_text()).get("rows") or {}
            rows = list(cal.values()) if isinstance(cal, dict) else list(cal)
        except Exception:
            pass
        if not rows:
            rows = json.loads((_Path(os.getcwd()) / "earnings_watch.json").read_text()).get("top") or []
        today_s = datetime.now().strftime("%Y-%m-%d")
        rows = [r for r in rows if (r.get("date") or "") >= today_s]
        mine = [r for r in rows if r.get("ticker") in held]
        rest = sorted([r for r in rows if r.get("ticker") not in held], key=lambda r: -(r.get("score") or 0))[:int(os.environ.get("CAL_EARN_OTHERS","10"))]
        for r in mine + rest:
            pr = r.get("profile") or {}
            ev.append({"date": r.get("date", ""), "time": r.get("when", ""), "kind": "earnings", "ticker": r.get("ticker"),
                       "name": f"{r.get('ticker')} earnings — " + ({"BEFORE": "before the US open", "AFTER": "after the US close"}.get(str(r.get('when','')).upper(), "time TBA")),
                       "what": (f"usually moves ±{pr.get('avg_abs')}% · up after {pr.get('up_pct')}% of reports" if pr.get("avg_abs") else ""),
                       "held": r.get("ticker") in held})
    except Exception:
        pass
    # 2026-10-27b: insider filings / activist stakes / footprints (last 10 days) join the calendar as "filed" rows
    try:
        cp = json.loads((_Path(os.getcwd()) / "catalyst_plays.json").read_text())
        cut = (datetime.now() - __import__("datetime").timedelta(days=10)).strftime("%Y-%m-%d")
        seen = set()
        for r in reversed(cp if isinstance(cp, list) else []):
            k = r.get("kind")
            d = (r.get("at") or "")[:10]
            if k not in ("insider", "activist", "footprint") or d < cut or not r.get("ticker"):
                continue
            key = (r["ticker"], k, d)
            if key in seen:
                continue
            seen.add(key)
            ev.append({"date": d, "time": (r.get("at") or "")[11:16], "kind": k, "ticker": r["ticker"], "past": True,
                       "name": f"{r['ticker']} — " + {"insider": "insider buying", "activist": "activist stake (13D)", "footprint": "unusual activity before news"}[k],
                       "what": (r.get("headline") or "")[:160], "link": r.get("link"), "held": r["ticker"] in held,
                       **{k2: r.get(k2) for k2 in ("price", "stop", "t1", "t2", "notes") if r.get(k2) is not None}})
    except Exception:
        pass
    # 2026-10-27d: Voices / Predictions / Scenarios / Government join the calendar (filter chips in the UI)
    try:
        _td = __import__("datetime").timedelta
        def _jl(name):
            try:
                return json.loads((_Path(os.getcwd()) / name).read_text())
            except Exception:
                return None
        cut10 = (datetime.now() - _td(days=10)).strftime("%Y-%m-%d")
        cut5 = (datetime.now() - _td(days=5)).strftime("%Y-%m-%d")
        vw = _jl("voices_watch_state.json") or {}
        for r in (vw.get("log") or []):
            d = (r.get("at") or "")[:10]
            if d >= cut10 and r.get("ticker"):
                ev.append({"date": d, "time": (r.get("at") or "")[11:16], "kind": "voice", "ticker": r["ticker"], "past": True,
                           "name": f"{r['ticker']} — {r.get('person','a Voice')} says they bought",
                           "what": ("price then $" + str(r.get("price"))) if r.get("price") else "", "link": r.get("url"),
                           "held": r["ticker"] in held})
        mp = _jl("macro_predictions.json")
        for r in (mp if isinstance(mp, list) else []):
            if r.get("void"):
                continue
            d = (r.get("at") or "")[:10]
            if d >= cut10:
                calls = "; ".join(f"{c.get('name') or c.get('ticker')}: {c.get('call')}" for c in (r.get("calls") or [])[:4])
                ev.append({"date": d, "time": (r.get("at") or "")[11:16], "kind": "prediction", "past": True,
                           "name": "Prediction — " + (r.get("label") or r.get("event") or "market event"), "what": calls, "held": False})
        seenp = set()
        pl = _jl("policy_radar_log.json")
        for r in reversed(pl if isinstance(pl, list) else []):
            d = (r.get("at") or "")[:10]
            if d < cut5 or r.get("dir") != "UP":
                continue
            k = (r.get("event") or "")[:60]
            if k in seenp:
                continue
            seenp.add(k)
            ev.append({"date": d, "time": (r.get("at") or "")[11:16], "kind": "policy", "ticker": r.get("ticker"), "past": True,
                       "name": (r.get("event") or r.get("headline") or "Policy event")[:110],
                       "what": f"{r.get('ticker','')} named as a likely beneficiary" + (" (already moved)" if r.get("late") else " (not moved yet)"),
                       "held": r.get("ticker") in held})
            if len(seenp) >= 25:
                break
        ad = _jl("alt_data_log.json")
        for r in reversed(ad if isinstance(ad, list) else []):
            if not str(r.get("source", "")).startswith("gov_") or (r.get("date") or "") < cut10 or (r.get("amount") or 0) < 50e6:
                continue
            ev.append({"date": r["date"], "time": "", "kind": "gov", "ticker": r.get("ticker"), "past": True,
                       "name": f"{r.get('ticker')} — government contract ${r['amount']/1e6:,.0f}M ({r.get('agency','')})"[:120],
                       "what": (r.get("detail") or "")[:160], "held": r.get("ticker") in held})
        for r in (_jl("catalyst_plays.json") or []):
            if r.get("kind") in ("gov", "contract") and (r.get("at") or "")[:10] >= cut10 and r.get("ticker"):
                ev.append({"date": r["at"][:10], "time": r["at"][11:16], "kind": "gov", "ticker": r["ticker"], "past": True,
                           "name": f"{r['ticker']} — " + (r.get("headline") or "government deal")[:100], "what": "", "link": r.get("link"),
                           "held": r["ticker"] in held})
        # scenarios that are live right now (cached 1h so the calendar stays fast)
        global _SCN_CACHE
        try:
            _SCN_CACHE
        except NameError:
            _SCN_CACHE = {"at": 0, "rows": []}
        import time as _t
        if _t.time() - _SCN_CACHE["at"] > 3600:
            rows = []
            try:
                import scenario_engine
                cx = scenario_engine.current_context()
                for r in cx.get("recent") or []:
                    rows.append({"date": r.get("date") or datetime.now().strftime("%Y-%m-%d"), "time": "", "kind": "scenario", "past": True,
                                 "name": "Scenario live — " + (r.get("detail") or r.get("event") or "")[:100],
                                 "what": f"{r.get('days_ago','?')} days ago · open Voices/Prediction/Scenarios to see what usually follows", "held": False})
            except Exception:
                pass
            _SCN_CACHE = {"at": _t.time(), "rows": rows}
        ev.extend(dict(x) for x in _SCN_CACHE["rows"])
    except Exception:
        pass
    import hashlib as _h
    for x in ev:
        x["id"] = _h.md5(f"{x.get('date')}|{x.get('kind')}|{x.get('name')}".encode()).hexdigest()[:10]
    ev.sort(key=lambda x: (x.get("date") or "9999", x.get("time") or ""))
    return {"events": ev, "held": sorted(held)}


def portfolio_payload() -> dict:
    """2026-10-13: works WITHOUT Moomoo too — manual holdings (manual_holdings.py) are merged into get_positions(),
    and their market value is added to the account totals."""
    try:
        import moomoo_bridge
        import manual_holdings
        mk = os.environ.get("XANTHUM_MARKET", "US")
        man = manual_holdings.load()
        man_n = sum(1 for r in man if manual_holdings.market_of(r["ticker"]) == mk)
        live = moomoo_bridge.moomoo_available()
        if not live and not man_n:
            return {"connected": False}
        positions = moomoo_bridge.get_positions()
        summary = (moomoo_bridge.get_account_summary() if live else None)
        man_val = sum(p.get("market_val") or 0 for p in positions if p.get("source") == "manual")
        if summary:
            summary = {**summary, "total_assets": (summary.get("total_assets") or 0) + man_val,
                       "market_val": (summary.get("market_val") or 0) + man_val, "manual_value": round(man_val, 2)}
        else:
            summary = {**manual_holdings.summary(mk), "trd_env": "manual"}
        return {"connected": True, "moomoo": bool(live), "manual_only": not live, "manual_count": man_n,
                "summary": summary, "positions": positions}
    except Exception as e:
        return {"connected": False, "error": str(e)}


# Sector lookups are the slow part of this (one fundamentals fetch per
# distinct ticker) — cached for a day since a company's GICS sector doesn't
# change intraday, so a repeat dashboard load doesn't re-fetch anything.
_SECTOR_CACHE: dict[str, str] = {}
_SECTOR_CACHE_AT: dict[str, float] = {}
_SECTOR_CACHE_TTL_S = 24 * 3600


def _sector_for(ticker: str) -> str:
    import time as _time
    now = _time.time()
    cached_at = _SECTOR_CACHE_AT.get(ticker)
    if cached_at is not None and (now - cached_at) < _SECTOR_CACHE_TTL_S:
        return _SECTOR_CACHE[ticker]
    sector = "Unknown"
    try:
        import openbb_bridge
        fund = openbb_bridge.get_fundamentals(ticker)
        if fund and fund.get("sector"):
            sector = fund["sector"]
    except Exception:
        pass
    _SECTOR_CACHE[ticker] = sector
    _SECTOR_CACHE_AT[ticker] = now
    return sector


def macro_tracker_payload() -> dict:
    """Gathers tickers from both real MooMoo positions and open paper
    trades (your paper ledger is the more complete picture right now given
    how new the real-money side often is) and hands them to
    macro_tracker.build() along with _sector_for as the injected lookup."""
    tickers: list[str] = []
    try:   # 2026-10-19 owner: only what you really hold (MooMoo + manual) — never paper trades (RVTY/CCXI showed as "your positions")
        import moomoo_bridge
        tickers.extend(p.get("ticker") for p in (moomoo_bridge.get_positions() or []) if p.get("ticker"))
    except Exception:
        pass
    try:
        import macro_tracker
        return macro_tracker.build(tickers, sector_for=_sector_for)
    except Exception as e:
        return {"error": str(e)}


def portfolio_allocation_payload() -> dict:
    """Asset allocation + sector breakdown + basic concentration risk read
    on your real MooMoo positions. Read-only, same as the rest of the
    portfolio view — this only summarizes what's already there, it never
    suggests or places a trade.

    'Risk' here means concentration risk (how much of the book rides on
    one name or one sector), not a volatility/VaR model — that's an honest
    scope for what real position data + a sector lookup can actually
    support, not a claim of a full risk engine."""
    try:
        import moomoo_bridge
        if not moomoo_bridge.moomoo_available():
            return {"connected": False}
        positions = moomoo_bridge.get_positions() or []
    except Exception as e:
        return {"connected": False, "error": str(e)}

    if not positions:
        return {"connected": True, "positions": 0, "by_ticker": [], "by_sector": [],
                "total_value": 0, "concentration_flags": []}

    total_value = sum(abs(p.get("market_val") or 0) for p in positions) or 1.0

    by_ticker = sorted(
        [{"ticker": p["ticker"], "name": p.get("name") or p["ticker"],
          "value": round(p.get("market_val") or 0, 2),
          "pct": round(abs(p.get("market_val") or 0) / total_value * 100, 2),
          "direction": p.get("direction", "LONG")}
         for p in positions],
        key=lambda r: -abs(r["value"]),
    )

    sector_totals: dict[str, float] = {}
    for p in positions:
        sec = _sector_for(p["ticker"])
        sector_totals[sec] = sector_totals.get(sec, 0) + abs(p.get("market_val") or 0)
    by_sector = sorted(
        [{"sector": sec, "value": round(val, 2), "pct": round(val / total_value * 100, 2)}
         for sec, val in sector_totals.items()],
        key=lambda r: -r["value"],
    )

    # Concentration flags — plain, honest thresholds: any single position
    # over 25% of the book, or any single sector over 40%, gets flagged.
    # These aren't a formal risk model, just the same kind of "you're
    # putting a lot of eggs in one basket" read a sensible person would
    # give you looking at the same pie chart.
    concentration_flags = []
    for row in by_ticker:
        if row["pct"] >= 25:
            concentration_flags.append(
                f"{row['ticker']} is {row['pct']}% of your book — a single-name concentration risk."
            )
    for row in by_sector:
        if row["pct"] >= 40 and row["sector"] != "Unknown":
            concentration_flags.append(
                f"{row['sector']} sector is {row['pct']}% of your book — a sector concentration risk."
            )

    return {
        "connected": True,
        "positions": len(positions),
        "total_value": round(total_value, 2),
        "by_ticker": by_ticker,
        "by_sector": by_sector,
        "concentration_flags": concentration_flags,
    }


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "XANTHUM"

    def log_message(self, fmt, *args):
        pass  # keep the console clean

    _GZ_LAST: dict = {}
    _MB_CACHE: dict = {}

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        # 2026-10-31 UX/perf: gzip text responses. The page is ~540 KB and /api/paper ~400 KB uncompressed — on the
        # phone (Tailscale / mobile data) that was the slowest part of every open. gzip cuts them ~75–85%.
        gz = False
        try:
            if (len(body) > 1400 and "gzip" in (self.headers.get("Accept-Encoding") or "")
                    and any(k in ctype for k in ("json", "text/", "javascript", "xml", "svg"))):
                import gzip as _gz
                import hashlib as _hl
                key = _hl.md5(body).hexdigest()
                hit = self._GZ_LAST.get(key)
                if hit is None:
                    hit = _gz.compress(body, compresslevel=5)
                    if len(body) > 200_000:          # remember the big static ones (the page itself)
                        Handler._GZ_LAST.clear()
                        Handler._GZ_LAST[key] = hit
                body, gz = hit, True
        except Exception:
            gz = False
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        try:
            self.end_headers()   # 2026-10-25: the browser left (tab closed / reload) → BrokenPipe tracebacks in the log
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # 2026-10-11: ONE front page with a market filter. The US terminal (8777) is the front door; /mk/my/… and
    # /mk/hk/… are forwarded unchanged to the Malaysia (8778) and Hong Kong (8779) terminals, which keep their own
    # data (paper trades, track record, history, scans). Nothing is merged on disk, so no record can mix.
    _MK_PORTS = {"my": 8778, "hk": 8779}

    def _proxy(self, method: str) -> bool:
        import re as _re
        m = _re.match(r"^/mk/(my|hk)(/.*)?$", self.path)
        if not m:
            return False
        rest = m.group(2) or "/"
        port = self._MK_PORTS[m.group(1)]
        import urllib.request
        import urllib.error
        body = None
        if method == "POST":
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(n) if n else b""
        req = urllib.request.Request(f"http://127.0.0.1:{port}{rest}", data=body, method=method,
                                     headers={"Content-Type": self.headers.get("Content-Type", "application/json")})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data, code, ctype = r.read(), r.status, r.headers.get("Content-Type", "application/octet-stream")
        except urllib.error.HTTPError as e:
            data, code, ctype = e.read(), e.code, e.headers.get("Content-Type", "application/json")
        except Exception as e:
            name = {"my": "Malaysia", "hk": "Hong Kong"}[m.group(1)]
            msg = f"The {name} terminal (port {port}) is not running — start it with ./start_all.sh ({e.__class__.__name__})"
            if rest in ("/", "/index.html"):
                self._send(502, f"<html><body style='background:#0a0c10;color:#ddd;font-family:sans-serif;padding:40px'>"
                                f"<h2>{msg}</h2><p><a style='color:#8cf' href='/'>← back to US</a></p></body></html>".encode(),
                           "text/html; charset=utf-8")
            else:
                self._json({"error": msg}, 502)
            return True
        self._send(code, data, ctype)
        return True

    def _json(self, obj, code: int = 200) -> None:
        # Defense-in-depth: json.dumps() by default lets a stray float('nan')
        # through as a bare NaN token, which isn't valid JSON and breaks the
        # browser's JSON.parse(). Sanitize anywhere one could still slip in
        # (a source other than ohlcv_payload) rather than letting a chart
        # silently fail to load.
        obj = _scrub_nan(obj)
        self._send(code, json.dumps(obj, default=str).encode(), "application/json")

    def do_GET(self):
        import pwa_auth
        if pwa_auth.handle(self, "GET"):
            return
        if self._proxy("GET"):
            return
        path = self.path.split("?")[0]

        if path in ("/", "/index.html"):
            self._send(200, webui.page().encode(), "text/html; charset=utf-8")
        elif path == "/api/portfolio":
            self._json(portfolio_payload())
        elif path == "/api/symbol-search":
            # 2026-10-13: ticker/company autocomplete for manual holdings ("nv" → NVDA NVIDIA)
            import manual_holdings
            from urllib.parse import parse_qs, urlparse
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0]
            self._json({"results": manual_holdings.search(q)})
        elif path == "/api/manual-holdings":
            import manual_holdings
            self._json({"holdings": manual_holdings.load()})
        elif path == "/api/portfolio-allocation":
            self._json(portfolio_allocation_payload())
        elif path == "/api/macro-tracker":
            self._json(macro_tracker_payload())
        elif path == "/api/grok-fund":
            import grok_analyst
            self._json(grok_analyst.fund_view())
        elif path == "/api/ai-brain":
            import ai_brain
            self._json(ai_brain.status())
        elif path == "/api/engine-events":
            import engine_log
            from urllib.parse import parse_qs, urlparse
            d = int((parse_qs(urlparse(self.path).query).get("days", ["1"])[0]) or 1)
            self._json({"events": engine_log.recent(d)})
        elif path == "/api/scan-cache":
            # Added 2026-09-17: "it should be able to give an immediate
            # answer for morning scan when i click the second time" — lets
            # the frontend check for today's already-completed scan (see
            # scan_dedup.py) with one synchronous GET, so a repeat click can
            # skip the whole job-creation + 2s-poll + animated-pipeline UI
            # entirely and just render the cached result straight away,
            # instead of still visibly "running" a scan that's actually
            # returning instantly on the backend.
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            mode = (qs.get("mode", ["both"])[0] or "both").strip().lower()
            market = (qs.get("market", ["US"])[0] or "US").strip().upper()
            import market_cfg
            market = market_cfg.MARKET or market
            try:
                import scan_dedup
                cached = scan_dedup.get_cached(mode, market)
            except Exception:
                cached = None
            self._json({"cached": bool(cached), "result": cached})
        elif path.startswith("/api/job/"):
            jid = path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(jid)
            self._json(job or {"state": "error", "error": "unknown job"})
        elif path == "/api/scan/resumable":
            import scan_progress
            self._json(scan_progress.check_resumable())
        elif path.startswith("/api/search"):
            from urllib.parse import parse_qs, urlparse
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0]
            # Local history first (tickers you've actually researched before
            # — matches even if Yahoo's live search doesn't recognize a
            # shorthand/nickname, or the network call fails), then fill in
            # with Yahoo's live symbol search, skipping anything already
            # surfaced locally.
            import researched_tickers
            local = researched_tickers.search_local(q)
            remote = [r for r in search_symbols(q) if r["symbol"] not in {x["symbol"] for x in local}]
            self._json({"results": local + remote})
        elif path == "/api/researched":
            # Full local "already researched" list — the frontend caches
            # this once on load so autocomplete can match instantly without
            # a round trip, and still work if Yahoo's search is down.
            import researched_tickers
            self._json({"results": researched_tickers.list_all()})
        elif path.startswith("/api/chart/"):
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            sym = unquote(path.split("/api/chart/", 1)[1])
            data = ohlcv_payload(sym,
                                 # 1y so the 200SMA has enough bars to compute
                                 period=(qs.get("period") or ["1y"])[0],
                                 interval=(qs.get("interval") or ["1d"])[0])
            if not data.get("error"):
                data["bias"] = bias_read(data["bars"], data["indicators"])
            self._json(data)
        elif path == "/api/strategies":
            import strategies as st
            self._json({"strategies": st.list_strategies()})
        elif path.startswith("/api/volume-profile/"):
            import strategies as st
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            sym = unquote(path.split("/api/volume-profile/", 1)[1])
            d = ohlcv_payload(sym, period=(qs.get("period") or ["1y"])[0])
            self._json({"error": d["error"]} if d.get("error")
                       else st.volume_profile(d["bars"]))
        elif path == "/api/simple":
            # 2026-10-27 SIMPLE MODE: everything a busy owner needs on one screen, built server-side (no long text).
            self._json(simple_payload())
        elif path == "/api/signals":
            # 2026-11-10 crisp signal list: detected / recommends / reasons (signals.py)
            import signals
            self._json(signals.today())
        elif path == "/api/brief-progress":
            # 2026-11-13 real step-by-step progress of a running Research brief (research_brief.PROGRESS)
            from urllib.parse import urlparse as _up4, parse_qs as _pq4
            try:
                import research_brief
                self._json(research_brief.progress((_pq4(_up4(self.path).query).get("t") or [""])[0]))
            except Exception as _e:
                self._json({"error": str(_e)})
        elif path == "/api/brief":
            # 2026-11-12 short news-first research brief (research_brief.py) — replaces the 7-step card + deep dive on the page
            from urllib.parse import urlparse as _up3, parse_qs as _pq3
            _q3 = _pq3(_up3(self.path).query)
            try:
                import research_brief
                self._json(research_brief.brief((_q3.get("t") or [""])[0], (_q3.get("name") or [""])[0],
                                                fresh=(_q3.get("fresh") or ["0"])[0] == "1"))
            except Exception as _e:
                self._json({"error": repr(_e)})
        elif path == "/api/event-brief":
            from urllib.parse import urlparse as _up2, parse_qs as _pq2
            eid = (_pq2(_up2(self.path).query).get("id") or [""])[0]
            try:
                import signals
                evx = next((x for x in events_payload()["events"] if x.get("id") == eid), None)
                self._json(signals.event(evx) if evx else {"error": "event not found"})
            except Exception as _e:
                self._json({"error": repr(_e)})
        elif path == "/api/event-pdf":
            from urllib.parse import urlparse as _up, parse_qs as _pq
            eid = (_pq(_up(self.path).query).get("id") or [""])[0]
            try:
                import event_brief
                evx = next((x for x in events_payload()["events"] if x.get("id") == eid), None)
                fp = _Path(event_brief.build(evx)) if evx else None
            except Exception as _e:
                print(f"[event-pdf] {_e!r}")
                fp = None
            if fp and fp.exists():
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="XANTHUM-event-{eid}.pdf"')
                self.send_header("Content-Length", str(fp.stat().st_size))
                self.end_headers()
                try:
                    self.wfile.write(fp.read_bytes())
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self._json({"error": "event not found"}, 404)
        elif path == "/api/events":
            # 2026-10-27 PRO MODE: one live events calendar (macro, earnings, auctions, holdings events).
            self._json(events_payload())
        elif path == "/api/holdings-review":
            # Daily hold/sell/DCA verdicts for every position (holdings_review.py).
            import holdings_review
            from urllib.parse import parse_qs, urlparse
            if (parse_qs(urlparse(self.path).query).get("refresh") or ["0"])[0] == "1":
                holdings_review.refresh_async_if_stale(0)
            else:
                holdings_review.refresh_async_if_stale()
            import market_cfg
            _hr = holdings_review.get() or {}
            # 2026-10-11 market filter: never show another market's holdings (the MY file still had NVDA etc.)
            self._json({k: v for k, v in _hr.items() if k.startswith("_") or market_cfg.ok(k)})
        elif path == "/api/export/signals.csv":
            import exports
            self._send(200, exports.signals_csv(), "text/csv; charset=utf-8")
        elif path == "/api/export/trades.csv":
            import exports
            self._send(200, exports.trades_csv(), "text/csv; charset=utf-8")
        elif path in ("/report/scan", "/report/scan.pdf"):
            import exports
            self._send(200, exports.scan_report_html().encode(), "text/html; charset=utf-8")
        elif path in ("/report/bursa-watch", "/report/bursa-watch.pdf"):
            import exports
            self._send(200, exports.bursa_watch_html().encode(), "text/html; charset=utf-8")
        elif path.startswith("/memo/"):
            import exports
            tk = unquote(path.split("/memo/", 1)[1]).strip("/").upper()
            self._send(200, exports.memo_html(tk).encode(), "text/html; charset=utf-8")
        elif path == "/api/performance":
            # Tamper-proof track record (signal_ledger.py).
            import signal_ledger
            from urllib.parse import parse_qs, urlparse
            fresh = (parse_qs(urlparse(self.path).query).get("fresh") or ["0"])[0] == "1"
            self._json(signal_ledger.performance(use_cache=not fresh))
        elif path == "/api/walkforward":
            import walkforward
            try:
                res = json.loads(walkforward.OUT.read_text())
            except Exception:
                res = {}
            try:
                res["decision"] = json.loads(walkforward.TUNING.read_text())
            except Exception:
                res["decision"] = None
            self._json(res)
        elif path == "/api/verdict-compare":
            import verdict_compare
            self._json(verdict_compare.report())
        elif path == "/api/instance":
            import market_cfg
            self._json({"market": market_cfg.MARKET, "label": market_cfg.LABEL})
        elif path == "/api/claude-budget":
            import claude_budget
            self._json(claude_budget.status())
        elif path == "/api/strategy-hunt":
            import strategy_hunt
            try:
                self._json(json.loads(strategy_hunt.OUT.read_text()))
            except Exception:
                self._json({})
        elif path == "/api/ledger/verify":
            import signal_ledger
            self._json(signal_ledger.verify())
        elif path == "/api/post-mortems":
            # Why each closed trade won or lost + per-check scorecard + learned rules.
            import post_mortem
            pms = post_mortem._load(post_mortem.PM_FILE, [])
            self._json({"post_mortems": sorted(pms, key=lambda p: p.get("exit_date") or "", reverse=True)[:60],
                        "scorecard": post_mortem.scorecard(pms), "rules": post_mortem.learned_rules()})
        elif path == "/api/model-accuracy":
            import model_accuracy
            try:
                self._json(model_accuracy.compute(force="refresh=1" in (self.path or "")))
            except Exception as e:
                self._json({"error": repr(e)})
        elif path == "/api/benchmark":
            import benchmark_score
            try:
                self._json(benchmark_score.compute(force="refresh=1" in (self.path or "")))
            except Exception as e:
                self._json({"error": repr(e)})
        elif path in ("/api/peers", "/api/bear"):
            import peer_bear   # 2026-10-19 owner prompts: Peer Comparison + Bear Case
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            tk = (q.get("t", [""])[0] or "").strip().upper()
            if not tk:
                self._json({"error": "ticker missing"})
            else:
                try:
                    if path == "/api/peers":
                        rv = [x.strip().upper() for x in (q.get("rivals", [""])[0] or "").split(",") if x.strip()]
                        self._json(peer_bear.peers(tk, rivals=rv or None, refresh=q.get("refresh", ["0"])[0] == "1"))
                    else:
                        self._json(peer_bear.bear(tk, refresh=q.get("refresh", ["0"])[0] == "1"))
                except Exception as e:
                    self._json({"error": f"{type(e).__name__}: {e}"})
        elif path == "/api/market-brain":
            import market_brain
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            try:
                _rf = q.get("refresh", ["0"])[0] == "1"
                _c = Handler._MB_CACHE
                if not _rf and _c.get("d") and time.time() - _c.get("t", 0) < 90:
                    self._json(_c["d"])        # 2026-10-31: was rebuilt on every call (~4 s, called 2-3× per page open)
                    return
                b = market_brain.build(force=_rf)
                _d = {"brain": b, "lines": market_brain.lines(b, short=True), "record": market_brain.record(),
                      "live": market_brain.live(max_age_min=0 if _rf else 10)}
                _c.update(t=time.time(), d=_d)
                self._json(_d)
            except Exception as e:
                self._json({"error": repr(e)})
        elif path == "/api/transitions":
            try:
                import transition
                self._json({"record": transition.record(), "log": transition._j(transition.LOG, [])[-50:]})
            except Exception as e:
                self._json({"error": repr(e)})
        elif path == "/api/rotation":
            import rotation_radar
            try:
                sn = rotation_radar._j(rotation_radar.CACHE, {}) or {}
                import datetime as _dt
                try:
                    _age = (_dt.datetime.now() - _dt.datetime.fromisoformat(sn.get("at"))).total_seconds() / 60
                except Exception:
                    _age = 9999
                if not sn or _age > 20 or "refresh" in (self.path or ""):
                    sn = rotation_radar.run_once(send=False)
                self._json({"snapshot": sn, "text": rotation_radar.text(sn), "record": rotation_radar.record()})
            except Exception as e:
                self._json({"error": repr(e)})
        elif path == "/api/engine-health":
            # One-look engine health: audit rules, LLM breaker, recent audit fixes.
            import signal_audit, ask_xanthum
            try:
                log = json.loads(signal_audit.LOG.read_text())[-10:] if signal_audit.LOG.exists() else []
            except Exception:
                log = []
            self._json({"self_test_failed": signal_audit.self_test(),
                        "llm_primary_down": ask_xanthum.provider_down(ask_xanthum._provider()),
                        "recent_audits": log})
        elif path == "/api/health":
            self._json({"ok": True, "time": datetime.now().isoformat()})
        elif path == "/api/paper":
            _pp = paper_payload()
            try:   # 2026-10-12: show entries queued for the next market open (owner couldn't see them)
                import paper_trades as _ptq
                _pp["pending"] = [dict(p.get("args") or {}, queued_at=p.get("queued_at")) for p in _ptq._pending()]
            except Exception:
                _pp["pending"] = []
            try:   # 2026-10-13: trades deleted by hand (paper_trades_deleted.json) — shown behind a small box icon
                import paper_trades as _pth
                _pp["deleted"] = _pth.deleted_trades()[-300:]
            except Exception:
                _pp["deleted"] = []
            self._json(_pp)
        elif path == "/api/paper/breakdown":
            # Win rate broken down by direction / origin / conviction bucket
            # — pure arithmetic over your real closed paper trades, so you
            # can see which kind of setup is actually losing money instead
            # of guessing.
            #
            # Date/conviction filtering added 2026-09-22 per direct
            # instruction — this used to always analyze ALL closed trades
            # regardless of the "Show: Last 30 days" / "Conviction" dropdowns
            # right above it on the page, which was genuinely confusing next
            # to a filtered trade list below showing a different, smaller
            # set. Mirrors applyPaperFilter()'s own JS logic exactly (same
            # entry_date cutoff semantics, same "conviction N/10" parse out
            # of `source`) so the two panels always agree with each other.
            import paper_trades as pt
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            range_val = (qs.get("range") or ["all"])[0]
            conv_val = (qs.get("conviction") or ["all"])[0]
            from_val = (qs.get("from") or [""])[0]
            to_val = (qs.get("to") or [""])[0]
            trades = pt.list_trades()
            mk_val = (qs.get("market") or ["all"])[0].upper()
            import market_cfg
            mk_val = market_cfg.MARKET or mk_val
            if mk_val in ("US", "MY"):
                trades = [t for t in trades if (t.get("market") or pt.market_of(t.get("ticker"))) == mk_val]

            def _date_only(s):
                return (s or "")[:10]

            if range_val == "month":
                cutoff = datetime.now().strftime("%Y-%m-01")
                trades = [t for t in trades if _date_only(t.get("entry_date")) >= cutoff]
            elif range_val in ("30", "90", "7"):
                from datetime import timedelta
                cutoff = (datetime.now() - timedelta(days=int(range_val))).strftime("%Y-%m-%d")
                trades = [t for t in trades if _date_only(t.get("entry_date")) >= cutoff]
            elif range_val == "custom":
                if from_val:
                    trades = [t for t in trades if _date_only(t.get("entry_date")) >= from_val]
                if to_val:
                    trades = [t for t in trades if _date_only(t.get("entry_date")) <= to_val]
            # range_val == "all" (default) — no date filtering.

            if conv_val != "all":
                import re as _re

                def _entry_conviction(t):
                    m = _re.search(r"conviction (\d+)/10", t.get("source") or "", _re.I)
                    return int(m.group(1)) if m else None

                def _matches(n):
                    if n is None:
                        return False
                    if conv_val == "9-10":
                        return n >= 9
                    if conv_val == "1-5":
                        return n <= 5
                    return n == int(conv_val)

                trades = [t for t in trades if _matches(_entry_conviction(t))]

            self._json(pt.category_breakdown(trades, (qs.get("horizon") or ["SHORT"])[0]))
        elif path == "/api/watchlist":
            # Live futures/forex/crypto strip for the Gold/Crypto tab — same
            # free yfinance quote source as everything else, just grouped
            # like a TradingView watchlist so the page isn't empty below the
            # Kronos chart analysis. No API key, no LLM, no extra cost.
            import openbb_bridge
            groups = build_watchlist_groups()
            out = []
            for label, syms in groups:
                rows = []
                for sym, name in syms:
                    try:
                        q = openbb_bridge.get_quote(sym)
                    except Exception:
                        q = None
                    if q and q.get("price"):
                        price = q["price"]
                        prev = q.get("prev_close") or price
                        chg = price - prev
                        chg_pct = (chg / prev * 100) if prev else 0.0
                        rows.append({"symbol": sym, "name": name, "price": price,
                                     "chg": chg, "chg_pct": chg_pct, "removable": True})
                out.append({"group": label, "rows": rows})
            self._json({"groups": out, "time": datetime.now().isoformat()})
        elif path == "/api/notifications":
            # 2026-10-25 XANTHUM app inbox (every Telegram alert mirrored; shared by the US/MY/HK terminals)
            import notify_hub
            from urllib.parse import urlparse as _up, parse_qs as _pq
            q = _pq(_up(self.path).query)
            self._json(notify_hub.items(since=(q.get("since") or [""])[0], limit=int((q.get("limit") or ["120"])[0])))
        elif path == "/api/notifications/file":
            import notify_hub
            from urllib.parse import urlparse as _up, parse_qs as _pq
            nid = (_pq(_up(self.path).query).get("id") or [""])[0]
            it = next((x for x in notify_hub.items(limit=10**6)["items"] if x.get("id") == nid), None)
            fp = _Path(it["pdf"]) if it and it.get("pdf") else None
            if it and not (fp and fp.exists()):
                # 2026-10-25: alerts recorded before files were attached (or whose file was cleaned up) -> build the same
                # XANTHUM file from the alert text on demand, so every inbox item can be opened as a file
                try:
                    import tg_file
                    fp = _Path(tg_file.build(it.get("bot") or "news", it.get("text") or it.get("title") or ""))
                except Exception as _e:
                    print(f"[notify] on-demand file failed: {_e!r}")
            if fp and fp.exists() and fp.suffix.lower() == ".pdf" and "telegram_files" in str(fp):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="XANTHUM-{nid}.pdf"')
                self.send_header("Content-Length", str(fp.stat().st_size))
                self.end_headers()
                try:
                    self.wfile.write(fp.read_bytes())
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self._json({"error": "file not found"}, 404)
        elif path == "/api/push/prefs":
            import notify_hub
            self._json(notify_hub.prefs())
        elif path == "/api/push/key":
            import notify_hub
            self._json({"key": notify_hub.public_key(), **notify_hub.push_status()})
        elif path == "/api/fx":
            # 2026-10-20: USD->MYR display rate for the currency button (cached 30 min; last good / fallback if Yahoo is down)
            import time as _t, json as _j
            st = globals().setdefault("_FX_CACHE", {"rate": None, "ts": 0})
            if not st["rate"] or _t.time() - st["ts"] > 1800:
                rate = None
                try:
                    import yfinance as yf
                    d = yf.Ticker("MYR=X").history(period="5d")["Close"].dropna()
                    if len(d) and float(d.iloc[-1]) > 1:
                        rate = float(d.iloc[-1])
                except Exception:
                    pass
                if not rate:
                    try:
                        rate = float(_j.load(open("market_brain.json")).get("usd_myr") or 0) or None
                    except Exception:
                        rate = None
                if rate:
                    st["rate"], st["ts"] = rate, _t.time()
            self._json({"usd_myr": round(st["rate"] or 4.1, 4), "live": bool(st["rate"]), "time": datetime.now().isoformat()})
        elif path.startswith("/api/quotes"):
            # Fast, synchronous live-quote tick for the flickering ticker
            # display — real prices (same free/delayed source as everything
            # else here), just polled often. No MooMoo re-sync, no LLM, no
            # cost: this is a couple of yfinance quote calls per hit.
            from urllib.parse import parse_qs, urlparse
            import openbb_bridge
            qs = parse_qs(urlparse(self.path).query)
            raw = (qs.get("t") or [""])[0]
            tickers = [t.strip().upper() for t in raw.split(",") if t.strip()][:15]
            out = {}
            try:                                    # 2026-10-19: Moomoo (real-time, no Yahoo rate limit) first for US names
                import moomoo_data
                for r in moomoo_data.snapshot_many([t for t in tickers if "." not in t and "^" not in t and "=" not in t]) or []:
                    tk_ = str(r.get("code") or "").split(".", 1)[-1].upper()
                    if float(r.get("last_price") or 0) > 0:
                        out[tk_] = float(r["last_price"])
            except Exception:
                pass
            for tk in [t for t in tickers if t not in out]:
                try:
                    q = openbb_bridge.get_quote(tk)
                    if q and q.get("price"):
                        out[tk] = q["price"]
                except Exception:
                    continue
            self._json({"quotes": out, "time": datetime.now().isoformat()})
        elif path == "/api/berkshire":
            # 2026-10-13: AI Berkshire checklist lane — record + recent verdicts; ?t=TICKER runs one analysis (1 LLM call)
            import berkshire_lane
            from urllib.parse import parse_qs, urlparse
            tq = (parse_qs(urlparse(self.path).query).get("t") or [""])[0].strip()
            if tq:
                self._json(berkshire_lane.analyze(tq))
            else:
                self._json({"record": berkshire_lane.record(), "recent": berkshire_lane._j(berkshire_lane.LOG, [])[-40:]})
        elif path == "/api/alt-data":
            # 2026-10-11: government contracts / lobbying / famous-fund 13F — scoreboard per source + latest events
            import alt_data
            self._json({"record": alt_data.record(), "recent": alt_data.recent(40)})
        elif path == "/api/market-review":
            # Daily market-breadth snapshot — indices + sector leaders/
            # laggards, separate from any single ticker's signal. Cached
            # briefly at the module level via market_review's own logic
            # would be nice but isn't needed: this is only fetched once per
            # Dashboard load, not polled.
            import market_review
            self._json(market_review.build())
        elif path == "/api/pulse":
            # Market Pulse for the Research tab — broad market headlines plus
            # each holding's own news/earnings, all free (yfinance-backed
            # openbb_bridge.get_news), each headline gets a rule-based
            # (no LLM, no cost) plain-English "what this might mean" line.
            import market_pulse
            tickers = []
            try:
                import moomoo_bridge
                positions = moomoo_bridge.get_positions() or []
                tickers = [p.get("ticker") for p in positions if p.get("ticker")]
            except Exception:
                pass
            self._json(market_pulse.build(tickers))
        elif path == "/api/portfolio-manager":
            # Reads Market Pulse's news + your real MooMoo positions together
            # and asks an LLM (free Gemini key, same one chat already uses)
            # for a synthesized read across everything at once — not
            # headline-by-headline keyword tagging like /api/pulse, an actual
            # "what does this all mean for what I'm holding" pass. A genuine
            # prediction under uncertainty, never a guarantee, never a trade
            # suggestion — see portfolio_manager.py's SYSTEM prompt.
            import market_pulse
            import portfolio_manager
            positions = []
            tickers = []
            try:
                import moomoo_bridge
                positions = moomoo_bridge.get_positions() or []
                tickers = [p.get("ticker") for p in positions if p.get("ticker")]
            except Exception:
                pass
            if not positions:                       # 2026-11-14: no holdings → answer at once (was ~20 s of news fetching for nothing)
                self._json({"available": True, "holdings": [], "note": "No positions to rate right now."})
                return
            pulse = market_pulse.build(tickers)
            self._json(portfolio_manager.analyze(pulse, positions))
        elif path.startswith("/api/casefile/"):
            # Unified per-ticker history — every debate, logged signal, and
            # paper trade for one symbol in one chronological view instead
            # of hunting across three separate tabs.
            import casefile
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            self._json(casefile.build(tk))
        elif path == "/api/quant-rank":
            # Fetches TODAY's cached rank only — never triggers a fresh run
            # itself (that's the POST route below). Returns {"rank": null}
            # if nothing's been run yet today, so the UI can show "not run
            # today" rather than a stale or empty-looking table.
            import strategy_rank
            self._json({"rank": strategy_rank.todays_rank()})
        elif path == "/api/history":
            import scan_history
            self._json({"days": scan_history.list_days()})
        elif path.startswith("/api/history-ticker"):
            # 2026-10-08: Paper Trade → click ticker → History. Server-side search of the WHOLE log for one ticker
            # (the page used a cached day list, so trades logged after History was first opened never showed).
            import scan_history
            from urllib.parse import parse_qs, urlparse
            tk = ((parse_qs(urlparse(self.path).query).get("t") or [""])[0]).upper().strip()
            rows = [e for e in scan_history._parse_all() if e["ticker"] == tk]
            rows.sort(key=lambda e: e["ts"], reverse=True)
            self._json({"ticker": tk, "entries": rows})
        elif path.startswith("/api/history/"):
            import scan_history
            date_str = unquote(path.rsplit("/", 1)[-1])
            self._json({"date": date_str, "entries": scan_history.get_day(date_str)})
        elif path == "/api/telegram-log":
            # Chatbots tab — Telegram's Bot API has no history-fetch endpoint
            # for bots, so this reads telegram_bridge.py's own local send log
            # instead (everything XANTHUM has actually sent, not fetched live
            # from Telegram). bot= filters to one of levels/top5/news.
            import telegram_bridge
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            bot = (qs.get("bot") or [None])[0]
            self._json({"messages": telegram_bridge.history(bot, limit=200),
                       "configured": {n: telegram_bridge.configured(n) for n in telegram_bridge.BOT_NAMES}})
        # BUG FIXED 2026-09-25: these two were only ever registered in
        # do_POST, but webui.py fetches them with a plain GET — so Strategy
        # Lab's Conviction Calibration panel and the auto-tune log always
        # 404'd ("Could not load calibration data"). Read-only, so GET is the
        # right verb; the POST versions are left in place for compatibility.
        elif path == "/api/auto-tune-log":
            try:
                import auto_tune
                self._json({"log": auto_tune.get_log(), "state": auto_tune.get_state()})
            except Exception as e:
                self._json({"log": [], "error": str(e)})
        elif path == "/api/long-review":
            try:
                import horizons
                self._json(horizons.long_review())
            except Exception as e:
                self._json({"error": str(e)})
        elif path == "/api/conviction-calibration":
            try:
                import paper_trades as pt
                from urllib.parse import parse_qs as _pq, urlparse as _up
                self._json(pt.conviction_calibration(horizon=(_pq(_up(self.path).query).get("horizon") or ["SHORT"])[0]))
            except Exception as e:
                self._json({"rows": [], "error": str(e)})
        elif path == "/api/bursa-live":
            # Top of the Bursa Watch tab: KLCI, ringgit, exchange-wide
            # movers/unusual volume, Bursa headlines. 60s server-side cache.
            import bursa_live
            from urllib.parse import parse_qs, urlparse
            force = (parse_qs(urlparse(self.path).query).get("force") or ["0"])[0] == "1"
            self._json(bursa_live.build(force=force))
        elif path == "/api/bursa-live-prices":
            # Latest ticks from the acheong08/bursa WebSocket adapter. It is
            # read-only and starts its background connection when Bursa Watch
            # first requests this endpoint.
            from urllib.parse import parse_qs, urlparse
            import bursa_stream
            qs = parse_qs(urlparse(self.path).query)
            query = (qs.get("q") or [""])[0]
            try:
                limit = int((qs.get("limit") or ["120"])[0])
            except (TypeError, ValueError):
                limit = 120
            self._json(bursa_stream.snapshot(query=query, limit=limit))
        elif path == "/api/voices":
            # Notable Voices tab — watchlist + whatever's cached (never
            # triggers a fresh scan on its own; that's the POST route).
            import voices_agent
            cached = None
            try:
                c = json.loads(voices_agent.CACHE_FILE.read_text()) if voices_agent.CACHE_FILE.exists() else None
                cached = c.get("result") if c else None
            except Exception:
                cached = None
            self._json({"voices": voices_agent.watchlist(), "x_enabled": voices_agent.x_enabled(),
                        "x_source": "X API" if voices_agent.x_api_enabled() else
                                    ("xAI" if voices_agent.xai_enabled() else None),
                        "x_budget": voices_agent.x_budget() if voices_agent.x_api_enabled() else None,
                        "cached": cached})
        elif path == "/api/scenario/catalog":
            # Scenario tab's opening view: every data-backed event + what's
            # live right now (latest Fed move / CPI print, current VIX, oil)
            # + the user's holdings to pre-fill "your stocks".
            import scenario_engine
            out = scenario_engine.catalog()
            try:
                out["context"] = scenario_engine.current_context()
            except Exception as e:
                out["context"] = {"recent": [], "readings": {}, "error": str(e)}
            out["holdings"] = scenario_engine.default_holdings()
            self._json(out)
        elif path.startswith("/api/super-investor/"):
            # 13F "who's holding what" lookup — free on OpenBB's SEC
            # provider, no paid key needed. See openbb_bridge.SUPER_INVESTORS
            # for the maintained name->CIK list and super_investor_holdings()
            # for the 45-day-lag disclosure this always carries.
            import openbb_bridge
            name = unquote(path.rsplit("/", 1)[-1])
            self._json(openbb_bridge.super_investor_holdings(name) or
                       {"error": f"No data for '{name}'."})
        elif path == "/api/super-investors":
            # The maintained list itself, for a picker dropdown in the UI.
            import openbb_bridge
            names = sorted({v: k for k, v in openbb_bridge.SUPER_INVESTORS.items()}.values())
            self._json({"names": names})
        elif path.startswith("/api/congressional-trades/"):
            import openbb_bridge
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            self._json(openbb_bridge.congressional_trades(tk))
        elif path.startswith("/api/earnings-transcript/"):
            # Real, but honestly gated — see openbb_bridge.earnings_transcript's
            # docstring: no free provider for this exists on OpenBB's current
            # roster, so this returns {"available": false, "reason": ...}
            # until FMP_API_KEY is set in .env, never a fabricated summary.
            import openbb_bridge
            from urllib.parse import parse_qs, urlparse
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            qs = parse_qs(urlparse(self.path).query)
            year = (qs.get("year") or [None])[0]
            self._json(openbb_bridge.earnings_transcript(tk, int(year) if year else None))
        elif path == "/api/strategy-search":
            import strategy_search
            import strategy_live
            try:
                live = strategy_live.live_stats()
            except Exception as e:
                live = {"error": repr(e)}
            self._json({"search": strategy_search.latest(), "live": live})
        elif path in ("/logo.png", "/favicon.png"):
            logo_path = _Path(__file__).parent / "logo.png"
            if logo_path.exists():
                self._send(200, logo_path.read_bytes(), "image/png")
            else:
                self._json({"error": "not found"}, 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        import pwa_auth
        if pwa_auth.handle(self, "POST"):
            return
        if self._proxy("POST"):
            return
        path = self.path.split("?")[0]

        if path.startswith("/api/push/") or path == "/api/notifications/read":
            import notify_hub
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            try:
                if path == "/api/notifications/read":
                    self._json({"ok": True, "marked": notify_hub.mark_read(body.get("ids"))})
                elif path == "/api/push/subscribe":
                    self._json({"ok": True, "devices": notify_hub.subscribe(body.get("subscription") or {}, body.get("device", ""))})
                elif path == "/api/push/unsubscribe":
                    self._json({"ok": True, "devices": notify_hub.unsubscribe(body.get("endpoint", ""))})
                elif path == "/api/push/prefs":
                    self._json({"ok": True, **notify_hub.set_prefs(body.get("kinds") or {})})
                elif path == "/api/push/test":
                    self._json({"ok": True, **notify_hub.push_all("XANTHUM", "Notifications are on — alerts will arrive here.", "/?inbox=1", "test")})
                else:
                    self._json({"ok": False, "error": "unknown"})
            except Exception as e:
                self._json({"ok": False, "error": str(e)})
            return
        if path.startswith("/api/ai-brain/"):
            # 2026-10-18 "Bring your own AI": pick the analyst's brain, save a key to this terminal's .env, test it
            import ai_brain
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            act = path.rsplit("/", 1)[-1]
            if act == "select":
                self._json(ai_brain.select(body.get("provider", "")))
            elif act == "key":
                self._json(ai_brain.save_key(body.get("provider", ""), body.get("key", "")))
            elif act == "test":
                self._json(ai_brain.test(body.get("provider") or None))
            else:
                self._json({"ok": False, "error": "unknown action"})
            return
        if path == "/api/grok-chat":
            import grok_analyst
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            msg = (body.get("message") or "").strip()
            self._json({"reply": grok_analyst.chat(msg) if msg else ""})
            return
        if path.startswith("/api/manual-holdings"):
            # 2026-10-13: add / update / delete a hand-typed holding (stored locally, never sent to any broker)
            import manual_holdings
            length = int(self.headers.get("Content-Length", 0) or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            except Exception:
                body = {}
            try:
                if path == "/api/manual-holdings/add":
                    r = manual_holdings.add(str(body.get("ticker", "")), float(body.get("qty") or 0),
                                            float(body.get("cost_price") or 0), body.get("name"))
                    self._json({"ok": True, "holding": r})
                elif path == "/api/manual-holdings/update":
                    r = manual_holdings.update(str(body.get("id", "")),
                                               float(body["qty"]) if body.get("qty") not in (None, "") else None,
                                               float(body["cost_price"]) if body.get("cost_price") not in (None, "") else None)
                    self._json({"ok": bool(r), "holding": r})
                elif path.startswith("/api/manual-holdings/delete/"):
                    self._json({"ok": manual_holdings.remove(path.rsplit("/", 1)[-1])})
                else:
                    self._json({"ok": False, "error": "unknown action"}, 404)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
            return
        if path == "/api/scan/long-berkshire":
            # 2026-10-13: long-term Morning Scan → long-term cards rebuilt WITHOUT the bull/bear debate, judged by the
            # AI Berkshire checklist instead (insiders, catalysts, Voices, trend rules unchanged). Uses today's scan.
            jid = new_job()
            mk = os.environ.get("XANTHUM_MARKET", "US")

            def _job():
                try:
                    import scan_dedup, horizons, berkshire_lane
                    res = scan_dedup.get_cached("both", mk)
                    if not res:
                        with JOBS_LOCK:
                            JOBS[jid].update(state="error", error="Run the Morning Scan first — long-term ideas are built from today's scan.")
                        return
                    if res.get("long_mode") == "berkshire" and res.get("long_cards") is not None:
                        with JOBS_LOCK:
                            JOBS[jid].update(state="done", result={"long_cards": res["long_cards"], "cached": True}, pct=100)
                        return
                    set_status(jid, "Rebuilding long-term ideas without the debate…", 8)
                    cards = _long_cards_for(res, mk, use_debate=False)
                    cards = berkshire_lane.apply_to_long(cards, progress=lambda m, p: set_status(jid, m, p))
                    res["long_cards"], res["long_mode"] = cards, "berkshire"
                    scan_dedup.save("both", mk, {k: v for k, v in res.items() if k != "from_cache"}, source="long-berkshire")
                    with JOBS_LOCK:
                        JOBS[jid].update(state="done", result={"long_cards": cards}, pct=100)
                except Exception as e:
                    with JOBS_LOCK:
                        JOBS[jid].update(state="error", error=repr(e))
            threading.Thread(target=_job, daemon=True).start()
            self._json({"id": jid})
            return
        if path == "/api/strategy-search/run":
            import strategy_search
            jid = str(uuid.uuid4())
            with JOBS_LOCK:
                JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None, "result": None, "error": None}

            def _job():
                try:
                    r = strategy_search.run(progress=lambda m, p: set_status(jid, m, p))
                    with JOBS_LOCK:
                        JOBS[jid].update(state="done", result=r, pct=100)
                except Exception as e:
                    with JOBS_LOCK:
                        JOBS[jid].update(state="error", error=repr(e))
            threading.Thread(target=_job, daemon=True).start()
            self._json({"id": jid})
            return
        if path == "/api/scan":
            length = int(self.headers.get("Content-Length", 0))
            mode = "both"
            risk = sector = horizon = None
            max_hold_days = None
            resume = False
            market = "US"
            if length:
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                    mode = (body.get("mode") or "both").strip().lower()
                    risk = (body.get("risk") or "").strip().lower() or None
                    sector = (body.get("sector") or "").strip() or None
                    horizon = (body.get("horizon") or "").strip() or None
                    mhd = body.get("max_hold_days")
                    max_hold_days = int(mhd) if mhd else None
                    resume = bool(body.get("resume"))
                    market = (body.get("market") or "US").strip().upper()
                except Exception:
                    mode = "both"
            if mode not in ("buy", "short", "both"):
                mode = "both"
            if risk not in ("low", "medium", "high", None):
                risk = None
            if market not in ("US", "HK", "MY"):
                market = "US"
            import market_cfg
            if market_cfg.MARKET:
                market = market_cfg.MARKET
            jid = new_job()
            run_bg(jid, lambda: job_scan(jid, mode, risk=risk, sector=sector,
                                          horizon=horizon, max_hold_days=max_hold_days,
                                          resume=resume, market=market))
            self._json({"id": jid})
        elif path == "/api/auto-tune-log":
            try:
                import auto_tune
                self._json({"log": auto_tune.get_log(), "state": auto_tune.get_state()})
            except Exception as e:
                self._json({"log": [], "error": str(e)})
        elif path == "/api/conviction-calibration":
            try:
                import paper_trades as pt
                from urllib.parse import parse_qs as _pq, urlparse as _up
                self._json(pt.conviction_calibration(horizon=(_pq(_up(self.path).query).get("horizon") or ["SHORT"])[0]))
            except Exception as e:
                self._json({"rows": [], "error": str(e)})
        elif path == "/api/bursa-earnings/set":
            # Manual earnings-date entry for the pre-earnings watch, added
            # 2026-09-18 — this IS the free path, chosen deliberately over
            # a paid data API (EODHD, confirmed working but declined). A
            # human reading a date off klsescreener.com or bursamalaysia.com
            # and typing it in here is exactly the "personal, non-commercial
            # use" both sites' own terms allow; it's automated scraping of
            # their content that's barred, not a person's own memory of a
            # public number. Costs a few seconds per stock per quarter —
            # the real tradeoff for not paying for data.
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                ticker = (body.get("ticker") or "").strip().upper()
                date_str = (body.get("earnings_date") or "").strip()
                quarter = (body.get("quarter") or "").strip() or None
                if not ticker or not date_str:
                    self._json({"ok": False, "error": "ticker and earnings_date are required"})
                else:
                    datetime.fromisoformat(date_str[:10])  # validates format, raises if malformed
                    import bursa_earnings
                    bursa_earnings.set_manual_earnings_date(ticker, date_str, quarter)
                    self._json({"ok": True, "ticker": ticker, "earnings_date": date_str, "quarter": quarter})
            except Exception as e:
                self._json({"ok": False, "error": str(e)})
        elif path == "/api/pre-earnings-watch":
            # Live scan for the pre-earnings volume-anomaly strategy over
            # the real, verified mid-cap Bursa universe (scanner.MY_MIDCAP_
            # UNIVERSE) — added 2026-09-18, entry rule tightened 2026-09-19
            # (near-report window + confirmed up-close; the loose version
            # backtested net NEGATIVE vs buy&hold). Read-only, not auto-
            # traded; see pre_earnings_watch.py's docstring for why. Also
            # returns win_rate() — the REAL, measured track record from
            # resolved fires, not a target or an assumption. No backtest in
            # this project has shown anywhere near 80-90%; don't let the UI
            # imply otherwise until win_rate()['reliable'] is true.
            try:
                import pre_earnings_watch
                results = pre_earnings_watch.scan_watchlist()
                self._json({
                    "results": results,
                    "flagged": [r for r in results if r.get("flagged")],
                    "track_record": pre_earnings_watch.win_rate(),
                    "category_labels": pre_earnings_watch._CATEGORY_LABELS,
                })
            except Exception as e:
                self._json({"results": [], "flagged": [], "track_record": None, "category_labels": {}, "error": str(e)})
        elif path == "/api/lens-track-record":
            # Per-lens hit rate (TradingAgents / Kronos / backtested
            # strategies / Smart Money Concepts) — added 2026-09-18 to
            # answer "is Kronos really accurate" with real, growing data
            # instead of trust in the vendor. See lens_track_record.py.
            try:
                import lens_track_record
                self._json(lens_track_record.summary())
            except Exception as e:
                self._json({"rows": [], "error": str(e)})
        elif path == "/api/cross-listing":
            try:
                import cross_listing
                self._json({"pairs": cross_listing.check_all()})
            except Exception as e:
                self._json({"pairs": [], "error": str(e)})
        elif path == "/api/exit-review/run":
            # Manual trigger only, same "costs something real, click when
            # you want it" rule as Quant Rank and Morning Scan.
            jid = new_job()
            run_bg(jid, lambda: job_exit_review(jid))
            self._json({"id": jid})
        elif path == "/api/ask":
            # Ask XANTHUM — read-only natural-language Q&A over this app's
            # own data (paper trades, portfolio, self-improvement reports).
            # One LLM call per question, no tool-use/browsing, and no path
            # anywhere near order placement.
            length = int(self.headers.get("Content-Length", 0))
            question = ""
            if length:
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                    question = (body.get("question") or "").strip()
                except Exception:
                    question = ""
            try:
                import ask_xanthum
                self._json(ask_xanthum.ask(question))
            except Exception as e:
                self._json({"answer": None, "provider": None, "error": str(e)})
        elif path == "/api/quant-rank/run":
            # Manual trigger only — mirrors the Morning Scan's own "no
            # auto-run, only when you click it" behavior. This can take a
            # minute or two (11 strategies x ~30 tickers, all real
            # backtests, zero LLM cost) so it runs as a background job with
            # progress like everything else.
            jid = new_job()
            run_bg(jid, lambda: job_quant_rank(jid))
            self._json({"id": jid})
        elif path.startswith("/api/job/") and path.endswith("/cancel"):
            # Stop button (Research + Morning Scan) — flags the job so it
            # stops at its next safe checkpoint instead of burning further
            # API/LLM calls on tickers or stages it hasn't started yet.
            jid = path.split("/")[3]
            self._json({"ok": request_cancel(jid)})
        elif path.startswith("/api/analyze/"):
            from urllib.parse import parse_qs, urlparse
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            qs = parse_qs(urlparse(self.path).query)
            name = (qs.get("name") or [""])[0]
            # Remember this ticker (and its company name, if the frontend
            # had one from the autocomplete pick) so it always resurfaces in
            # search later, even under a shorthand Yahoo's live index misses.
            try:
                import researched_tickers
                researched_tickers.record(tk, name=name)
            except Exception:
                pass
            jid = new_job()
            run_bg(jid, lambda: job_analyze(jid, tk))
            self._json({"id": jid})
        elif path.startswith("/api/deep-dive/"):
            from urllib.parse import parse_qs, urlparse
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            dd_lang = (parse_qs(urlparse(self.path).query).get("lang") or ["en"])[0]
            jid = new_job()
            run_bg(jid, lambda: job_deep_dive(jid, tk, lang=dd_lang))
            self._json({"id": jid})
        elif path == "/api/translate":
            # 中文 mode: live translation of AI-generated text (debate,
            # reasons, rationale), cached forever per unique string.
            import translate
            length = int(self.headers.get("Content-Length", 0) or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            except Exception:
                body = {}
            self._json({"out": translate.translate(body.get("texts") or [], body.get("lang") or "zh")})
        elif path == "/api/portfolio-risk":
            # portfolio_risk.py — concentration, correlation, VaR, stress tests on real positions.
            jid = new_job()

            def _risk_job():
                import portfolio_risk
                set_status(jid, "Pulling a year of prices for every holding…", 30)
                return portfolio_risk.analyze()
            run_bg(jid, _risk_job)
            self._json({"id": jid})
        elif path == "/api/special-setups":
            # special_setups.py — insider cluster buys + post-earnings drift. Free data, on click.
            from urllib.parse import parse_qs, urlparse
            import special_setups
            force = (parse_qs(urlparse(self.path).query).get("force") or ["0"])[0] == "1"
            jid = new_job()
            run_bg(jid, lambda: special_setups.run(use_cache=not force,
                                                   progress=lambda m, pc: set_status(jid, m, pc)))
            self._json({"id": jid})
        elif path == "/api/voices/scan":
            from urllib.parse import parse_qs, urlparse
            import voices_agent
            qs = parse_qs(urlparse(self.path).query)
            days = int((qs.get("days") or ["3"])[0] or 3)
            lang = (qs.get("lang") or ["en"])[0]
            force = (qs.get("force") or ["0"])[0] == "1"
            jid = new_job()
            run_bg(jid, lambda: voices_agent.scan(days=days, lang=lang, use_cache=not force,
                                                  progress=lambda m, p: set_status(jid, m, p)))
            self._json({"id": jid})
        elif path == "/api/voices/watchlist":
            from urllib.parse import parse_qs, urlparse
            import voices_agent
            qs = parse_qs(urlparse(self.path).query)
            try:
                if (qs.get("remove") or [""])[0]:
                    v = voices_agent.remove_voice(qs["remove"][0])
                else:
                    v = voices_agent.add_voice(name=(qs.get("name") or [""])[0],
                                               handle=(qs.get("handle") or [""])[0])
                self._json({"voices": v})
            except ValueError as e:
                self._json({"error": str(e)}, 400)
        elif path in ("/api/scenario/run", "/api/scenario/ask"):
            # Scenario tab (added 2026-09-25) — real event study on FRED +
            # yfinance history, then one grounded write-up. Background job:
            # the first run of the day downloads ~26 years of prices.
            from urllib.parse import parse_qs, urlparse
            import scenario_engine
            qs = parse_qs(urlparse(self.path).query)
            lang = (qs.get("lang") or ["en"])[0]
            extra = [t for t in (qs.get("extra") or [""])[0].split(",") if t.strip()]
            jid = new_job()
            prog = lambda msg, pct: set_status(jid, msg, pct)
            if path.endswith("/run"):
                ev = (qs.get("event") or ["fed_hike"])[0]
                run_bg(jid, lambda: scenario_engine.run(ev, extra, lang=lang, progress=prog))
            else:
                q = (qs.get("q") or [""])[0].strip()
                if not q:
                    self._json({"error": "q is required"}, 400)
                    return
                run_bg(jid, lambda: scenario_engine.ask(q, extra, lang=lang, progress=prog))
            self._json({"id": jid})
        elif path.startswith("/api/quant-debate/"):
            # Second opinion for a quant-validated card: run the live AI
            # debate on it too, then combine both into one final verdict.
            # ?strategy_id=... is required since the same ticker could show
            # up under more than one active strategy.
            from urllib.parse import parse_qs, urlparse
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            qs = parse_qs(urlparse(self.path).query)
            strategy_id = (qs.get("strategy_id") or [""])[0]
            if not strategy_id:
                self._json({"error": "strategy_id query param is required"}, 400)
                return
            jid = new_job()
            run_bg(jid, lambda: job_quant_debate(jid, tk, strategy_id))
            self._json({"id": jid})
        elif path.startswith("/api/holding/"):
            # Adaptive holding engine (holding_engine.py) — free data, no LLM.
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            jid = new_job()

            def _hold_job():
                import holding_engine, moomoo_bridge
                set_status(jid, f"Running every lens on {tk}…", 30)
                entry = pnl = None
                try:
                    for p in moomoo_bridge.get_positions() or []:
                        if p.get("ticker") == tk:
                            entry, pnl = p.get("cost_price"), p.get("pnl_pct")
                except Exception:
                    pass
                return holding_engine.review(tk, entry=entry, pnl_pct=pnl)
            run_bg(jid, _hold_job)
            self._json({"id": jid})
        elif path.startswith("/api/position-debate/"):
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            jid = new_job()
            run_bg(jid, lambda: job_position_debate(jid, tk))
            self._json({"id": jid})
        elif path.startswith("/api/position/"):
            tk = unquote(path.rsplit("/", 1)[-1]).upper()
            jid = new_job()
            run_bg(jid, lambda: job_position(jid, tk))
            self._json({"id": jid})
        elif path.startswith("/api/backtest/"):
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            sym = unquote(path.split("/api/backtest/", 1)[1])
            jid = new_job()
            run_bg(jid, lambda: job_backtest(
                jid, sym,
                (qs.get("strategy") or ["trend_pullback"])[0],
                (qs.get("period") or ["5y"])[0],
                float((qs.get("stop") or ["3"])[0]),
                float((qs.get("target") or ["6"])[0]),
                (qs.get("short") or ["1"])[0] != "0"))
            self._json({"id": jid})
        elif path.startswith("/api/kronos/"):
            sym = unquote(path.rsplit("/", 1)[-1])
            jid = new_job()
            run_bg(jid, lambda: job_kronos(jid, sym))
            self._json({"id": jid})
        elif path == "/api/nl-strategy":
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            except Exception:
                body = {}
            symbol = (body.get("symbol") or "").strip()
            description = (body.get("description") or "").strip()
            if not symbol or not description:
                self._json({"error": "symbol and description are both required"})
                return
            jid = new_job()
            run_bg(jid, lambda: job_nl_strategy(
                jid, symbol, description,
                (body.get("period") or "5y"),
                float(body.get("stop") or 3),
                float(body.get("target") or 6),
                bool(body.get("short", True))))
            self._json({"id": jid})
        elif path == "/api/paper/add":
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                body = {}
            import paper_trades as pt
            ticker = str(body.get("ticker", "")).strip().upper()
            if not ticker:
                self._json({"error": "ticker is required"}, 400)
                return
            entry_raw = body.get("entry_price")
            if entry_raw in (None, ""):
                entry = paper_live_prices([ticker]).get(ticker)
                if not entry:
                    self._json({"error": f"couldn't fetch a live price for {ticker} — enter one manually"}, 502)
                    return
            else:
                try:
                    entry = float(entry_raw)
                except (TypeError, ValueError):
                    self._json({"error": "entry_price must be a number"}, 400)
                    return
            try:
                qty = float(body.get("qty"))
            except (TypeError, ValueError):
                self._json({"error": "qty must be a number"}, 400)
                return
            if entry <= 0 or qty <= 0:
                self._json({"error": "entry_price and qty must be positive"}, 400)
                return
            # direction/stop/target_1/target_2, when the caller has them (the
            # "📝 Paper trade this" button on a signal card does — a bare
            # manual add from the form usually won't), are what let
            # check_auto_close() ever fire for this trade. Without forwarding
            # these, every trade added through this endpoint defaulted to
            # direction=LONG with no stop/target set, so it could NEVER
            # auto-close no matter how the price moved — it just sat open
            # until someone closed it by hand. (The scan's own auto-add path
            # in job_scan() already did this correctly; this endpoint didn't.)
            def _num(key):
                v = body.get(key)
                try:
                    return float(v) if v not in (None, "") else None
                except (TypeError, ValueError):
                    return None
            trade = pt.add_trade(ticker, entry, qty,
                                 source=str(body.get("source", "")),
                                 name=str(body.get("name", "")),
                                 direction=str(body.get("direction") or "LONG"),
                                 stop=_num("stop"), target_1=_num("target_1"), target_2=_num("target_2"),
                                 strategy_id=(str(body.get("strategy_id")) if body.get("strategy_id") else None))
            self._json(trade)
        elif path.startswith("/api/paper/close/"):
            tid = unquote(path.rsplit("/", 1)[-1])
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                body = {}
            import paper_trades as pt
            exit_price = body.get("exit_price")
            if exit_price is None:
                # No price supplied — close at the current live price. Must
                # filter to status=="open" here too: a legacy id-collision
                # (two trades sharing one id — see paper_trades.add_trade's
                # comment) previously let this resolve to an already-closed
                # record and fetch/apply the WRONG ticker's price to the
                # trade actually being closed.
                trades = pt.list_trades()
                t = next((x for x in trades if x["id"] == tid and x["status"] == "open"), None)
                if not t:
                    self._json({"error": "trade not found"}, 404)
                    return
                exit_price = paper_live_prices([t["ticker"]]).get(t["ticker"])
                if not exit_price:
                    self._json({"error": "couldn't fetch a live price to close at"}, 502)
                    return
            trade = pt.close_trade(tid, float(exit_price))
            self._json(trade or {"error": "trade not found or already closed"}, 200 if trade else 404)
        elif path.startswith("/api/paper/delete/"):
            tid = unquote(path.rsplit("/", 1)[-1])
            import paper_trades as pt
            ok = pt.delete_trade(tid)
            self._json({"deleted": ok})
        elif path == "/api/watchlist/add":
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                body = {}
            symbol = str(body.get("symbol", "")).strip().upper()
            if not symbol:
                self._json({"error": "symbol is required"}, 400)
                return
            name = str(body.get("name", "")).strip() or symbol
            # Sanity-check the symbol actually resolves to a real quote
            # before saving it — otherwise a typo just sits in the watchlist
            # forever showing "no data".
            import openbb_bridge
            try:
                q = openbb_bridge.get_quote(symbol)
            except Exception:
                q = None
            if not q or not q.get("price"):
                self._json({"error": f"couldn't get a live quote for '{symbol}' — check the symbol"}, 400)
                return
            prefs = _load_watchlist_prefs()
            prefs["hidden"] = [h for h in prefs.get("hidden", []) if h != symbol]  # un-hide if re-added
            custom = prefs.get("custom", [])
            if not any(c.get("symbol") == symbol for c in custom):
                custom.append({"symbol": symbol, "name": name})
            prefs["custom"] = custom
            _save_watchlist_prefs(prefs)
            self._json({"ok": True, "symbol": symbol, "name": name})
        elif path == "/api/watchlist/remove":
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                body = {}
            symbol = str(body.get("symbol", "")).strip().upper()
            if not symbol:
                self._json({"error": "symbol is required"}, 400)
                return
            prefs = _load_watchlist_prefs()
            # Works for both a custom (searched-and-added) entry and a
            # built-in default — a default symbol just gets recorded as
            # hidden instead of being deleted from code.
            prefs["custom"] = [c for c in prefs.get("custom", []) if c.get("symbol") != symbol]
            hidden = set(prefs.get("hidden", []))
            hidden.add(symbol)
            prefs["hidden"] = sorted(hidden)
            _save_watchlist_prefs(prefs)
            self._json({"ok": True, "symbol": symbol})
        elif path == "/api/chat":
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                body = {}
            msg = str(body.get("message", "")).strip()
            history = body.get("history", []) or []
            if not msg:
                self._json({"error": "empty message"}, 400)
                return
            jid = new_job()
            run_bg(jid, lambda: job_chat(jid, msg, history))
            self._json({"id": jid})
        else:
            self._json({"error": "not found"}, 404)


def main() -> None:
    args = sys.argv[1:]
    port = 8777
    if "--port" in args:
        port = int(args[args.index("--port") + 1])

    url = f"http://localhost:{port}"
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    # 2026-10-11: serve the page FIRST. Before, serve_forever() only ran after every background starter returned —
    # if one of them hung (e.g. OpenD accepting the socket but never answering), the page was "refused to connect"
    # forever even though the log showed the banner. Now the dashboard is up within a second, whatever else does.
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()

    # Engine self-test on every start (signal_audit.self_test): replays every
    # real past mistake (MDB, PGEN, CAAP, Kronos-down, bad stops, NaN prices).
    # If any rule is broken by a code change, you hear about it on Telegram
    # instead of finding out from a bad signal.
    try:
        import signal_audit
        _failed = signal_audit.self_test()
        if _failed:
            print("!!! ENGINE SELF-TEST FAILED: " + "; ".join(_failed))
            try:
                import telegram_bridge
                telegram_bridge.send("top5", "🚨 XANTHUM engine self-test FAILED at startup — these safety rules "
                                     "are broken, don't trust today's signals until fixed:\n- " + "\n- ".join(_failed))
            except Exception:
                pass
        else:
            print("[self-test] all signal-audit rules hold ✓")
    except Exception as e:
        print(f"!!! engine self-test could not run: {e!r}")

    threading.Thread(target=paper_backfill_today, daemon=True, name="paper-backfill").start()

    try:
        import strategy_live
        strategy_live.start()
    except Exception as e:
        print(f"[strategy_live] could not start: {e!r}")
    try:
        import us_edge
        us_edge.start()   # 2026-10-13: the 2 US rules that passed the 10-year test (SHOCK + DIP), paper lane
        try:
            import daytrade_lane
            daytrade_lane.start()   # 2026-10-28: insider & catalyst day-trade paper lane
        except Exception as _e:
            print(f"[daytrade] start failed: {_e!r}")
    except Exception as e:
        print(f"[us_edge] could not start: {e!r}")
    try:
        import earnings_watch
        earnings_watch.start()   # 2026-10-21: info-only "next SMCI/TSLA" earnings list from Moomoo calendar; EARN_WATCH=0 off
        import earnings_radar
        earnings_radar.start()   # 2026-10-28: earnings-today brief + earnings gap alerts (alert only); EARN_RADAR=0 off
    except Exception as e:
        print(f"[earnings_watch] could not start: {e!r}")
    try:
        import buy_zone
        buy_zone.start()   # 2026-10-18: weekly 100/200-day buy-zone limit orders (fill only if price comes down)
    except Exception as e:
        print(f"[buy_zone] could not start: {e!r}")
    try:
        import rotation_radar
        rotation_radar.start()   # 2026-10-13: sector money-flow vs S&P (semis out / defensives in), Telegram on change
    except Exception as e:
        print(f"[rotation_radar] could not start: {e!r}")
    if os.environ.get("XANTHUM_MARKET", "US") == "US":
        try:
            import voices_watch
            voices_watch.start()
            try:
                import insider_radar
                insider_radar.start()
                try:
                    import press_wire
                    press_wire.start()      # 2026-10-20 miss study: company press releases with the ticker, every minute
                except Exception as _epw:
                    print(f"[press_wire] failed to start: {_epw!r}")
                import early_radar
                early_radar.start()
                import filings_8k
                filings_8k.start()
                import alt_data
                alt_data.start()
                import berkshire_lane
                berkshire_lane.start()
                import miss_audit
                miss_audit.start()
                import live_movers
                live_movers.start()
                import grok_analyst
                grok_analyst.start()
            except Exception as e:
                print(f"[insider_radar] not started: {e!r}")
        except Exception as e:
            print(f"[voices_watch] could not start: {e!r}")
    if os.environ.get("SERENITY_AUTO", "1") == "1" and os.environ.get("XANTHUM_MARKET", "US") == "US":
        try:
            import daily_intel   # one combined Serenity + Voices/Prediction run per day (replaces 20-min polling)
            daily_intel.start()
        except Exception as e:
            print(f"[daily_intel] failed to start: {e!r}")

    print(f"""
╔══════════════════════════════════════════════════════╗
║   XANTHUM — AI Investment Terminal                   ║
╚══════════════════════════════════════════════════════╝

  Open:  {url}

  Dashboard  live portfolio + per-position deep dives
  Research   full debate on any ticker, any time

  Leave this running. Ctrl+C to stop.
  Read-only — XANTHUM never places trades.
""")

    if "--no-open" not in args:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    # 2026-10-11: the Hong Kong terminal is view/research/paper only — no news desk, no alerts, no auto scan,
    # no Telegram (owner: "don't touch the automations; news/insider stay US").
    _quiet = os.environ.get("XANTHUM_MARKET", "US") == "HK"
    if _quiet:
        print("[HK] quiet terminal — research, scan on click, paper trades only; no background alerts")
    try:
        if not _quiet:
            import news_desk
            news_desk.start()
    except Exception as e:
        print(f"[news_desk] failed to start: {e}")

    try:
        if not _quiet:
            import position_watcher
            position_watcher.start()  # no-op unless the news/levels bots are configured in .env
            try:
                import portfolio_manager
                portfolio_manager.warm_loop()   # 2026-10-12: keep the Portfolio Manager read fresh hourly
            except Exception as e:
                print(f"[server] portfolio_manager warm loop not started: {e!r}")
    except Exception as e:
        print(f"[position_watcher] failed to start: {e}")

    try:
        import paper_watcher
        paper_watcher.start()  # always runs the daily conviction refresh; Telegram close-alerts are no-op unless the levels bot is configured
    except Exception as e:
        print(f"[paper_watcher] failed to start: {e}")

    try:
        if not _quiet:
            import auto_scan
            auto_scan.start()  # no-op unless AUTO_SCAN_ENABLED=1 in .env
    except Exception as e:
        print(f"[auto_scan] failed to start: {e}")

    try:
        if os.environ.get("XANTHUM_MARKET", "MY") == "MY":
            import bursa_watcher
            bursa_watcher.start()  # no-op unless the "levels" Telegram bot is configured in .env
            try:
                import telegram_bridge as _tb
                _tb.start_bursa_batch()   # 2026-10-20: Bursa bot = 3 files a day (10:30 / 12:35 / 17:10)
            except Exception as _ebb:
                print(f"[telegram] bursa batch failed to start: {_ebb!r}")
            try:
                import bursa_52w
                bursa_52w.start()   # MY terminal only; BURSA_52W=0 off
                import bursa_insider
                bursa_insider.start()   # MY only; Bursa director-buying lane (i3investor); BURSA_INSIDER=0 off
                import bursa_miss_audit
                bursa_miss_audit.start()   # MY only; 2026-10-24 daily Bursa miss report (17:20 MYT); BURSA_MISS_AUDIT=0 off
                import berkshire_lane
                berkshire_lane.start()
            except Exception as _e52:
                print(f"[bursa_52w] failed to start: {_e52!r}")
    except Exception as e:
        print(f"[bursa_watcher] failed to start: {e}")

    try:
        # 2026-09-28: Notable Voices + prediction now run ONLY when you click
        # Scan on the Voices page (per request). Set VOICES_AUTO=1 to restore
        # the hourly background watcher.
        if os.environ.get("VOICES_AUTO", "0") == "1":
            import voices_watcher
            voices_watcher.start()
    except Exception as e:
        print(f"[voices_watcher] failed to start: {e}")

    try:
        if not _quiet:
            import telegram_listener
            telegram_listener.start()  # no-op unless the top5 bot is configured in .env
    except Exception as e:
        print(f"[telegram_listener] failed to start: {e}")

    print(f"[server] all background workers started — page live at {url}")
    try:
        import time as _tm
        while True:
            _tm.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopped.")
        srv.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Guarantee any startup/runtime crash is actually visible in
        # xanthum_server.log instead of silently vanishing right before
        # launchd (KeepAlive) restarts the process again.
        print("\n[FATAL] server.py crashed:")
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        raise
