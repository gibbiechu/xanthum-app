"""
daily_intel.py — ONE combined intel run per day (default 13:00 server time, US terminal only).

  1. Read Serenity's new X posts ONCE (X API is pay-per-post, so no 20-minute polling).
  2. Run the Notable Voices + Prediction scan ONCE.
  3. Merge both into a single ranking (repeat bullish mentions, buy calls, number of people, prediction-model rank)
     and send ONLY the top DAILY_INTEL_MAX_RESEARCH (default 2) names through the full research engine.
  4. Telegram: short summary + one research PDF per name. Names join today's scan (flagged) and are paper-traded
     if they clear the normal gates.
Config (.env): DAILY_INTEL_TIME=13:00  DAILY_INTEL_MAX_RESEARCH=2  DAILY_INTEL_WEEKENDS=0
Telegram: "intel now" forces a run. Read-only — never places an order.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

STATE = Path(__file__).parent / "daily_intel_state.json"
_LOCK = threading.Lock()
_started = False


def _load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save(d: dict) -> None:
    STATE.write_text(json.dumps(d, indent=1, default=str))


def _held() -> set:
    try:
        import moomoo_bridge
        return {(p.get("ticker") or "").upper() for p in (moomoo_bridge.get_positions() or [])}
    except Exception:
        return set()


def rank(s_tal: dict, voices: dict | None, st: dict) -> list[dict]:
    """Merged candidate ranking. Higher = more mentions / more capability."""
    cand: dict[str, dict] = {}

    def slot(sym):
        return cand.setdefault(sym, {"symbol": sym, "score": 0.0, "why": [], "serenity": None, "voices": None})
    for sym, d in (s_tal or {}).items():
        if not d.get("bull") or not re.fullmatch(r"[A-Z]{1,5}", sym):
            continue
        sc = d["bull"] * 3 + d.get("buy_calls", 0) * 2 + {"HIGH CONVICTION": 5, "REPEATED": 2}.get(d.get("tier"), 0) - d.get("bear", 0) * 2
        c = slot(sym)
        c["score"] += sc
        c["serenity"] = d
        c["why"].append(f"Serenity: {d['bull']} bullish post(s) on {d.get('n_days', 1)} day(s)" + (f", {d['buy_calls']} buy call(s)" if d.get("buy_calls") else ""))
    for i, b in enumerate((voices or {}).get("buy_list") or []):
        sym = (b.get("symbol") or "").upper()
        if not sym:
            continue
        sc = max(1, 6 - i) + 1.5 * len(b.get("people") or [])
        c = slot(sym)
        c["score"] += sc
        c["voices"] = b
        c["why"].append(f"Voices+Prediction #{i + 1}" + (f" ({', '.join((b.get('people') or [])[:3])})" if b.get("people") else ""))
    if s_tal and voices:   # on both lists = strongest agreement
        for c in cand.values():
            if c["serenity"] and c["voices"]:
                c["score"] += 4
                c["why"].append("on BOTH lists")
    held = _held()
    out = []
    for c in cand.values():
        if c["symbol"] in held:
            continue
        prev = (st.get("researched") or {}).get(c["symbol"])
        if prev and prev.get("date"):
            # 2026-10-22: AAOI was re-researched 8 times (Serenity names it in almost every post) and always came back NO BUY.
            # A NO BUY verdict is kept for DAILY_INTEL_NOBUY_DAYS (7); other verdicts for DAILY_INTEL_COOLDOWN_DAYS (3).
            age = (datetime.now() - datetime.strptime(prev["date"], "%Y-%m-%d")).days
            wait = int(os.environ.get("DAILY_INTEL_NOBUY_DAYS", "7")) if (prev.get("verdict") or "") == "NO BUY" \
                else int(os.environ.get("DAILY_INTEL_COOLDOWN_DAYS", "3"))
            if age < wait:
                continue
        out.append(c)
    out.sort(key=lambda c: -c["score"])
    return out


def _research(sym: str, c: dict, s_state: dict, s_tal: dict) -> dict | None:
    import server
    import voices_pick
    if c.get("serenity"):      # Serenity path: full tagging + PDF + paper backfill
        import serenity_desk
        serenity_desk.research(sym, s_state, s_tal)
        v = s_state["researched"].get(sym) or {}
        return {"symbol": sym, "verdict": v.get("verdict"), "signal": v.get("signal"), "conviction": v.get("conviction"), "card": v.get("card")}
    jid = str(uuid.uuid4())
    with server.JOBS_LOCK:
        server.JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None, "result": None, "error": None, "cancel": False}
    res = server.job_deep_dive(jid, sym)
    if res.get("error") and not res.get("report"):
        return None
    card = dict(res.get("card") or {})
    card["origin"] = "NV+PM"
    card["origin_label"] = "From Notable Voices + Prediction Model"
    hd = res.get("header") or {}
    fv = voices_pick.final_verdict(card, hd)
    card["nvpm_verdict"] = fv["label"]
    card["final_verdict"] = fv
    res["card"] = card
    voices_pick.research_pdf(sym, res, f"🧭 {sym} — Voices + Prediction pick · {fv['text']}. Full research PDF.")
    return {"symbol": sym, "verdict": card["nvpm_verdict"], "signal": card.get("signal"), "conviction": card.get("conviction"), "card": card}


def run(force: bool = False) -> dict:
    import telegram_bridge
    try:
        import telegram_listener
        telegram_listener._ctx.bot = "intel"   # PDFs from this run go to the Intel bot
    except Exception:
        pass
    with _LOCK:
        st = _load()
        today = datetime.now().strftime("%Y-%m-%d")
        if st.get("date") == today and not force:
            return st
        st = {**st, "date": today, "started": datetime.now().isoformat(timespec="minutes")}
        _save(st)
        # 1. Serenity — one read
        import serenity_desk
        s_state_n = {"new": 0, "errors": None}
        try:
            s_state_n = serenity_desk.poll_once(research=False)
        except Exception as e:
            s_state_n["errors"] = repr(e)
        s_state = serenity_desk._load()
        s_tal = serenity_desk.tally(s_state)
        # 2. Voices + Prediction — one scan
        voices = None
        try:
            import voices_agent
            import scan_extras
            voices_agent.scan(days=2, use_cache=False)
            os.environ["VOICES_IN_SCAN"] = "0"   # read the cache we just wrote
            voices = scan_extras._voices()
        except Exception as e:
            import traceback
            print(f"[daily_intel] voices failed: {e!r}\n{traceback.format_exc(limit=4)}")
        # 3. rank + research top N
        ranked = rank(s_tal, voices, st)
        n = int(os.environ.get("DAILY_INTEL_MAX_RESEARCH", "2") or 2)
        picks = ranked[:n]
        head = [f"🧭 Daily intel ({today}) — Serenity: {s_state_n.get('new', 0)} new post(s)"
                + (f" ⚠ {s_state_n['errors']}" if s_state_n.get("errors") else "")
                + f" · Voices+Prediction list: {len((voices or {}).get('buy_list') or [])} name(s)."]
        if not picks:
            head.append("Nothing qualified for research today (no bullish Serenity mention or buy-list name that isn't already held / just researched).")
            telegram_bridge.send("intel", "\n".join(head + ["⚠ Analysis only — not financial advice."]))
            st.update(done=True, picks=[])
            _save(st)
            return st
        if os.environ.get("VOICES_RESEARCH", "0") != "1":
            # 2026-10-22 owner: no paid research/debate/PDF for Voice buys — register them as catalysts for the Morning Scan.
            import voices_watch
            for c in picks:
                voices_watch.register_signal(c["symbol"], "Serenity" if c.get("serenity") else "Voices+Prediction", " · ".join(c.get("why") or []))
            telegram_bridge.send("intel", "\n".join(head + ["Voice picks added to the Morning Scan as catalysts (no AI research run): "
                                                            + ", ".join(c["symbol"] for c in picks)]))
            st.update(done=True, picks=[c["symbol"] for c in picks])
            _save(st)
            return st
        head.append("Researching the strongest: " + "; ".join(f"{c['symbol']} ({' · '.join(c['why'])})" for c in picks) + " — a few minutes each…")
        telegram_bridge.send("intel", "\n".join(head))
        done = []
        for c in picks:
            try:
                r = _research(c["symbol"], c, s_state, s_tal)
                if r:
                    done.append(r)
                    st.setdefault("researched", {})[c["symbol"]] = {"date": today, "verdict": r.get("verdict")}
            except Exception as e:
                telegram_bridge.send("intel", f"⚠️ Research on {c['symbol']} failed: {e}")
        try:
            serenity_desk._save(s_state)
        except Exception:
            pass
        # 4. join today's scan + record for the scan PDF, then paper-trade what qualifies
        try:
            import voices_pick
            nv = [{"symbol": r["symbol"], "card": r["card"], "report": None, "header": {}} for r in done if r.get("card") and (r["card"] or {}).get("origin") == "NV+PM"]
            (Path(__file__).parent / "voices_picks.json").write_text(json.dumps({"date": today, "done": True, "picks": nv}, default=str))
            import scan_dedup
            cached = scan_dedup.get_cached("both", "US")
            if cached and nv:
                voices_pick._join_scan(cached, nv)
            import server
            server.paper_backfill_today()
        except Exception as e:
            print(f"[daily_intel] join/backfill failed: {e!r}")
        st.update(done=True, picks=[r["symbol"] for r in done])
        _save(st)
        return st


def _loop():
    time.sleep(30)
    while True:
        try:
            now = datetime.now()
            hh, mm = (os.environ.get("DAILY_INTEL_TIME", "13:00") + ":0").split(":")[:2]
            mins = now.hour * 60 + now.minute
            slot = int(hh) * 60 + int(mm)
            # catch-up only for a short window after the slot: a server restarted at night must NOT
            # fire the 13:00 research PDFs into Telegram at 21:50 (owner 2026-10-19)
            late_max = int(float(os.environ.get("DAILY_INTEL_CATCHUP_MIN", "120")))
            due = slot <= mins <= slot + late_max
            weekday_ok = now.weekday() < 5 or os.environ.get("DAILY_INTEL_WEEKENDS", "0") == "1"
            today = now.strftime("%Y-%m-%d")
            st0 = _load()
            if due and weekday_ok and st0.get("date") != today:
                run()
            elif mins > slot + late_max and st0.get("date") != today and not st0.get("skipped_" + today):
                st0["skipped_" + today] = True
                _save(st0)
                print(f"[daily_intel] {today}: 13:00 slot missed (server was off) — skipped, not sent late")
        except Exception as e:
            print(f"[daily_intel] loop error: {e!r}")
        time.sleep(60)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="daily-intel").start()
    print(f"[daily_intel] started — one Serenity + Voices/Prediction run per day at {os.environ.get('DAILY_INTEL_TIME', '13:00')}")
