"""
voices_watch.py — instant "a Notable Voice just BOUGHT" alerts + auto paper trade (2026-10-03).

Why: Value Investing Edge (@StonkValue) posted "$CRDO, we bought the dip" at 10:10 MYT on Oct 2. XANTHUM only read
Voices at the 13:00 daily intel run, then the buy list parked CRDO as WATCH ("already ran — wait for a pullback"),
so nothing was paper-traded and no instant alert was sent. CRDO went $210 -> $218.6 next session.

Now:
  poll    every VOICES_POLL_MIN (default 15) minutes, the official X API recent-search reads ONLY new posts with a
          $cashtag from every Voice that has an X handle (since_id -> you pay only for new posts), under its own daily
          budget VOICES_WATCH_BUDGET_MYR (default RM2.00). Serenity keeps her own desk (serenity_desk.py), which calls
          on_buy() here for her explicit buy calls.
  detect  explicit buy only: "bought / buying / added / adding / starter position / initiated / loaded / accumulating /
          long" next to the cashtag. LLM confirms when available; rule-based fallback. Opinions/"watching" don't count.
  act     for each new (person, ticker) buy -> immediate Telegram to the intel bot + a paper trade
          (VOICES_PAPER_USD, default $1,000; stop = max(-10%, 2.5x ATR), T1 = 2R, T2 = 4R), deduped 3 days.
          VOICES_AUTOTRADE=0 = alert only. Paper only — never a real order.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
STATE = ROOT / "voices_watch_state.json"
X_API = "https://api.x.com/2"
_lock = threading.Lock()
_started = False

_BUY = re.compile(r"\b(bought|buying|buy(?:ing)? the dip|added|adding|add(?:ed)? to|starter position|initiat\w+|"
                  r"opened a position|new position|loaded|loading|accumulat\w+|went long|going long|we own|purchased)\b", re.I)
_NOT = re.compile(r"\b(still (?:have|hold|own|in|long|holding)|i (?:still )?(?:hold|own|have)\\b|would buy|if it|watch(?:ing|list)?|considering|thinking about|not buying|sold|selling|trim\w*|exit\w*)\b", re.I)


# 2026-10-05 SPCX: "my $SPCX position up nearly 50%…", "$SPCX is now up over 33% since our trade alert" were sent as
# fresh BUYs — they're victory laps on old, much cheaper entries. Owner: "joining now = too late".
_BRAG = re.compile(r"\b(up (?:over |nearly |about |almost |another |\+)?\d+(?:\.\d+)?\s?%|since (?:our|my|the|we) "
                   r"(?:trade alert|alert|entry|buy|call|post)|congrats|congratulations|paid off|told you|called it|"
                   r"position (?:is )?up|already up|\d+(?:\.\d+)?x (?:since|from)|bagger|was right)\b", re.I)
_GAIN = re.compile(r"\bup (?:over |nearly |about |almost |\+)?(\d+(?:\.\d+)?)\s?%", re.I)


def freshness(text: str, sym: str) -> dict:
    """Is this a NEW buy we can still follow, or a brag about an old cheap entry / a stock that already ran?"""
    out = {"fresh": True, "why": ""}
    g = _GAIN.search(text or "")
    claimed = float(g.group(1)) if g else 0.0
    if _BRAG.search(text or ""):
        out.update(fresh=False, why=f"brag about an old position" + (f" already up {claimed:g}%" if claimed else ""))
        if claimed:
            out["their_gain_pct"] = claimed
    try:
        import yfinance as yf
        c = yf.Ticker(sym).history(period="1mo")["Close"]
        run10 = (float(c.iloc[-1]) / float(c.iloc[-11]) - 1) * 100 if len(c) > 11 else 0.0
        out["run10_pct"] = round(run10, 1)
        lim = float(os.environ.get("VOICES_MAX_RUN_PCT", "15"))
        if run10 >= lim:
            out.update(fresh=False, why=(out["why"] + "; " if out["why"] else "") + f"stock already ran +{run10:.0f}% in 10 days")
    except Exception:
        pass
    return out


def _load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"since_id": None, "usage": {}, "done": {}, "log": []}


def _save(s: dict) -> None:
    s["log"] = s.get("log", [])[-300:]
    STATE.write_text(json.dumps(s, indent=1, default=str))


def _budget_left(s: dict) -> int:
    myr = float(os.environ.get("VOICES_WATCH_BUDGET_MYR", "2.00") or 2.0)
    rate = float(os.environ.get("X_USDMYR", "4.07") or 4.07)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    u = s.setdefault("usage", {})
    if u.get("date") != today:
        u.clear()
        u.update({"date": today, "posts": 0})
    return max(0, int((myr / rate - u["posts"] * 0.005) / 0.005))


def _send(msg: str) -> None:
    try:
        import telegram_bridge
        telegram_bridge.send("intel", msg)
    except Exception as e:
        print(f"[voices_watch] telegram failed: {e!r}")


def is_buy(text: str, sym: str) -> tuple[bool, str]:
    """Rule check on the sentence(s) around $SYM."""
    sents = re.split(r"(?<=[.!?\n])\s+", text)
    mine = [x for x in sents if re.search(r"\$" + re.escape(sym) + r"\b", x, re.I)] or sents[:2]
    seg = " ".join(mine)
    if _BUY.search(seg) and not _NOT.search(seg):
        return True, seg[:200]
    return False, ""


def _llm_confirm(text: str, syms: list[str]) -> dict | None:
    """{SYM: true/false} — did the author say THEY bought/added. None if the LLM is unavailable."""
    try:
        import llm_util
        out, _ = llm_util.complete(
            "You read a post by a stock commentator. For each ticker, answer true ONLY if the author says they (or their "
            "fund) bought, added to, or opened a position in it RECENTLY (a new buy) — not bragging that an older position is up, "
            "not a recommendation, not 'watching', not someone else "
            'buying unless the account exists to report those buys. Reply ONLY JSON like {"CRDO": true}.',
            "Which tickers did the author buy?", json.dumps({"post": text[:1200], "tickers": syms}),
            lang="en", max_tokens=200, timeout=40, data_label="POST")
        m = re.search(r"\{.*\}", out or "", re.S)
        return {k.upper(): bool(v) for k, v in json.loads(m.group(0)).items()} if m else None
    except Exception:
        return None


def _levels(sym: str) -> dict | None:
    try:
        import yfinance as yf
        h = yf.Ticker(sym).history(period="3mo", auto_adjust=True).dropna(subset=["Close"])
        if h is None or len(h) < 20:
            return None
        from atlas_bridge import get_stock_data
        px = get_stock_data(sym).get("price") or float(h["Close"].iloc[-1])
        prev = h["Close"].shift()
        tr = (h["High"] - h["Low"]).combine((h["High"] - prev).abs(), max).combine((h["Low"] - prev).abs(), max)
        atr = float(tr.tail(14).mean())
        nd = 2 if px >= 1 else 4            # 2026-10-12: sub-$1 stocks rounded the stop onto the entry (GWLL 0.69/0.69)
        stop = round(max(px * 0.90, px - 2.5 * atr), nd)
        why = "10% / 2.5xATR"
        try:        # 2026-11-03: stop under the real swing low (last 15 sessions) when it is 3-10% away, not a fixed %
            sl = float(h["Low"].tail(15).min()) - 0.5 * atr
            if px * 0.90 <= sl <= px * 0.97:
                stop = round(sl, nd); why = "under the 15-day swing low"
        except Exception:
            pass
        r = px - stop
        return {"price": round(float(px), nd), "stop": stop, "t1": round(px + 2 * r, nd), "t2": round(px + 4 * r, nd),
                "atr": round(atr, 4), "stop_basis": why, "sma50": round(float(h["Close"].tail(50).mean()), 2)}
    except Exception as e:
        print(f"[voices_watch] levels {sym} failed: {e!r}")
        return None


def register_signal(sym: str, person: str, text: str = "", url: str = "") -> None:
    """2026-10-22 owner: Voice buys are NOT researched/debated (waste of money). They join the insider/catalyst path instead:
    a 'voice' catalyst row (counts as a catalyst, +1 conviction on the Morning Scan card via horizons.short_catalysts) and the
    ticker is added to the scan universe. No paid LLM call here."""
    try:
        import catalyst_plays
        rows = catalyst_plays._load()
        rows.append({"ticker": sym.upper(), "kind": "voice", "headline": f"{person}: {text[:140]}", "link": url,
                     "at": datetime.now().isoformat(timespec="minutes"), "play": False})
        catalyst_plays._save(rows)
    except Exception as e:
        print(f"[voices_watch] register_signal {sym}: {e!r}")
    try:
        import news_desk
        news_desk.add_catalyst(sym.upper(), f"Voice buy ({person})", url, play=False)
    except Exception:
        pass


def on_buy(person: str, sym: str, text: str, url: str = "", s: dict | None = None) -> dict | None:
    """Alert + paper trade one voice buy. Deduped per (person, ticker) for 3 days."""
    own = s is None
    s = s or _load()
    key = f"{person}|{sym}"
    last = s.setdefault("done", {}).get(key)
    if last and datetime.now() - datetime.fromisoformat(last) < timedelta(days=3):
        return None
    fr = freshness(text, sym)
    if not fr["fresh"]:
        # late / brag post: no paper trade, no BUY alert (owner: late alerts are useless). Logged only; optional quiet note.
        s["done"][key] = datetime.now().isoformat(timespec="seconds")
        s.setdefault("log", []).append({"at": datetime.now().isoformat(timespec="seconds"), "person": person, "ticker": sym,
                                        "traded": False, "skipped": fr["why"], "url": url})
        if os.environ.get("VOICES_LATE_NOTIFY", "0") == "1":
            _send(f"⏳ LATE — {person} on ${sym}: {fr['why']}. Not a buy now. {url}")
        if own:
            _save(s)
        try:
            import engine_log
            engine_log.log(sym, f"Voice post ({person})", "SKIPPED — late", fr["why"] + f" · {text[:150]}")
        except Exception:
            pass
        return {"ticker": sym, "skipped": fr["why"]}
    lv = _levels(sym)
    s["done"][key] = datetime.now().isoformat(timespec="seconds")
    register_signal(sym, person, text, url)
    trade = None
    if lv and __import__("controls").get("VOICES_AUTOTRADE", "1") != "0":
        try:
            import paper_trades
            usd = float(__import__("controls").get("VOICES_PAPER_USD", "1000") or 1000)
            qty = round(usd / lv["price"], 4)
            trade = paper_trades.add_trade(sym, lv["price"], qty, source=f"Voices · {person} said they bought (auto, ${usd:,.0f})",
                                           direction="LONG", stop=lv["stop"], target_1=lv["t1"], target_2=lv["t2"])
        except Exception as e:
            print(f"[voices_watch] paper trade {sym} failed: {e!r}")
    score = ""
    try:
        import market_map
        sc = market_map.score(sym)
        if sc.get("score"):
            score = f"\nXANTHUM Score {sc['score']}/10 ({sc['label']}) — ranking aid only."
    except Exception:
        pass
    ext = ""
    if lv and lv["sma50"] and lv["price"] > lv["sma50"] * 1.25:
        ext = f"\n⚠ Already {round((lv['price'] / lv['sma50'] - 1) * 100)}% above its 50-day — chasing risk."
    msg = (f"🟢 VOICE BUY — {person} says they BOUGHT ${sym}\n“{text[:280]}”\n"
           + (f"Price ${lv['price']:,.2f} (may be ~15 min delayed)\n" if lv else "")
           + (f"📄 Paper-traded {trade['qty']} sh @ ${lv['price']:,.2f} · stop ${lv['stop']:,.2f} · T1 ${lv['t1']:,.2f} · T2 ${lv['t2']:,.2f}\n"
              if trade else "Not paper-traded (no price data or VOICES_AUTOTRADE=0).\n")
           + score + ext + (f"\n{url}" if url else "")
           + "\nTheir opinion, not a XANTHUM signal. Added to the Morning Scan as a catalyst (+1 conviction); no AI research was run.")
    _send(msg)
    try:
        import engine_log
        engine_log.log(sym, f"Voice buy ({person})", "BUY (their call)", f"“{text[:180]}”" + (f" · paper @ ${lv['price']}" if trade and lv else ""))
    except Exception:
        pass
    s.setdefault("log", []).append({"at": datetime.now().isoformat(timespec="seconds"), "person": person, "ticker": sym,
                                    "price": lv and lv["price"], "traded": bool(trade), "url": url})
    if own:
        _save(s)
    return {"ticker": sym, "trade": trade, "levels": lv}


def poll_once() -> dict:
    tok = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not tok:
        return {"error": "X_BEARER_TOKEN not set"}
    import voices_agent
    voices = [v for v in voices_agent.watchlist() if v.get("handle") and v["handle"].lower() != "aleabitoreddit"]
    with _lock:
        s = _load()
        if _budget_left(s) < 10:
            return {"error": "voices watch daily X budget used"}
        hdr = {"Authorization": f"Bearer {tok}"}
        found = []
        handles = [v["handle"] for v in voices]
        name = {v["handle"].lower(): v.get("name") or v["handle"] for v in voices}
        newest = s.get("since_id")
        for i in range(0, len(handles), 10):
            group = handles[i:i + 10]
            params = {"query": f"({' OR '.join('from:' + h for h in group)}) has:cashtags -is:retweet",
                      "max_results": 10, "tweet.fields": "created_at,author_id,entities", "expansions": "author_id",
                      "user.fields": "username"}
            if s.get("since_id"):
                params["since_id"] = s["since_id"]
            else:   # first run: only the last 2 hours, never back-fill old buys
                params["start_time"] = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
            try:
                r = requests.get(f"{X_API}/tweets/search/recent", headers=hdr, params=params, timeout=20)
            except Exception as e:
                return {"error": f"X search failed: {e!r}"}
            if r.status_code != 200:
                return {"error": f"X HTTP {r.status_code}: {r.text[:160]}"}
            j = r.json()
            data = j.get("data") or []
            s["usage"]["posts"] = s["usage"].get("posts", 0) + len(data)
            users = {u["id"]: u.get("username", "") for u in (j.get("includes") or {}).get("users", [])}
            for tw in data:
                newest = tw["id"] if not newest or int(tw["id"]) > int(newest) else newest
                text = tw.get("text") or ""
                syms = [c.get("tag", "").upper() for c in (tw.get("entities") or {}).get("cashtags", []) or []]
                syms = [x for x in dict.fromkeys(syms) if re.fullmatch(r"[A-Z.]{1,6}", x)]
                cand = [x for x in syms if is_buy(text, x)[0]]
                if not cand:
                    continue
                conf = _llm_confirm(text, cand)
                if conf is not None:
                    cand = [x for x in cand if conf.get(x)]
                h = users.get(tw.get("author_id"), "")
                for x in cand[:3]:
                    found.append((name.get(h.lower(), h), x, text, f"https://x.com/{h}/status/{tw['id']}"))
        s["since_id"] = newest
        acted = [on_buy(p, x, t, u, s) for p, x, t, u in found]
        _save(s)
        return {"new_buys": [a["ticker"] for a in acted if a], "checked_handles": len(handles)}


def _loop():
    time.sleep(45)
    while True:
        try:
            r = poll_once()
            if r.get("error"):
                print(f"[voices_watch] {r['error']}")
        except Exception as e:
            print(f"[voices_watch] poll failed: {e!r}")
        time.sleep(max(5, int(os.environ.get("VOICES_POLL_MIN", "15") or 15)) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("VOICES_WATCH", "0") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="voices-watch").start()
    print("[voices_watch] started — Voice buys alerted + paper-traded within ~15 min")
