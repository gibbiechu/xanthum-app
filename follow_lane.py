"""follow_lane.py — paper-trade the 3 best "insider / followed buys" of the day (2026-10-21, owner request).

Source = the same list as the second Morning Scan file (tg_file.build_follow): insider Form 4 / 13D buys + buy calls from
people you follow + the Voices/Prediction buy list. Ranking: insider AND followed > insider > followed; ties by number of
people. Only the TOP 3 get a $FOLLOW_USD (500) paper buy, market cap >= $300M, levels from voices_watch._levels
(stop max(-10%, 2.5xATR), T1 2R, T2 4R), time exit FOLLOW_HOLD_DAYS (28 calendar ~ 20 sessions).
Own category ("follow", strategy_id follow:top3) so the record is judged alone: if it proves bad, switch it off with
FOLLOW_LANE=0 (record() prints win rate / avg return). No Telegram message for paper trades. Untested lane."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

LOG = Path(__file__).parent / "follow_lane_log.json"


def _rank(result: dict) -> list[dict]:
    names: dict[str, dict] = {}

    def slot(tk):
        return names.setdefault(str(tk).upper().replace("$", ""), {"insider": False, "people": []})

    for x in result.get("insider_buys") or []:
        if x.get("ticker"):
            slot(x["ticker"])["insider"] = True
    vo = result.get("voices") or {}
    for cl in vo.get("buy_calls") or []:
        avoid = set(re.findall(r"[A-Z]{1,5}", " ".join(re.findall(
            r"avoid(?:ing)?\s+((?:[A-Z]{1,5}(?:,\s*|\s+and\s+|\b))+)", cl.get("why") or ""))))
        for tk in cl.get("tickers") or []:
            if str(tk).upper() in avoid:
                continue
            s = slot(tk)
            if cl.get("person") and cl["person"] not in s["people"]:
                s["people"].append(cl["person"])
    for b in vo.get("buy_list") or []:
        if b.get("symbol"):
            s = slot(b["symbol"])
            for p in b.get("people") or []:
                if p not in s["people"]:
                    s["people"].append(p)
    rows = [{"ticker": k, **v} for k, v in names.items()]
    rows.sort(key=lambda r: -(2 * bool(r["insider"] and r["people"]) + bool(r["insider"]) + bool(r["people"]) + 0.1 * len(r["people"])))
    return rows


def run(result: dict, top: int = 3) -> list[str]:
    if os.environ.get("FOLLOW_LANE", "1") == "0":
        return []
    out = []
    try:
        import paper_trades
        import voices_watch
    except Exception:
        return []
    usd = float(os.environ.get("FOLLOW_USD", "500"))
    for r in _rank(result):
        if len(out) >= top:
            break
        tk = r["ticker"]
        if tk.endswith(".KL") or tk.endswith(".HK"):
            continue
        try:
            import insider_radar
            cap = insider_radar._mcap(tk)
        except Exception:
            cap = None
        if not cap or cap < 300e6:
            continue
        lv = voices_watch._levels(tk)
        if not lv or not lv.get("price"):
            continue
        px = float(lv["price"])
        why = ("insider buying + followed" if r["insider"] and r["people"] else "insider buying" if r["insider"]
               else "called by " + ", ".join(r["people"][:2]))
        t = paper_trades.add_trade(tk, px, max(1, int(usd // px)), direction="LONG",
                                   source=f"Insider/followed top 3 · {why}", stop=lv["stop"], target_1=lv["t1"],
                                   target_2=lv["t2"], strategy_id="follow:top3",
                                   extra={"hold_days": int(os.environ.get("FOLLOW_HOLD_DAYS", "28")),
                                          "exit_rule": "T1/T2 or stop, else time exit (20 sessions) · follow lane (untested)"})
        status = "queued" if t.get("pending") else ("opened" if t.get("id") else str(t.get("error") or "skipped"))
        out.append(f"{tk}:{status}")
    try:
        log = json.loads(LOG.read_text()) if LOG.exists() else []
    except Exception:
        log = []
    log.append({"at": datetime.now().isoformat(timespec="seconds"), "picked": out})
    LOG.write_text(json.dumps(log[-500:], indent=1))
    return out


def record() -> dict:
    """Closed follow:top3 trades: n, win rate, avg return %."""
    try:
        import paper_trades
        ts = [t for t in paper_trades._load() if str(t.get("strategy_id") or "").startswith("follow:")
              and t.get("status") == "closed"]
    except Exception:
        return {"n": 0}
    rets = [float(t.get("pnl_pct") or 0) for t in ts]
    return {"n": len(ts), "win_rate": round(100 * sum(r > 0 for r in rets) / len(rets), 1) if rets else None,
            "avg_pct": round(sum(rets) / len(rets), 2) if rets else None}
