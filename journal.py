#!/usr/bin/env python3
"""
ATLAS Trading Journal — logs, tracks, and reviews trades.

This system never executes trades. All buys/sells happen manually in MooMoo;
this only suggests, tracks, and logs.

Run directly for the interactive menu:
    python journal.py
Or import functions from run.py to drive it non-interactively.
"""
from __future__ import annotations

import json
import statistics
from datetime import datetime
from pathlib import Path

from atlas_bridge import get_stock_data

ROOT = Path(__file__).parent
TRADES_FILE = ROOT / "trades.json"

MENU = """
━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ATLAS TRADING JOURNAL
━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. Log a new trade
2. Check open positions
3. Close a trade
4. Add a note to a trade
5. Performance summary
6. Sync from MooMoo (read-only)
7. Exit
━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def load_trades() -> dict:
    if not TRADES_FILE.exists():
        return {"open_trades": [], "closed_trades": [], "last_updated": ""}
    try:
        return json.loads(TRADES_FILE.read_text())
    except Exception:
        return {"open_trades": [], "closed_trades": [], "last_updated": ""}


def save_trades(data: dict) -> None:
    data["last_updated"] = datetime.now().isoformat()
    TRADES_FILE.write_text(json.dumps(data, indent=2))


def next_trade_id(ticker: str, data: dict) -> str:
    today = datetime.now().strftime("%Y%m%d")
    existing = [
        t["id"] for t in data["open_trades"] + data["closed_trades"]
        if t["id"].startswith(f"{ticker}_{today}")
    ]
    return f"{ticker}_{today}_{len(existing) + 1:03d}"


# ---------------------------------------------------------------------------
# Option 1 — Log a new trade
# ---------------------------------------------------------------------------

def log_new_trade(prefill: dict | None = None, prompt_fn=input) -> dict:
    """prefill can carry thesis/conviction/risk_level/risk_reason/reddit_sentiment/
    news_summary auto-pulled from the latest signal card. Always asks for the
    trade mechanics (ticker, direction, entry, shares, stop, targets)."""
    prefill = prefill or {}
    data = load_trades()

    ticker = (prefill.get("ticker") or prompt_fn("Ticker: ")).upper().strip()
    direction = (prefill.get("direction") or prompt_fn("LONG or SHORT: ")).upper().strip()
    entry_price = float(prefill.get("entry_price") or prompt_fn("Entry price: "))
    shares = int(prefill.get("shares") or prompt_fn("Number of shares: "))
    stop = float(prefill.get("stop") or prompt_fn("Stop price: "))
    stop_reason = prefill.get("stop_reason") or prompt_fn("Stop reason: ")
    target_1 = float(prefill.get("target_1") or prompt_fn("Target 1: "))
    target_1_reason = prefill.get("target_1_reason") or prompt_fn("Target 1 reason: ")
    target_2 = float(prefill.get("target_2") or prompt_fn("Target 2: "))
    target_2_reason = prefill.get("target_2_reason") or prompt_fn("Target 2 reason: ")

    now = datetime.now()
    trade = {
        "id": next_trade_id(ticker, data),
        "ticker": ticker,
        "direction": direction,
        "entry_price": entry_price,
        "entry_date": now.strftime("%Y-%m-%d"),
        "entry_time": now.strftime("%H:%M"),
        "shares": shares,
        "cost_basis": round(entry_price * shares, 2),
        "stop": stop,
        "stop_reason": stop_reason,
        "target_1": target_1,
        "target_1_reason": target_1_reason,
        "target_2": target_2,
        "target_2_reason": target_2_reason,
        "risk_level": prefill.get("risk_level", "MEDIUM"),
        "risk_reason": prefill.get("risk_reason", ""),
        "thesis": prefill.get("thesis", ""),
        "conviction": prefill.get("conviction", 5),
        "reddit_sentiment": prefill.get("reddit_sentiment", "mixed"),
        "news_summary": prefill.get("news_summary", ""),
        "status": "open",
        "notes": [],
        "last_checked": now.isoformat(),
    }
    data["open_trades"].append(trade)
    save_trades(data)
    print(f"\n✅ Logged {trade['id']}: {direction} {ticker} @ ${entry_price} x{shares} shares "
          f"(cost basis ${trade['cost_basis']:,.2f})\n")
    return trade


# ---------------------------------------------------------------------------
# Option 2 — Check open positions
# ---------------------------------------------------------------------------

def _pct(current: float, ref: float) -> float:
    return round((current - ref) / ref * 100, 2)


def check_open_positions(data: dict | None = None, print_output: bool = True) -> list[dict]:
    data = data if data is not None else load_trades()
    summaries = []
    for trade in data["open_trades"]:
        info = get_stock_data(trade["ticker"])
        price = info.get("price")
        alerts = []
        line2 = line3 = line4 = ""
        pnl_dollar = pnl_pct = None

        if price is not None:
            direction_mult = 1 if trade["direction"] == "LONG" else -1
            pnl_dollar = round((price - trade["entry_price"]) * trade["shares"] * direction_mult, 2)
            pnl_pct = round(_pct(price, trade["entry_price"]) * direction_mult, 2)

            stop_dist = _pct(trade["stop"], price) * direction_mult * -1
            t1_dist = _pct(trade["target_1"], price) * direction_mult * -1
            t2_dist = _pct(trade["target_2"], price) * direction_mult * -1

            if (direction_mult == 1 and price <= trade["stop"]) or (direction_mult == -1 and price >= trade["stop"]):
                alerts.append("🔴 STOP HIT — exit now, you execute in MooMoo")
            elif abs(stop_dist) <= 2:
                alerts.append("🟡 STOP WARNING — within 2% of stop")

            if (direction_mult == 1 and price >= trade["target_2"]) or (direction_mult == -1 and price <= trade["target_2"]):
                alerts.append("🏆 T2 HIT — full target reached")
            elif (direction_mult == 1 and price >= trade["target_1"]) or (direction_mult == -1 and price <= trade["target_1"]):
                alerts.append("🟢 T1 HIT — consider taking half off")
            elif abs(t1_dist) <= 3:
                alerts.append("📌 NEAR T1")

            stop_flag = "✅ SAFE" if abs(stop_dist) > 2 else "🟡 CLOSE"
            t1_flag = "📌 CLOSE" if abs(t1_dist) <= 3 else ""

            line2 = f"Stop:  ${trade['stop']:.2f}  →  {stop_dist:+.1f}% away   {stop_flag}"
            line3 = f"T1:    ${trade['target_1']:.2f}  →  {t1_dist:+.1f}% away   {t1_flag}".rstrip()
            line4 = f"T2:    ${trade['target_2']:.2f}  →  {t2_dist:+.1f}% away"

        days_held = (datetime.now() - datetime.fromisoformat(trade["entry_date"])).days
        if days_held > 90 and pnl_pct is not None and abs(pnl_pct) < 5:
            alerts.append("💀 STALE — held >90 days, P&L under 5%")

        earn_flag = None
        try:
            from intel import earnings_flag
            earn_flag = earnings_flag(trade["ticker"])
        except Exception:
            pass
        if earn_flag:
            alerts.append(f"⚠️ {earn_flag.replace('⚠️ ', '')} — consider sizing down")

        trade["last_checked"] = datetime.now().isoformat()

        if print_output:
            print("━" * 44)
            price_str = f"${price:,.2f}" if price is not None else "N/A (data unavailable)"
            print(f"{trade['ticker']} | {trade['direction']} | Entry ${trade['entry_price']:.2f} | Now {price_str}")
            if pnl_dollar is not None:
                print(f"P&L: {'+' if pnl_dollar >= 0 else ''}${pnl_dollar:,.2f} ({'+' if pnl_pct >= 0 else ''}{pnl_pct}%) | Risk: {trade['risk_level']}")
            if line2:
                print(line2)
            if line3:
                print(line3)
            if line4:
                print(line4)
            print(f"Held: {days_held} days | Conviction: {trade['conviction']}")
            for a in alerts:
                print(a)
            print("━" * 44)

        summaries.append({"trade": trade, "price": price, "pnl_dollar": pnl_dollar, "pnl_pct": pnl_pct, "alerts": alerts})

    if data is not None:
        save_trades(data)
    return summaries


# ---------------------------------------------------------------------------
# Option 3 — Close a trade
# ---------------------------------------------------------------------------

def close_trade(ticker_or_id: str, exit_price: float, reason: str, data: dict | None = None) -> dict | None:
    data = data if data is not None else load_trades()
    match = None
    for t in data["open_trades"]:
        if t["ticker"] == ticker_or_id.upper() or t["id"] == ticker_or_id:
            match = t
            break
    if not match:
        print(f"No open trade found for {ticker_or_id}")
        return None

    direction_mult = 1 if match["direction"] == "LONG" else -1
    pnl_dollar = round((exit_price - match["entry_price"]) * match["shares"] * direction_mult, 2)
    pnl_pct = round(_pct(exit_price, match["entry_price"]) * direction_mult, 2)
    risk_per_share = abs(match["entry_price"] - match["stop"])
    reward_per_share = abs(exit_price - match["entry_price"])
    rr_achieved = round(reward_per_share / risk_per_share, 2) if risk_per_share else None
    days_held = (datetime.now() - datetime.fromisoformat(match["entry_date"])).days

    match.update({
        "status": "closed",
        "exit_price": exit_price,
        "exit_date": datetime.now().strftime("%Y-%m-%d"),
        "exit_reason": reason,
        "pnl_dollar": pnl_dollar,
        "pnl_pct": pnl_pct,
        "rr_achieved": rr_achieved,
        "days_held": days_held,
    })
    data["open_trades"] = [t for t in data["open_trades"] if t["id"] != match["id"]]
    data["closed_trades"].append(match)
    save_trades(data)

    print("\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    print(f"CLOSED: {match['ticker']} {match['direction']}")
    print(f"Entry ${match['entry_price']:.2f} → Exit ${exit_price:.2f}")
    print(f"P&L: {'+' if pnl_dollar >= 0 else ''}${pnl_dollar:,.2f} ({'+' if pnl_pct >= 0 else ''}{pnl_pct}%)")
    print(f"R:R achieved: {rr_achieved}   Days held: {days_held}")
    print(f"Reason: {reason}")
    print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n")
    return match


# ---------------------------------------------------------------------------
# Option 4 — Add a note
# ---------------------------------------------------------------------------

def add_note(ticker_or_id: str, note: str, data: dict | None = None) -> bool:
    data = data if data is not None else load_trades()
    for t in data["open_trades"] + data["closed_trades"]:
        if t["ticker"] == ticker_or_id.upper() or t["id"] == ticker_or_id:
            t.setdefault("notes", []).append({"timestamp": datetime.now().isoformat(), "text": note})
            save_trades(data)
            print(f"📝 Note added to {t['id']}")
            return True
    print(f"No trade found for {ticker_or_id}")
    return False


# ---------------------------------------------------------------------------
# Option 5 — Performance summary
# ---------------------------------------------------------------------------

def performance_summary(data: dict | None = None, print_output: bool = True) -> dict:
    data = data if data is not None else load_trades()
    closed = data["closed_trades"]
    result = {
        "total_closed": len(closed),
        "win_rate": None,
        "wins": 0,
        "losses": 0,
        "avg_winner_pct": None,
        "avg_loser_pct": None,
        "avg_rr": None,
        "best_trade": None,
        "worst_trade": None,
        "avg_hold_days": None,
        "by_month": {},
    }

    if not closed:
        if print_output:
            print("\nNo closed trades yet.\n")
        return result

    wins = [t for t in closed if t.get("pnl_dollar", 0) > 0]
    losses = [t for t in closed if t.get("pnl_dollar", 0) <= 0]
    result["wins"], result["losses"] = len(wins), len(losses)
    result["win_rate"] = round(len(wins) / len(closed) * 100)
    result["avg_winner_pct"] = round(statistics.mean([t["pnl_pct"] for t in wins]), 1) if wins else None
    result["avg_loser_pct"] = round(statistics.mean([t["pnl_pct"] for t in losses]), 1) if losses else None
    rrs = [t["rr_achieved"] for t in closed if t.get("rr_achieved") is not None]
    result["avg_rr"] = round(statistics.mean(rrs), 1) if rrs else None
    best = max(closed, key=lambda t: t.get("pnl_pct", 0))
    worst = min(closed, key=lambda t: t.get("pnl_pct", 0))
    result["best_trade"] = (best["ticker"], best.get("pnl_pct"))
    result["worst_trade"] = (worst["ticker"], worst.get("pnl_pct"))
    result["avg_hold_days"] = round(statistics.mean([t.get("days_held", 0) for t in closed]), 1)

    by_month: dict[str, list] = {}
    for t in closed:
        month = t["exit_date"][:7]
        by_month.setdefault(month, []).append(t)
    for month, trades in sorted(by_month.items(), reverse=True):
        wins_m = [t for t in trades if t.get("pnl_dollar", 0) > 0]
        total_pct = sum(t.get("pnl_pct", 0) for t in trades)
        result["by_month"][month] = {
            "return_pct": round(total_pct, 1),
            "trades": len(trades),
            "win_rate": round(len(wins_m) / len(trades) * 100) if trades else 0,
        }

    if print_output:
        print("\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        print("ATLAS PERFORMANCE SUMMARY")
        print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        print(f"Total closed trades:    {result['total_closed']}")
        print(f"Win rate:               {result['win_rate']}%  ({result['wins']}W / {result['losses']}L)")
        print(f"Avg winner:             {'+' if result['avg_winner_pct'] else ''}{result['avg_winner_pct']}%")
        print(f"Avg loser:              {result['avg_loser_pct']}%")
        print(f"Avg R:R achieved:       {result['avg_rr']}")
        print(f"Best trade:             {result['best_trade'][0]}  {'+' if result['best_trade'][1] and result['best_trade'][1] > 0 else ''}{result['best_trade'][1]}%")
        print(f"Worst trade:            {result['worst_trade'][0]}  {result['worst_trade'][1]}%")
        print(f"Avg hold time:          {result['avg_hold_days']} days")
        print("\nBy month:")
        for month, m in result["by_month"].items():
            sign = "+" if m["return_pct"] >= 0 else ""
            print(f"{month}:   {sign}{m['return_pct']}%  |  {m['trades']} trades  |  {m['win_rate']}% win")
        print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n")

    return result


# ---------------------------------------------------------------------------
# Option 6 — Sync from MooMoo (read-only)
# ---------------------------------------------------------------------------

def sync_from_moomoo(data: dict | None = None, print_output: bool = True) -> list[dict]:
    """Pulls your REAL current MooMoo holdings and journals any that aren't
    already tracked as open trades — so the log matches what you actually
    hold instead of relying on manual entry. Never places, closes, or
    modifies any order; it only reads and records. Returns the list of newly
    added trade entries (empty if MooMoo isn't connected or nothing's new)."""
    try:
        from moomoo_bridge import moomoo_available, get_positions
    except Exception:
        if print_output:
            print("moomoo_bridge not available (moomoo-api not installed?).")
        return []

    if not moomoo_available():
        if print_output:
            print("MooMoo not connected — start OpenD, log in, and set MOOMOO_* in .env.")
        return []

    live_positions = get_positions()
    data = data if data is not None else load_trades()
    known_tickers = {t["ticker"] for t in data["open_trades"]}
    added = []

    for pos in live_positions:
        if pos["ticker"] in known_tickers or pos["qty"] == 0:
            continue
        now = datetime.now()
        trade = {
            "id": next_trade_id(pos["ticker"], data),
            "ticker": pos["ticker"],
            "direction": pos["direction"],
            "entry_price": pos["cost_price"],
            "entry_date": now.strftime("%Y-%m-%d"),
            "entry_time": now.strftime("%H:%M"),
            "shares": abs(pos["qty"]),
            "cost_basis": round(pos["cost_price"] * abs(pos["qty"]), 2),
            "stop": None,
            "stop_reason": "Synced from MooMoo — set a stop manually (add_note or edit trades.json).",
            "target_1": None,
            "target_1_reason": "",
            "target_2": None,
            "target_2_reason": "",
            "risk_level": "UNKNOWN",
            "risk_reason": "Imported from live account, not from an ATLAS signal card.",
            "thesis": "",
            "conviction": None,
            "reddit_sentiment": "n/a",
            "news_summary": "",
            "status": "open",
            "notes": [{"timestamp": now.isoformat(), "text": "Auto-synced from MooMoo (read-only)."}],
            "last_checked": now.isoformat(),
            "source": "moomoo_sync",
        }
        data["open_trades"].append(trade)
        added.append(trade)

    if added:
        save_trades(data)

    if print_output:
        if added:
            print(f"\n✅ Synced {len(added)} position(s) from MooMoo into the journal:")
            for t in added:
                print(f"  {t['ticker']}  {t['direction']}  {t['shares']}sh @ ${t['entry_price']:.2f} "
                      "(no stop/targets set — this wasn't an ATLAS signal, add them manually)")
        else:
            print("\nNo new MooMoo positions to sync (already tracked, or none held).")
    return added


# ---------------------------------------------------------------------------
# Interactive menu
# ---------------------------------------------------------------------------

def main() -> None:
    while True:
        print(MENU)
        choice = input("Choice: ").strip()

        if choice == "1":
            log_new_trade()
        elif choice == "2":
            check_open_positions()
            action = input("Action? [ticker] to close / NOTE [ticker] to add note / ENTER to exit: ").strip()
            if action.upper().startswith("NOTE "):
                tk = action.split(" ", 1)[1]
                note = input("Note: ")
                add_note(tk, note)
            elif action:
                exit_price = float(input(f"Exit price for {action}: "))
                reason = input("Reason: ")
                close_trade(action, exit_price, reason)
        elif choice == "3":
            ticker = input("Ticker or trade ID to close: ").strip()
            exit_price = float(input("Exit price: "))
            reason = input("Reason: ")
            close_trade(ticker, exit_price, reason)
        elif choice == "4":
            ticker = input("Ticker or trade ID: ").strip()
            note = input("Note: ")
            add_note(ticker, note)
        elif choice == "5":
            performance_summary()
        elif choice == "6":
            sync_from_moomoo()
        elif choice == "7":
            print("Goodbye.")
            break
        else:
            print("Invalid choice, pick 1-7.")


if __name__ == "__main__":
    main()
