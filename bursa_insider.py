"""bursa_insider.py — Bursa DIRECTOR BUYING lane (MY terminal only).  2026-10-21

Owner: "proceed with the i3investor Bursa lane". Source = klse.i3investor.com/web/insider/director/list (Bursa's own
director-dealing filings, re-published; robots.txt crawl-delay 5s → ONE page fetch per poll, every BURSA_INS_MIN=30 min).
The table is embedded in the page HTML as a JS array (no API, no login):
  [stock, ann date, director, change date, type, shares, price, direct%, indirect%, total%, link, "", /web/stock/holder/<code>, up/down, detail]

Rule (set BEFORE any result, not tuned):
  Acquired · price ≥ RM0.20 · value (shares × price) ≥ RM100k (BURSA_INS_MIN_RM) · announced ≤ 3 days ago ·
  price within ±15% of the last close (a real open-market purchase, not an ESOS/bonus/DRP allotment at a made-up price).
  Cluster = ≥2 different directors buying the same stock in 10 days (flagged, +context).
Honest state: the page only keeps ~100 rows (~2 weeks) → NO historical backtest is possible from this source. This lane is
UNTESTED: every event is logged with the price at detection and graded at 5 / 20 sessions vs the KLCI (record()), and a
small paper trade (RM BURSA_INS_RM 3,000, whole lots, −12% stop, 20 sessions) is opened so the dashboard shows it live.
Judge after ~30 graded events. Alert goes to the bursa bot (batched file). Paper only — never places an order.
BURSA_INSIDER=0 off · BURSA_INS_PAPER=0 alert/log only.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "bursa_insider_log.json"
SEEN = ROOT / "bursa_insider_seen.json"
SID = "bursains"
URL = "https://klse.i3investor.com/web/insider/director/list"
UA = "Mozilla/5.0 (XANTHUM personal research; contact: owner) AppleWebKit/537.36"
LOT = 100
_started = False

_ROW = re.compile(
    r'\[\\?"([^"\\]+)\\?",\\?"(\d\d-\w{3}-\d{4})\\?",\\?"([^"\\]*)\\?",\\?"(\d\d-\w{3}-\d{4})\\?",\\?"([A-Za-z ]+)\\?",'
    r'\\?"([\d,]+)\\?",\\?"([\d.]+)\\?",\\?"([\d.]+)\\?",\\?"([\d.]+)\\?",\\?"([\d.]+)\\?",\\?"[^"\\]*\\?",\\?"[^"\\]*\\?",'
    r'\\?"/web/stock/holder/(\w+)\\?"')


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _date(s: str):
    try:
        return datetime.strptime(s, "%d-%b-%Y").date()
    except Exception:
        return None


def fetch() -> list[dict]:
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "text/html"})
    html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    out, seen = [], set()
    for m in _ROW.finditer(html):
        name, ann, who, dt, typ, sh, px, d_pct, i_pct, t_pct, code = m.groups()
        key = (code, ann, who, dt, typ, sh, px)
        if key in seen:
            continue
        seen.add(key)
        try:
            shares, price = int(sh.replace(",", "")), float(px)
        except Exception:
            continue
        out.append({"name": name, "code": code, "ann": _date(ann), "date": _date(dt), "director": who.strip(),
                    "type": typ.strip(), "shares": shares, "price": price, "total_pct": float(t_pct),
                    "value_rm": round(shares * price)})
    return out


def _last_close(tks: list[str]) -> dict[str, float]:
    try:
        import bursa_paper
        return bursa_paper._live_prices(tks) or {}
    except Exception:
        return {}


def candidates(rows: list[dict] | None = None) -> list[dict]:
    rows = rows if rows is not None else fetch()
    today = datetime.now().date()
    min_rm = float(os.environ.get("BURSA_INS_MIN_RM", "100000"))
    max_age = int(os.environ.get("BURSA_INS_MAX_AGE_DAYS", "3"))
    buys = [r for r in rows if r["type"].lower() == "acquired" and r["price"] >= 0.20 and r["value_rm"] >= min_rm
            and r["ann"] and (today - r["ann"]).days <= max_age]
    if not buys:
        return []
    # cluster = different directors buying the same stock within 10 days (any size, from the whole feed)
    cl = {}
    for r in rows:
        if r["type"].lower() == "acquired" and r["date"] and (today - r["date"]).days <= 10:
            cl.setdefault(r["code"], set()).add(r["director"])
    px = _last_close([f"{r['code']}.KL" for r in buys if r["code"].isdigit()])
    out = []
    for r in buys:
        tk = f"{r['code']}.KL"
        last = px.get(tk)
        if not last:
            continue
        if abs(r["price"] / last - 1) > 0.15:          # allotment / non-market price
            continue
        r = dict(r, ticker=tk, last=round(float(last), 3), cluster=len(cl.get(r["code"], ())))
        out.append(r)
    # one entry per stock: the largest purchase, with the stock's total value
    best = {}
    for r in out:
        b = best.get(r["ticker"])
        if not b or r["value_rm"] > b["value_rm"]:
            best[r["ticker"]] = dict(r, total_value=0)
    for r in out:
        best[r["ticker"]]["total_value"] += r["value_rm"]
    return sorted(best.values(), key=lambda x: -x["total_value"])


def _sessions_after(tk: str, since):
    try:
        import yfinance as yf
        df = yf.download([tk, "^KLSE"], start=str(since - timedelta(days=3)), interval="1d", auto_adjust=True,
                         progress=False, group_by="ticker", threads=2)
        return df
    except Exception:
        return None


def grade() -> None:
    """5 / 20 sessions after detection (entry = first session OPEN after the day it was seen), minus KLCI."""
    log = _j(LOG, [])
    changed = False
    for e in log:
        if e.get("g20"):
            continue
        seen_d = datetime.fromisoformat(e["at"]).date()
        if (datetime.now().date() - seen_d).days < 8:
            continue
        df = _sessions_after(e["ticker"], seen_d)
        if df is None:
            continue
        try:
            o, c = df[e["ticker"]]["Open"].dropna(), df[e["ticker"]]["Close"].dropna()
            k, kc = None, df["^KLSE"]["Close"].dropna()
            after = o[o.index.date > seen_d]
            if len(after) < 6:
                continue
            ent, d0 = float(after.iloc[0]), after.index[0]
            for n, key in ((5, "g5"), (20, "g20")):
                cc = c[c.index >= d0]
                if len(cc) > n and key not in e:
                    r = float(cc.iloc[n] / ent - 1) * 100
                    kk = kc[kc.index >= d0]
                    m = float(kk.iloc[n] / kk.iloc[0] - 1) * 100 if len(kk) > n else 0.0
                    e[key] = {"ret": round(r, 2), "vs_klci": round(r - m, 2)}
                    changed = True
        except Exception:
            continue
    if changed:
        LOG.write_text(json.dumps(log[-600:], indent=1))


def record() -> dict:
    log = _j(LOG, [])
    out = {"events": len(log)}
    for key in ("g5", "g20"):
        v = [e[key]["vs_klci"] for e in log if e.get(key)]
        if v:
            import statistics as st
            sd = st.pstdev(v) if len(v) > 1 else 0
            out[key] = {"n": len(v), "avg_vs_klci": round(sum(v) / len(v), 2),
                        "win_pct": round(100 * sum(1 for x in v if x > 0) / len(v)),
                        "band95": round(1.96 * sd / max(1, len(v)) ** 0.5, 2)}
    out["verdict"] = "too young" if not out.get("g20") or out["g20"]["n"] < 30 else "judge now"
    return out


def run_once(send: bool = True) -> dict:
    import paper_trades
    seen = _j(SEEN, {})
    try:
        cands = candidates()
    except Exception as e:
        return {"error": repr(e)}
    new = [c for c in cands if f"{c['ticker']}|{c['ann']}" not in seen]
    log = _j(LOG, [])
    opened = []
    paper_on = os.environ.get("BURSA_INS_PAPER", "1") == "1"
    budget = float(os.environ.get("BURSA_INS_RM", "3000"))
    book = paper_trades._load()
    held = {t["ticker"] for t in book if t.get("status") == "open"}
    mine = [t for t in book if t.get("strategy_id") == SID and t.get("status") == "open"]
    for c in new:
        seen[f"{c['ticker']}|{c['ann']}"] = datetime.now().isoformat(timespec="minutes")
        why = (f"{c['director'].title()} bought {c['shares']:,} sh @ RM{c['price']:.3f} (RM{c['value_rm']:,.0f}, "
               f"holds {c['total_pct']:.2f}% after) · filed {c['ann']}")
        ev = {"at": datetime.now().isoformat(timespec="minutes"), "ticker": c["ticker"], "name": c["name"],
              "price_seen": c["last"], "value_rm": c["total_value"], "cluster": c["cluster"], "why": why}
        if paper_on and c["ticker"] not in held and len(mine) + len(opened) < int(os.environ.get("BURSA_INS_MAX_OPEN", "10")):
            lots = int(budget // (c["last"] * LOT))
            if lots >= 1:
                try:
                    t = paper_trades.add_trade(
                        c["ticker"], c["last"], lots * LOT, source=f"Bursa director buy · {c['director'].title()} RM{c['value_rm']:,.0f}",
                        direction="LONG", stop=round(c["last"] * 0.88, 3), strategy_id=SID,
                        extra={"hold_days": 28, "exit_rule": "−12% stop or 20 trading days (untested lane)"})
                    if t.get("id"):
                        ev["paper"] = t["id"]
                        opened.append(c["ticker"])
                except Exception as e:
                    print(f"[bursa_insider] paper failed {c['ticker']}: {e!r}")
        log.append(ev)
        try:
            import engine_log
            engine_log.log(c["ticker"], "Bursa director buy", "BUY (untested lane)", why)
        except Exception:
            pass
    SEEN.write_text(json.dumps(dict(list(seen.items())[-1500:]), indent=1))
    LOG.write_text(json.dumps(log[-600:], indent=1))
    if send and new:
        try:
            import telegram_bridge
            L = ["🕵 BURSA DIRECTOR BUYING — Bursa filings via i3investor (untested lane)"]
            for c in new[:8]:
                tag = f" · {c['cluster']} directors buying" if c["cluster"] >= 2 else ""
                L.append(f"{c['ticker']} {c['name']} · RM{c['total_value']:,.0f} bought by {c['director'].title()} @ RM{c['price']:.3f} "
                         f"(now ~RM{c['last']}){tag}")
            L.append("No backtest possible (source keeps ~2 weeks). Logged + graded vs KLCI at 5/20 days. Not advice.")
            telegram_bridge.send("bursa", "\n".join(L))
        except Exception as e:
            print(f"[bursa_insider] telegram: {e!r}")
    try:
        grade()
    except Exception as e:
        print(f"[bursa_insider] grade: {e!r}")
    return {"candidates": len(cands), "new": [c["ticker"] for c in new], "paper": opened}


def _loop():
    every = int(os.environ.get("BURSA_INS_MIN", "30")) * 60
    while True:
        try:
            now = datetime.now()
            if now.weekday() < 5 and 8 <= now.hour < 19:       # Bursa filings land in business hours
                print(f"[bursa_insider] {run_once()}")
        except Exception as e:
            print(f"[bursa_insider] run failed: {e!r}")
        time.sleep(every)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "MY" or os.environ.get("BURSA_INSIDER", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="bursa-insider").start()
    print("[bursa_insider] started — Bursa director-buying lane (i3investor), every 30 min on weekdays")


if __name__ == "__main__":
    rows = fetch()
    print(len(rows), "rows;", sum(1 for r in rows if r["type"].lower() == "acquired"), "acquired")
    for r in rows[:5]:
        print(r)
    print(json.dumps([{k: (str(v) if k in ("ann", "date") else v) for k, v in c.items()} for c in candidates(rows)], indent=1)[:2500])
