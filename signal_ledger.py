"""
signal_ledger.py — tamper-proof track record (2026-09-29).

Every signal XANTHUM issues is appended to signal_ledger.jsonl the moment it
is made — ticker, direction, conviction, entry, stop, targets, time — and
each line carries a SHA-256 hash of its own content PLUS the previous line's
hash (a hash chain, the same idea a blockchain uses). Editing, deleting or
re-ordering any past signal breaks every hash after it, and verify() will
say exactly where. Losers stay in. Nothing is ever rewritten.

Honesty labels:
  "live"        — locked at the moment the signal was issued (from now on)
  "backfilled"  — imported from signals_log.md on 2026-09-29; the content is
                  the original log text, but it was only hash-locked on that
                  date, so it is shown separately and never mixed into the
                  headline live numbers.

performance() grades every signal the way the Strategy Lab backtests do:
fill at the NEXT session's open (no lookahead), stop wins if a bar touches
both stop and target, 20-trading-day max hold, and every result is compared
with simply holding the S&P 500 over the same days.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LEDGER = ROOT / "signal_ledger.jsonl"
PERF_CACHE = ROOT / "performance_cache.json"
MAX_HOLD = 20
GENESIS = "0" * 64


def _canon(d: dict) -> str:
    return json.dumps(d, sort_keys=True, separators=(",", ":"), default=str)


def _read() -> list[dict]:
    if not LEDGER.exists():
        return []
    out = []
    for line in LEDGER.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                out.append({"_corrupt": line[:80]})
    return out


def _append(rec: dict) -> dict:
    rows = _read()
    prev = rows[-1]["hash"] if rows and "hash" in rows[-1] else GENESIS
    body = {**rec, "seq": len(rows), "prev_hash": prev}
    body["hash"] = hashlib.sha256((prev + _canon({k: v for k, v in body.items() if k != "hash"})).encode()).hexdigest()
    with LEDGER.open("a") as f:
        f.write(_canon(body) + "\n")
    return body


def verify() -> dict:
    """Recomputes the whole chain. ok=False + the first broken line if anything
    was altered."""
    rows = _read()
    prev = GENESIS
    for i, r in enumerate(rows):
        if "_corrupt" in r or r.get("prev_hash") != prev:
            return {"ok": False, "entries": len(rows), "broken_at": i,
                    "reason": "unreadable line" if "_corrupt" in r else "chain link does not match the previous entry"}
        want = hashlib.sha256((prev + _canon({k: v for k, v in r.items() if k != "hash"})).encode()).hexdigest()
        if want != r.get("hash"):
            return {"ok": False, "entries": len(rows), "broken_at": i, "reason": "entry content was changed after it was locked"}
        prev = r["hash"]
    return {"ok": True, "entries": len(rows), "head": prev}


def record(card: dict, source: str = "morning_scan") -> dict | None:
    """Lock one issued signal. Called for every scan card (below-bar ones too,
    marked as such) and every Research verdict."""
    sig = card.get("signal")
    if sig not in ("LONG", "SHORT"):
        return None
    try:
        return _append({
            "kind": "live", "ts": datetime.now().isoformat(timespec="seconds"), "source": source,
            "ticker": card.get("ticker"), "signal": sig, "conviction": card.get("conviction"),
            "entry": card.get("price"), "stop": card.get("stop"), "target_1": card.get("target_1"),
            "target_2": card.get("target_2"), "below_bar": bool(card.get("below_bar")),
            "audit_blocked": bool((card.get("audit") or {}).get("blocked")),
        })
    except Exception as e:
        print(f"[signal_ledger] record failed: {e!r}")
        return None


def backfill_from_log() -> int:
    """One-time import of signals_log.md history, clearly labelled backfilled."""
    rows = _read()
    if any(r.get("kind") == "backfilled" for r in rows):
        return 0
    import scan_history
    n = 0
    num = lambda pat, t: (lambda m: float(m.group(1).replace(",", "")) if m else None)(re.search(pat, t))
    for e in sorted(scan_history._parse_all(), key=lambda x: x["ts"]):
        if e["signal"] not in ("LONG", "SHORT"):
            continue
        t = e["text"]
        _append({"kind": "backfilled", "ts": e["ts"], "source": "signals_log.md", "ticker": e["ticker"],
                 "signal": e["signal"], "conviction": e["conviction"],
                 "entry": num(r"ENTRY ZONE:\s*~?\$?([\d,.]+)", t), "stop": num(r"STOP:\s*\$?([\d,.]+)", t),
                 "target_1": num(r"T1\s*\$?([\d,.]+)", t), "target_2": num(r"T2\s*\$?([\d,.]+)", t),
                 "below_bar": e["below_bar"], "confirmed": e["confirmed"],
                 "text_sha256": hashlib.sha256(t.encode()).hexdigest()})
        n += 1
    return n


# ------------------------------------------------------------ grading ---

def _grade(sig: dict, bars, spx) -> dict | None:
    """Next-open fill, stop-first on ambiguous bars, 20-bar max hold."""
    entry_px, stop, tgt = sig.get("entry"), sig.get("stop"), sig.get("target_1")
    if not (entry_px and stop and tgt) or bars is None:
        return None
    long_ = sig["signal"] == "LONG"
    d0 = sig["ts"][:10]
    # 2026-10-10 fix: ts is Malaysia time. A 07:00 MYT card = 19:00 ET the PREVIOUS US day, so the next
    # US session is the same calendar date — comparing MYT dates skipped it and filled one session late.
    if not str(sig.get("ticker", "")).upper().endswith((".KL", ".HK")):
        try:
            from zoneinfo import ZoneInfo
            t0 = datetime.fromisoformat(sig["ts"][:19]).replace(tzinfo=ZoneInfo("Asia/Kuala_Lumpur"))
            d0 = t0.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
        except Exception:
            pass
    after = bars[bars.index.strftime("%Y-%m-%d") > d0]
    if after.empty:
        return {"status": "pending"}
    fill = float(after["Open"].iloc[0])
    if not fill or fill != fill:
        return None
    risk = abs(entry_px - stop)
    if risk <= 0:
        return None
    exit_px, reason, n = None, None, 0
    for i, (_, b) in enumerate(after.head(MAX_HOLD).iterrows()):
        n = i + 1
        hi, lo = float(b["High"]), float(b["Low"])
        hit_stop = lo <= stop if long_ else hi >= stop
        hit_tgt = hi >= tgt if long_ else lo <= tgt
        if hit_stop:
            exit_px, reason = (min(stop, float(b["Open"])) if long_ else max(stop, float(b["Open"]))), "stop"
            break
        if hit_tgt:
            exit_px, reason = tgt, "target"
            break
    status = "closed"
    if exit_px is None:
        exit_px = float(after["Close"].iloc[min(len(after), MAX_HOLD) - 1])
        reason = "time" if len(after) >= MAX_HOLD else "open"
        status = "closed" if len(after) >= MAX_HOLD else "open"
    s = 1 if long_ else -1
    r_mult = s * (exit_px - fill) / risk
    ret = s * (exit_px / fill - 1) * 100
    spx_ret = None
    try:
        sp = spx[spx.index.strftime("%Y-%m-%d") > d0].head(n)
        if len(sp):
            spx_ret = (float(sp["Close"].iloc[-1]) / float(sp["Open"].iloc[0]) - 1) * 100
    except Exception:
        pass
    return {"status": status, "reason": reason, "fill": round(fill, 4), "exit": round(exit_px, 4),
            "r": round(r_mult, 2), "ret_pct": round(ret, 2), "days": n,
            "spx_pct": round(spx_ret, 2) if spx_ret is not None else None}


def _stats(rows: list[dict]) -> dict:
    done = [r for r in rows if r["grade"] and r["grade"]["status"] == "closed"]
    if not done:
        return {"n": 0}
    rs = [r["grade"]["r"] for r in done]
    rets = [r["grade"]["ret_pct"] for r in done]
    spx = [r["grade"]["spx_pct"] for r in done if r["grade"].get("spx_pct") is not None]
    eq, peak, mdd = 0.0, 0.0, 0.0
    streak = worst = 0
    for x in rs:
        eq += x
        peak = max(peak, eq)
        mdd = min(mdd, eq - peak)
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    return {"n": len(done), "win_rate": round(100 * len(wins) / len(done), 1),
            "avg_r": round(sum(rs) / len(rs), 2), "total_r": round(sum(rs), 1),
            "avg_ret_pct": round(sum(rets) / len(rets), 2),
            "avg_win_r": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss_r": round(sum(losses) / len(losses), 2) if losses else None,
            "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) else None,
            "max_drawdown_r": round(mdd, 1), "worst_losing_streak": worst,
            "spx_avg_same_days_pct": round(sum(spx) / len(spx), 2) if spx else None,
            "beat_spx_pct": round(100 * sum(1 for r in done if r["grade"].get("spx_pct") is not None
                                            and r["grade"]["ret_pct"] > r["grade"]["spx_pct"]) / len(done), 1)}


ENGINE_V2_START = "2026-09-29"   # walk-forward tuned scan rules adopted (scan_tuning.json); everything earlier is engine v1


def _paper_block() -> dict:
    """Real paper-trade results, split at the engine v2 date. Closed trades only."""
    try:
        import paper_trades as pt
        rows = [t for t in pt.list_trades() if t["status"] == "closed" and t.get("exit_price") and t.get("entry_price")]

        def st(rs):
            if not rs:
                return {"n": 0}
            rets = [(-1 if t.get("direction") == "SHORT" else 1) * (t["exit_price"] - t["entry_price"]) / t["entry_price"] * 100 for t in rs]
            w = [x for x in rets if x > 0]
            l = [x for x in rets if x <= 0]
            return {"n": len(rs), "win_rate": round(len(w) / len(rs) * 100, 1), "avg_ret_pct": round(sum(rets) / len(rs), 2),
                    "avg_win_pct": round(sum(w) / len(w), 2) if w else 0, "avg_loss_pct": round(sum(l) / len(l), 2) if l else 0,
                    "profit_factor": round(sum(w) / abs(sum(l)), 2) if l and sum(l) else None}
        return {"all": st(rows), "v2": st([t for t in rows if (t.get("entry_date") or "")[:10] >= ENGINE_V2_START]),
                "v1": st([t for t in rows if (t.get("entry_date") or "")[:10] < ENGINE_V2_START]),
                "open": sum(1 for t in pt.list_trades() if t["status"] == "open")}
    except Exception:
        return {}


def performance(use_cache: bool = True) -> dict:
    if use_cache and PERF_CACHE.exists():
        try:
            c = json.loads(PERF_CACHE.read_text())
            if c.get("_v") == 2 and c.get("_mk", "") == __import__("market_cfg").MARKET and time.time() - c.get("_ts", 0) < 6 * 3600 and c.get("_entries") == len(_read()):
                return c
        except Exception:
            pass
    import market_cfg
    rows = [r for r in _read() if "_corrupt" not in r and market_cfg.ok(r.get("ticker"))]
    sigs = [r for r in rows if not r.get("below_bar") and not r.get("audit_blocked")]
    tks = sorted({r["ticker"] for r in sigs if r.get("ticker")})
    bars = {}
    try:
        import yfinance as yf
        start = min(r["ts"][:10] for r in sigs) if sigs else datetime.now().strftime("%Y-%m-%d")
        data = yf.download(tks + ["SPY"], start=start, progress=False, auto_adjust=False, group_by="ticker",
                           threads=8)
        for t in tks + ["SPY"]:
            try:
                df = data[t].dropna(subset=["Close"])
                df.index = df.index.tz_localize(None) if df.index.tz else df.index
                bars[t] = df
            except Exception:
                pass
    except Exception as e:
        print(f"[signal_ledger] price download failed: {e!r}")
    graded = []
    for r in sigs:
        g = _grade(r, bars.get(r["ticker"]), bars.get("SPY"))
        graded.append({**{k: r.get(k) for k in ("seq", "ts", "kind", "ticker", "signal", "conviction", "entry",
                                                  "stop", "target_1")}, "grade": g})
    live = [g for g in graded if g["kind"] == "live"]
    back = [g for g in graded if g["kind"] == "backfilled"]
    by_conv = {}
    for label, lo, hi in (("8-10", 8, 10), ("6-7", 6, 7), ("≤5", 0, 5)):
        by_conv[label] = _stats([g for g in graded if lo <= (g.get("conviction") or 0) <= hi])
    out = {"_v": 2, "_mk": __import__("market_cfg").MARKET, "_ts": time.time(), "_entries": len(_read()), "engine_v2_start": ENGINE_V2_START,
           "live_issued": len(live), "paper": _paper_block(),
            "generated": datetime.now().isoformat(timespec="minutes"),
           "chain": verify(), "live": _stats(live), "backfilled": _stats(back), "all": _stats(graded),
           "by_conviction": by_conv, "open": sum(1 for g in graded if g["grade"] and g["grade"]["status"] == "open"),
           "recent": sorted(graded, key=lambda g: g["ts"], reverse=True)[:80],
           "method": "Fill at next session open · stop wins if a bar touches both · 20-day max hold · "
                     "vs S&P 500 over the same days. Below-bar and audit-blocked signals are excluded."}
    try:
        PERF_CACHE.write_text(json.dumps(out, default=str))
    except Exception:
        pass
    return out


if __name__ == "__main__":
    print("backfilled", backfill_from_log())
    print(verify())
    p = performance(use_cache=False)
    for k in ("live", "backfilled", "all"):
        print(k, p[k])
    print(p["by_conviction"])
