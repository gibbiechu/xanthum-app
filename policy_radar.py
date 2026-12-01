"""
policy_radar.py — TRUMP / WHITE HOUSE / DEAL RADAR → "who benefits, and has it moved yet?" (2026-10-09)

Owner: "keep track of everything Trump says and any deals, predict the stocks that WILL fly — not after it rose."

Every POLICY_RADAR_MIN (5) minutes, US terminal:
  1. Reads Google News for Trump / Truth Social posts, executive orders, tariffs, government stakes / loans / contracts,
     big corporate & government deals (separate feeds from news_desk, faster cycle).
  2. One LLM call per batch of NEW headlines maps each to the listed US companies it most directly helps or hurts
     (1st order = named / directly paid; 2nd order = suppliers, peers, the theme) — small/mid caps where the news is
     big relative to their size are preferred, because that's where the move is.
  3. Every ticker is VERIFIED against Moomoo (no snapshot → dropped, kills invented tickers) and checked for how much it
     has ALREADY moved today (last vs previous close, incl. pre/after-hours).
  4. "🏛 POLICY RADAR" Telegram (news bot): the headline, then NOT-YET-MOVED beneficiaries first (< POLICY_MOVED_PCT 4%),
     already-moved ones listed as LATE so you don't chase. Names are added to the next Morning Scans (catalyst_watch).
  5. Every call is logged (policy_radar_log.json) with the price at the alert and graded after 1 and 5 days vs SPY;
     the live hit-rate is printed in each alert. Alert only — no paper trades until the record says it works.

Honest limit: this reads PUBLIC headlines minutes after they appear. It is faster than waiting for the stock to move,
but it cannot know a deal before it is announced. POLICY_RADAR=0 off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "policy_radar_state.json"
LOG = ROOT / "policy_radar_log.json"
_started = False


def _gn(q: str) -> str:
    import news_desk
    return news_desk._gn(q)


FEEDS = [
    ("Trump posts", "(Trump \"Truth Social\" OR \"Trump says\" OR \"Trump announces\" OR \"Trump posts\") when:1d"),
    ("White House", "(\"executive order\" OR \"White House\" OR \"Trump administration\") (stock OR shares OR company OR industry) when:1d"),
    ("Tariffs/trade", "(tariff OR \"trade deal\" OR sanctions OR \"export controls\" OR \"chip ban\") (stocks OR shares) when:1d"),
    ("Gov money", "(\"equity stake\" OR \"government stake\" OR \"DOE loan\" OR \"Pentagon contract\" OR \"CHIPS Act\" OR "
                  "\"Defense Department\" OR \"awarded contract\") when:1d"),
    ("Big deals", "(\"agrees to buy\" OR \"to acquire\" OR \"strategic partnership\" OR \"multi-year agreement\" OR "
                  "\"supply agreement\" OR \"billion deal\") stock when:1d"),
]

SYSTEM = """You are a sell-side event analyst. For each numbered headline decide whether it is a NEW, market-moving
event for specific US-listed stocks (policy, Trump statement, tariff, government money, contract, deal, approval).
Return ONLY JSON: {"events":[{"i":<headline number>,"event":"<6-12 words>","tickers":[{"t":"<US ticker>",
"dir":"UP"|"DOWN","order":1|2,"why":"<max 14 words: the mechanism>"}]}]}
Rules: skip opinion pieces, recaps, 'stocks to watch' lists, old news, and anything already fully explained as a
price move ("X jumps after..."). Max 5 tickers per event. Prefer companies where the news is LARGE relative to their
size (small/mid caps, pure plays) over mega-caps that won't move. order 1 = directly named/paid; order 2 = supplier,
competitor or same theme that the market usually re-rates next. Only real tickers you are sure of. If nothing, {"events":[]}."""


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _w(p: Path, d) -> None:
    try:
        p.write_text(json.dumps(d, indent=1, default=str))
    except Exception:
        pass


def _snap(tickers: list[str]) -> dict:
    out = {}
    try:
        import moomoo_data
        import moomoo_feed
        for r in moomoo_data.snapshot_many(tickers) or []:
            tk = str(r.get("code") or "").split(".", 1)[-1].upper()
            px, ses = moomoo_feed.best_price(r)
            prev = float(r.get("prev_close_price") or 0)
            if px and prev:
                out[tk] = {"price": float(px), "chg": round((float(px) / prev - 1) * 100, 2), "session": ses,
                           "cap_b": round(float(r.get("total_market_val") or 0) / 1e9, 1)}
    except Exception as e:
        print(f"[policy_radar] snapshot: {e!r}")
    return out


def _llm(heads: list[dict]) -> list[dict]:
    import llm_util
    q = "\n".join(f"{i + 1}. {h['title']} ({h['source']})" for i, h in enumerate(heads))
    txt, _ = llm_util.complete(SYSTEM, "Map these headlines.", q, lang="en", max_tokens=1500, timeout=60,
                               data_label="HEADLINES")
    if not txt:
        return []
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        return json.loads(m.group(0)).get("events", []) if m else []
    except Exception:
        return []


def record() -> dict:
    rows = [r for r in _j(LOG, []) if r.get("ret5") is not None]
    if not rows:
        return {"n": 0}
    ex = [r["ret5"] - (r.get("spy5") or 0) for r in rows]
    return {"n": len(rows), "win": round(100 * sum(r["ret5"] > 0 for r in rows) / len(rows)),
            "avg": round(sum(r["ret5"] for r in rows) / len(rows), 2), "vs_spy": round(sum(ex) / len(ex), 2)}


def grade() -> int:
    rows = _j(LOG, [])
    todo = [r for r in rows if r.get("ret5") is None and r.get("price")
            and datetime.now() - datetime.fromisoformat(r["at"]) >= timedelta(days=7)]
    if not todo:
        return 0
    try:
        import yfinance as yf
        tks = sorted({r["ticker"] for r in todo} | {"SPY"})
        df = yf.download(tks, period="3mo", interval="1d", auto_adjust=True, progress=False, threads=8)["Close"]
    except Exception as e:
        print(f"[policy_radar] grade: {e!r}")
        return 0
    n = 0
    for r in todo:
        try:
            d0 = datetime.fromisoformat(r["at"]).date()
            s = df[r["ticker"]].dropna()
            spy = df["SPY"].dropna()
            after = s[s.index.date > d0]
            sa = spy[spy.index.date > d0]
            if len(after) < 5:
                continue
            r["ret1"] = round((float(after.iloc[0]) / r["price"] - 1) * 100, 2)
            r["ret5"] = round((float(after.iloc[4]) / r["price"] - 1) * 100, 2)
            sp0 = float(spy[spy.index.date <= d0].iloc[-1])
            r["spy5"] = round((float(sa.iloc[4]) / sp0 - 1) * 100, 2)
            if r.get("dir") == "DOWN":
                r["ret1"], r["ret5"], r["spy5"] = -r["ret1"], -r["ret5"], -r["spy5"]
            n += 1
        except Exception:
            continue
    _w(LOG, rows)
    return n


def scan_once(send: bool = True) -> list[dict]:
    import news_desk
    st = _j(STATE, {"seen": {}})
    first = not st["seen"]
    heads = []
    for name, q in FEEDS:
        for it in news_desk._fetch("GNews " + name, _gn(q), 2, "news")[:25]:
            key = re.sub(r"\W+", " ", it["title"].lower()).strip()[:90]
            if key in st["seen"]:
                continue
            st["seen"][key] = it["ts"]
            try:
                age = datetime.now().astimezone() - datetime.fromisoformat(it["ts"])
            except Exception:
                age = timedelta(0)
            if age <= timedelta(hours=6):
                heads.append(it)
    cut = (datetime.now() - timedelta(days=4)).isoformat()
    st["seen"] = {k: v for k, v in st["seen"].items() if str(v) >= cut[:10]}
    _w(STATE, st)
    if first or not heads:
        return []            # first run only learns what is already out there (no flood)
    events = []
    for i in range(0, len(heads), 15):
        batch = heads[i:i + 15]
        for ev in _llm(batch):
            try:
                ev["head"] = batch[int(ev["i"]) - 1]
                events.append(ev)
            except Exception:
                continue
    out = []
    log = _j(LOG, [])
    recent = {(r["ticker"], r.get("dir")) for r in log
              if datetime.now() - datetime.fromisoformat(r["at"]) < timedelta(days=2)}
    moved_pct = float(os.environ.get("POLICY_MOVED_PCT", "4"))
    for ev in events:
        tks = [x for x in ev.get("tickers", []) if re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", str(x.get("t", "")).upper())][:5]
        snap = _snap([x["t"].upper() for x in tks])
        fresh, late = [], []
        for x in tks:
            tk = x["t"].upper()
            s = snap.get(tk)
            if not s or (tk, x.get("dir")) in recent:
                continue          # not a real Moomoo ticker (invented) or already alerted
            ch = s["chg"] if x.get("dir") != "DOWN" else -s["chg"]
            row = {**x, "t": tk, **s}
            (late if ch >= moved_pct else fresh).append(row)
        if not fresh and not late:
            continue
        h = ev["head"]
        # 2026-10-14 owner: too many messages. Only events with a stock that has NOT moved yet are sent, max POLICY_MAX_PER_DAY a day;
        # everything is still logged + graded so the record keeps building.
        _day = datetime.now().strftime("%Y%m%d")
        _st = globals().setdefault("_CAP", {"d": _day, "n": 0})
        if _st.get("d") != _day:
            _st["d"], _st["n"] = _day, 0
        quiet = (not fresh) or _st["n"] >= int(os.environ.get("POLICY_MAX_PER_DAY", "3"))
        if not quiet:
            _st["n"] += 1
        rec = record()
        lines = [f"🏛 POLICY RADAR — {ev.get('event', '')}", f"📰 {h['title']} ({h['source']})"]
        if fresh:
            lines.append("NOT MOVED YET — look now:")
            for r in fresh:
                cap = f" · ${r['cap_b']}B" if r.get("cap_b") else ""
                lines.append(f"{'🟢' if r.get('dir') != 'DOWN' else '🔴'} ${r['t']} {r.get('dir')} "
                             f"({'direct' if r.get('order') == 1 else '2nd-order'}) · ${r['price']:,.2f} "
                             f"{r['chg']:+.1f}% today{(' ' + r['session']) if r.get('session') not in (None, 'regular') else ''}"
                             f"{cap} — {r.get('why', '')}")
        if late:
            lines.append("ALREADY MOVED — don't chase: " + ", ".join(f"${r['t']} {r['chg']:+.1f}%" for r in late))
        lines.append(f"Radar record (5-day, vs S&P): " + (f"{rec['n']} calls, {rec['win']}% right, avg {rec['avg']:+.2f}% "
                     f"({rec['vs_spy']:+.2f}% vs S&P)" if rec["n"] else "no graded calls yet — unproven, judge after ~30."))
        lines.append("AI reading of public news, minutes after it broke. Not advice; check the chart before buying.")
        if send and not quiet:
            try:
                import telegram_bridge
                try:                     # 2026-11-10 materiality judge on the first not-moved stock (only for alerts actually sent)
                    import materiality
                    _f = (fresh or late)[0]
                    _m = materiality.judge(_f["t"], h["title"], price=float(_f.get("price") or 0) or None)
                    if _m.get("material") != "UNCLEAR":
                        lines[2:2] = materiality.lines(_m)
                except Exception as _e:
                    print(f"[policy_radar] materiality: {_e!r}")
                telegram_bridge.send("news", "\n".join(lines))
            except Exception as e:
                print(f"[policy_radar] send: {e!r}")
        for r in fresh + late:
            recent.add((r["t"], r.get("dir")))   # 2026-10-12: same stock in 3 headlines of one batch → one alert (IONQ ×3)
            log.append({"at": datetime.now().isoformat(timespec="seconds"), "ticker": r["t"], "dir": r.get("dir"),
                        "order": r.get("order"), "price": r["price"], "chg_at_alert": r["chg"],
                        "late": r in late, "event": ev.get("event"), "headline": h["title"]})
            if r in fresh and r.get("dir") != "DOWN":
                try:
                    news_desk.add_catalyst(r["t"], f"Policy radar: {ev.get('event')}", h.get("link", ""), play=False)
                except Exception:
                    pass
        out.append(ev)
    _w(LOG, log[-3000:])
    return out


def _loop():
    time.sleep(90)
    last_grade = ""
    while True:
        try:
            r = scan_once()
            if r:
                print(f"[policy_radar] {len(r)} event(s) alerted")
            d = datetime.now().strftime("%Y-%m-%d")
            if d != last_grade:
                grade()
                last_grade = d
        except Exception as e:
            print(f"[policy_radar] {e!r}")
        time.sleep(max(2, int(os.environ.get("POLICY_RADAR_MIN", "5"))) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("POLICY_RADAR", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="policy-radar").start()
    print("[policy_radar] started — Trump / White House / deals → beneficiaries not yet moved (every 5 min)")


if __name__ == "__main__":
    import sys
    print(json.dumps(scan_once(send="--send" in sys.argv), indent=1, default=str)[:4000])
