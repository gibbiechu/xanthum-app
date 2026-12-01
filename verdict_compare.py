"""
verdict_compare.py — does Claude's final verdict beat Qwen's? (forward test, started 2026-10-01)

Every time the Claude final-verdict step runs, we append {ticker, date, qwen_rating, claude_rating, price} to
verdict_compare.jsonl (append-only). report() grades each row N trading days later from real prices:
  Buy/Overweight = long, Sell/Underweight = short, Hold = no position.
It compares: hit rate and average directional return for Qwen vs Claude, and — the part that matters — the rows where they
DISAGREE (that is where Claude either adds value or doesn't). Needs ~50 graded rows to mean anything; the report says so.
Entries fill at the next open, 0.10% cost, graded at HOLD_DAYS (default 10) close.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).parent / "verdict_compare.jsonl"
HOLD_DAYS = int(os.environ.get("VERDICT_COMPARE_DAYS", "10"))
LONG = ("buy", "overweight")
SHORT = ("sell", "underweight")


def _side(r) -> int:
    r = str(r or "").lower()
    return 1 if r in LONG else -1 if r in SHORT else 0


def log(ticker, qwen_rating, claude_rating) -> None:
    if not ticker:
        return
    price = None
    try:
        from atlas_bridge import get_stock_data
        price = (get_stock_data(ticker) or {}).get("price")
    except Exception:
        pass
    with FILE.open("a") as f:
        f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), "date": datetime.now().strftime("%Y-%m-%d"),
                            "ticker": ticker, "qwen": qwen_rating, "claude": claude_rating, "price": price}) + "\n")


def _rows() -> list[dict]:
    try:
        return [json.loads(l) for l in FILE.read_text().splitlines() if l.strip()]
    except Exception:
        return []


def report() -> dict:
    import yfinance as yf
    rows = _rows()
    graded = []
    for r in rows:
        try:
            h = yf.Ticker(r["ticker"]).history(start=r["date"], period="2mo", auto_adjust=False)
            h = h[h.index.strftime("%Y-%m-%d") > r["date"]]       # next session onwards
            if len(h) < HOLD_DAYS + 1:
                continue
            entry = float(h["Open"].iloc[0])
            exit_ = float(h["Close"].iloc[HOLD_DAYS])
            raw = exit_ / entry - 1
            graded.append({**r, "raw_pct": round(100 * raw, 2)})
        except Exception:
            continue

    def stats(sel, key):
        pos = [(x, _side(x[key])) for x in sel if _side(x[key]) != 0]
        if not pos:
            return {"n": 0}
        rets = [s * x["raw_pct"] - 0.2 for x, s in pos]
        return {"n": len(pos), "hit_rate": round(100 * sum(1 for r in rets if r > 0) / len(pos), 1),
                "avg_return_pct": round(sum(rets) / len(rets), 2)}
    dis = [x for x in graded if _side(x["qwen"]) != _side(x["claude"])]
    out = {"logged": len(rows), "graded": len(graded), "hold_days": HOLD_DAYS,
           "qwen": stats(graded, "qwen"), "claude": stats(graded, "claude"),
           "disagreements": {"n": len(dis), "qwen": stats(dis, "qwen"), "claude": stats(dis, "claude")}}
    n = len(graded)
    out["verdict"] = ("Not enough graded rows yet — need ~50 before this means anything." if n < 50 else
                      "Claude adds value" if out["claude"].get("avg_return_pct", -9) > out["qwen"].get("avg_return_pct", 9) + 0.3 else
                      "No clear edge from Claude — Qwen alone is as good; consider turning Claude off.")
    return out


if __name__ == "__main__":
    print(json.dumps(report(), indent=1))
