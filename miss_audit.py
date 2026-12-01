"""
miss_audit.py — XANTHUM audits ITSELF every day: which big winners did we miss, and why? (2026-10-05)

Owner: "every time a stock flies, I'm the one who has to come and tell you." VST, CRDO, CBRS, NVDA/TSLA/SPCX were all
found by the owner first, and each was fixed one at a time afterwards. Now the system finds its own misses:

Every US trading day after the close (MISS_AUDIT_TIME, default 05:30 local = after the 16:00 ET close), it pulls the
day's biggest US gainers (Yahoo day_gainers + most_actives, market cap ≥ $1B, up ≥ MISS_MIN_PCT = 7%) and for each one
checks every XANTHUM lane:
  morning scan card · catalyst play · red-flag news · insider radar · footprint radar · Voices
Then it classifies the miss:
  ✅ CAUGHT (which lane, and when)
  ❌ NOT IN SCAN LIST            — never looked at
  ❌ SCANNED, SAID NO            — with the card's own reason (e.g. below 200-day)
  ❌ NEWS NOT FLAGGED            — the company's headline, so a missing news rule is visible
  ❌ NEW LISTING                 — too little price history
and sends one "🔍 DAILY MISS REPORT" Telegram (news bot) + logs it (miss_audit_log.json). The weekly roll-up shows which
gap costs the most, so fixes are driven by data, not by the owner spotting them. Every missed name is also added to the
next Morning Scans (catalyst watch) so it gets a proper look. MISS_AUDIT=0 off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "miss_audit_log.json"
STATE = ROOT / "miss_audit_state.json"
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def big_movers(min_pct: float | None = None, min_cap: float = 1e9) -> list[dict]:
    import yfinance as yf
    min_pct = float(os.environ.get("MISS_MIN_PCT", "7")) if min_pct is None else min_pct
    seen, out = set(), []
    for scr in ("day_gainers", "most_actives", "small_cap_gainers"):
        try:
            qs = (yf.screen(scr, count=100) or {}).get("quotes") or []
        except Exception:
            qs = []
        for q in qs:
            tk = q.get("symbol")
            if not tk or tk in seen or "." in tk or q.get("quoteType") != "EQUITY":
                continue
            seen.add(tk)
            chg = q.get("regularMarketChangePercent") or 0
            cap = q.get("marketCap") or 0
            if chg >= min_pct and cap >= min_cap:
                out.append({"ticker": tk, "name": q.get("shortName") or tk, "chg": round(chg, 1),
                            "price": q.get("regularMarketPrice"), "cap_b": round(cap / 1e9, 1),
                            "vol_x": round((q.get("regularMarketVolume") or 0) / max(1, q.get("averageDailyVolume3Month") or 1), 1)})
    return sorted(out, key=lambda x: -x["chg"])


def _scan_info() -> tuple[set, dict]:
    """(today's scan universe, {ticker: card}) from the scan cache + server log."""
    uni, cards = set(), {}
    try:
        d = json.loads((ROOT / "scan_dedup_cache.json").read_text())
        r = list(d.values())[-1]
        r = r.get("result", r)
        for c in (r.get("cards") or []) + (r.get("long_cards") or []) + (r.get("forming") or []):
            if isinstance(c, dict) and c.get("ticker"):
                cards[c["ticker"].upper()] = c
    except Exception:
        pass
    try:
        txt = (ROOT / "xanthum_server.log").read_text(errors="ignore")
        m = re.findall(r"Today's scan universe \(US\): \d+ tickers — \[(.*?)\]", txt)
        if m:
            uni = {t.strip(" '\"").upper() for t in m[-1].split(",")}
    except Exception:
        pass
    return uni, cards


def _lane_hits(tk: str, since: datetime) -> list[str]:
    hits = []
    for r in _j(ROOT / "catalyst_plays.json", []):
        if r.get("ticker") == tk and datetime.fromisoformat(r["at"]) >= since:
            hits.append(f"🎯 catalyst play {r['at'][5:16]} ({r.get('kind')})")
    for r in _j(ROOT / "early_radar_log.json", []):
        if r.get("ticker") == tk and datetime.fromisoformat(r["ts"]) >= since:
            hits.append(f"🔎 footprint radar {r['ts'][5:16]}")
    ir = _j(ROOT / "insider_radar_state.json", {})
    for k, at in (ir.get("alerted") or {}).items():
        if k.split("|")[0] == tk and datetime.fromisoformat(at) >= since:
            hits.append(f"🕵 insider buy {at[5:16]}")
    vw = _j(ROOT / "voices_watch_state.json", {})
    for r in vw.get("log", []) if isinstance(vw, dict) else []:
        if r.get("ticker") == tk and datetime.fromisoformat(r["at"][:19]) >= since:
            hits.append(f"📣 Voice buy ({r.get('person')}) {r['at'][5:16]}")
    return hits


def _headline(tk: str, name: str) -> str | None:
    try:
        import early_radar
        return early_radar.has_news(tk, 30)
    except Exception:
        return None


# 2026-10-20 miss study: 14 of 29 "NEWS NOT FLAGGED" headlines only DESCRIBED the move after it happened ("Shares Gap Up -
# Here's Why", "Stock Jumps 6.8% - Time to Buy?", "stock price, news, quote") — not news anyone could have acted on.
_RECAP = re.compile(r"\b(jumps?|jumped|gaps? up|soars?|soared|surges?|surged|rises?|rose|rall(?:y|ies|ied)|climbs?|spikes?|"
                    r"pops?|shares up|stock up|up \d|here'?s why|what happened|time to buy|stock price, news|quote and history|"
                    r"quote & history|best day|biggest moves|movers?|trending|why .* (?:is|are) (?:up|higher|rising))\b", re.I)
QUIET_VOL_X = float(os.environ.get("MISS_QUIET_VOLX", "1.5"))


def _next_day_hits(day: str) -> dict:
    """{ticker: what picked it up} from the Morning Scan + us_edge runs dated `day` (they run AFTER that day's 04:00 audit)."""
    out = {}
    try:
        d = json.loads((ROOT / "scan_dedup_cache.json").read_text())
        for k, v in d.items():
            if not str(k).startswith(day):
                continue
            r = v.get("result", v)
            for c in r.get("cards") or []:
                if c.get("signal") == "LONG" and c.get("ticker"):
                    setup = c.get("setup") or (re.search(r"This is an? ([A-Z][A-Z -]+?) LONG", c.get("reason") or "") or [None, None])[1]
                    out.setdefault(c["ticker"].upper(), f"next morning's scan LONG {c.get('conviction')}/10" + (f" ({setup.strip().lower()})" if setup else ""))
    except Exception:
        pass
    for run in _j(ROOT / "us_edge_log.json", []):
        if str(run.get("at", "")).startswith(day):
            for lane in ("power", "vrev", "small", "rsl", "shock", "dip"):
                for x in run.get(lane) or []:
                    t = x.get("ticker") if isinstance(x, dict) else x
                    if t:
                        out.setdefault(t.upper(), f"next morning's US-edge {lane} lane")
    return out


def audit(send: bool = True) -> dict:
    movers = big_movers()
    uni, cards = _scan_info()
    since = datetime.now() - timedelta(hours=72)     # 2026-10-07: was 30h — a play opened Oct 5 (VST) counted as a miss on Oct 6
    # 2026-10-20: credit the previous report's misses that the NEXT morning's scan / US-edge lanes picked up (the tested lanes
    # buy the day AFTER a shock by design — the 04:00 audit runs before them).
    log0 = _j(LOG, [])
    if log0:
        prev = log0[-1]
        nd = _next_day_hits(prev.get("date", ""))
        changed = False
        for r in prev.get("movers", []):
            if r.get("status") == "MISSED" and r["ticker"] in nd and not r.get("next_day"):
                r["next_day"] = nd[r["ticker"]]
                changed = True
        if changed:
            LOG.write_text(json.dumps(log0[-120:], indent=1, default=str))
    rows = []
    for m in movers[:int(os.environ.get("MISS_MAX", "15"))]:
        tk = m["ticker"]
        hits = _lane_hits(tk, since)
        try:
            import press_wire
            pw = press_wire.had(tk, since.isoformat(timespec="seconds"))
        except Exception:
            pw = None
        if pw and pw.get("flagged"):
            hits.append(f"📰 press wire {pw['at'][5:16]} ({', '.join(t for t in pw.get('tags', []))})")
        card = cards.get(tk)
        if card and card.get("signal") == "LONG":
            hits.insert(0, f"📊 morning scan LONG {card.get('conviction')}/10")
        if hits:
            m.update(status="CAUGHT", why="; ".join(hits))
        elif (m.get("vol_x") or 0) < QUIET_VOL_X:
            # a +7% day on normal volume = ordinary volatility in a $1–8B stock, not an event anyone could have flagged
            m.update(status="NOISE", category="QUIET MOVE", why=f"only {m.get('vol_x')}× normal volume — no event behind it")
        else:
            reason, cat = "", ""
            try:
                import yfinance as yf
                n_days = len(yf.Ticker(tk).history(period="1y"))
            except Exception:
                n_days = 999
            if n_days < 200:
                cat, reason = "NEW LISTING", f"only {n_days} days of history — 200-day rules can't judge it"
            elif card:
                cat = "SCANNED, SAID NO"
                reason = (card.get("reason") or card.get("below_bar_reason")
                          or (f"setting up, not a trade yet — {card['trigger']}" if card.get("trigger") else None)
                          or (f"{card.get('signal')} {card.get('conviction')}/10" if card.get("signal") else "no reason recorded"))
                reason = str(reason)[:160]
            elif tk not in uni:
                cat, reason = "NOT IN SCAN LIST", "never looked at by the morning scan"
            else:
                cat, reason = "SCANNED, SAID NO", "in the scan list, no card issued (chart rules said no trade)"
            hl = _headline(tk, m["name"])
            if pw:
                reason += f" | press wire had: “{pw['title'][:100]}” ({pw['source']}) — no buy rule matched"
                if cat == "NOT IN SCAN LIST":
                    cat = "WIRE NOT FLAGGED"
            elif hl and _RECAP.search(hl):
                reason += f" | only after-the-move headlines (“{hl[:80]}”) — no early news found"
                if cat == "NOT IN SCAN LIST":
                    cat = "NO EARLY NEWS"
            elif hl:
                reason += f" | news: “{hl[:110]}” — no news rule flagged it"
                if cat == "NOT IN SCAN LIST":
                    cat = "NEWS NOT FLAGGED"
            m.update(status="MISSED", category=cat, why=reason)
            try:
                import news_desk
                news_desk.add_catalyst(tk, f"Missed mover +{m['chg']}%: {hl or 'no headline'}", "", play=False)
            except Exception:
                pass
        rows.append(m)
    # 2026-10-20 owner: "the missed ones keep rising next time — they must be auto paper traded". Own UNTESTED lane
    # (strategy_id miss:next, category "Missed movers next day") so the live record answers it. Note: the 10-20 mid-cap test
    # found buying $1–8B stocks the day AFTER a big up day had no edge 2022→ — this lane exists to check that live.
    # Real misses only (not quiet moves), MISS_PAPER_USD $500, −20% disaster stop, time exit 20 sessions. The audit runs
    # after the close → paper_trades queues it and fills at the next live (pre-market/regular) price. MISS_PAPER=0 off.
    if send and os.environ.get("MISS_PAPER", "0") != "0":
        try:
            import paper_trades
            usd = float(os.environ.get("MISS_PAPER_USD", "500"))
            for r in rows:
                if r["status"] != "MISSED" or not r.get("price"):
                    continue
                px = float(r["price"])
                t = paper_trades.add_trade(r["ticker"], px, max(1, int(usd // px)), direction="LONG",
                                           source=f"Missed mover next day · +{r['chg']}% on {r['vol_x']}x vol · {r['category']}",
                                           stop=round(px * 0.80, 2), target_1=round(px * 1.15, 2), target_2=round(px * 1.30, 2),
                                           strategy_id="miss:next",
                                           extra={"hold_days": 28, "exit_rule": "time exit (20 sessions) · −20% disaster stop · T1 +15% / T2 +30% · untested lane"})
                r["paper"] = "queued/opened" if t else "skipped"
        except Exception as e:
            print(f"[miss_audit] paper lane: {e!r}")
    rec = {"date": datetime.now().strftime("%Y-%m-%d"), "movers": rows,
           "caught": sum(r["status"] == "CAUGHT" for r in rows), "missed": sum(r["status"] == "MISSED" for r in rows),
           "noise": sum(r["status"] == "NOISE" for r in rows)}
    log = _j(LOG, [])
    log.append(rec)
    LOG.write_text(json.dumps(log[-120:], indent=1, default=str))
    if send and rows:
        L = [f"🔍 DAILY MISS REPORT — {len(rows)} US stocks (≥$1B) up ≥{os.environ.get('MISS_MIN_PCT', '7')}% today: "
             f"caught {rec['caught']}, real misses {rec['missed']}, quiet moves {rec['noise']}"]
        for r in rows:
            if r["status"] == "CAUGHT":
                L.append(f"✅ ${r['ticker']} +{r['chg']}% — {r['why']}")
            elif r["status"] == "MISSED":
                L.append(f"❌ ${r['ticker']} +{r['chg']}% ({r['vol_x']}× vol) — {r['category']}: {r['why']}")
        quiet = [r for r in rows if r["status"] == "NOISE"]
        if quiet:
            L.append("Quiet moves (normal volume, no event — not counted): " + ", ".join(f"${r['ticker']} +{r['chg']}%" for r in quiet))
        if log0:
            nd = [r for r in log0[-1].get("movers", []) if r.get("next_day")]
            if nd:
                L.append("Yesterday's misses picked up the next morning: " + "; ".join(f"${r['ticker']} — {r['next_day']}" for r in nd))
        wk = weekly()
        if wk:
            L.append("Last 7 days, biggest gaps: " + ", ".join(f"{k} ×{v}" for k, v in wk))
        L.append("Tested 2026-10-20: buying $1–8B stocks AFTER a big up day (shock / power / V-reversal) had no edge 2022→ — "
                 "only early news (press wires, insider buys) can catch these. Not advice.")
        try:
            import telegram_bridge
            telegram_bridge.send("news", "\n".join(L))
        except Exception as e:
            print(f"[miss_audit] telegram: {e!r}")
    return rec


def weekly(days: int = 7) -> list[tuple[str, int]]:
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    cnt: dict[str, int] = {}
    for rec in _j(LOG, []):
        if rec["date"] >= cut:
            for r in rec["movers"]:
                if r["status"] == "MISSED":
                    cnt[r["category"]] = cnt.get(r["category"], 0) + 1
    return sorted(cnt.items(), key=lambda kv: -kv[1])


def _loop():
    time.sleep(240)
    while True:
        try:
            now = datetime.now()
            st = _j(STATE, {})
            day = now.strftime("%Y-%m-%d")
            # local time after the US close; Tue–Sat local = Mon–Fri US sessions for an Asia-based owner
            et = datetime.now(timezone.utc) - timedelta(hours=4)
            if et.weekday() < 5 and et.hour >= 16 and st.get("last") != et.strftime("%Y-%m-%d"):
                audit()
                st["last"] = et.strftime("%Y-%m-%d")
                STATE.write_text(json.dumps(st))
        except Exception as e:
            print(f"[miss_audit] {e!r}")
        time.sleep(900)


def start() -> None:
    global _started
    if _started or os.environ.get("MISS_AUDIT", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="miss-audit").start()
    print("[miss_audit] started — daily self-audit of big US winners XANTHUM missed (after the close)")
