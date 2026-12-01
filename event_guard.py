"""event_guard.py — 2026-11-05 (owner: "XANTHUM missed MSFT 500->555; prevent missing such moves again").
Nov 4 = Democrats won Congress + oil -8% -> Dow +3%, MSFT +6.7%. Two gaps: no BEFORE-event plan, no market-wide-move alert.
(1) BEFORE: daily LLM scan of headlines for dated political/regulatory events in the next 7 days (elections, votes, rulings,
    deadlines, tariffs) + macro_calendar big events + your own event_scenarios_input.json -> ONE brief per event, 1-2 days ahead:
    Outcome A / Outcome B -> what each means for sectors, your holdings, oil/rates. No invented probabilities. Scenarios, not forecasts.
(2) DURING: every EVENT_GUARD_MIN (10) min, if index futures move >= MM_PCT (1.5%) or oil >= MM_OIL_PCT (5%) -> one
    "URGENT BRIEF - MARKET-WIDE MOVE" per day per direction: what moved, the headline cause, which big names have NOT yet caught
    up (mega-cap basket vs futures), your holdings. Alert only, never trades. EVENT_GUARD=0 off."""
import json, os, re, threading, time, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "event_guard_state.json"
INPUT = ROOT / "event_scenarios_input.json"      # [{"name":"...","date":"2026-12-01","note":"..."}]
BASKET = ["MSFT", "AAPL", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "JPM", "XOM"]
_started = False


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _save(s):
    STATE.write_text(json.dumps(s, indent=1))


def _gnews(q, n=8):
    try:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:2d") + "&hl=en-US&gl=US&ceid=US:en"
        raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read()
        return [i.findtext("title") or "" for i in ET.fromstring(raw).iter("item")][:n]
    except Exception:
        return []


def _held():
    try:
        import moomoo_bridge
        return [p["ticker"] for p in (moomoo_bridge.get_positions() or []) if p.get("ticker")]
    except Exception:
        return []


def _send(text, bot="news"):
    try:
        import telegram_bridge
        telegram_bridge.send(bot, text)
    except Exception as e:
        print(f"[event_guard] send: {e!r}")


# ---------------- (2) market-wide move ----------------
def _basket_moves():
    out = {}
    try:
        import yfinance as yf
        d = yf.download(BASKET, period="5d", interval="1d", auto_adjust=True, progress=False, threads=4)["Close"]
        i = yf.download(BASKET, period="2d", interval="5m", prepost=True, auto_adjust=True, progress=False, threads=4)["Close"]
        for t in BASKET:
            try:
                prev = float(d[t].dropna().iloc[-2 if len(d[t].dropna()) > 1 else -1])
                last = float(i[t].dropna().iloc[-1])
                out[t] = round((last / prev - 1) * 100, 1)
            except Exception:
                pass
    except Exception as e:
        print(f"[event_guard] basket: {e!r}")
    return out


def check_move(force=False):
    import market_brain
    L = market_brain.live(max_age_min=8)
    q = L.get("quotes", {})
    thr = float(os.environ.get("MM_PCT", "1.0"))
    othr = float(os.environ.get("MM_OIL_PCT", "5"))
    fut = {k: q[k]["chg_pct"] for k in ("ES=F", "NQ=F", "YM=F", "RTY=F") if k in q and not q[k].get("stale")}
    if not fut:
        return None
    avg = sum(fut.values()) / len(fut)
    oil = q.get("CL=F", {})
    oil_move = oil.get("chg_pct", 0) if not oil.get("stale") else 0
    big = abs(avg) >= thr or abs(oil_move) >= othr
    if not big and not force:
        return None
    s = _j(STATE, {})
    key = f"{date.today().isoformat()}:{'up' if avg > 0 else 'down'}:{'oil' if abs(oil_move) >= othr else ''}"
    if key in s.get("moves", []) and not force:
        return None
    heads = [h["title"] if isinstance(h, dict) else str(h) for h in (L.get("narrative") or [])][:4] or _gnews("stock market futures Wall Street", 4)
    bm = _basket_moves()
    held = _held()
    L_ = ["URGENT BRIEF — MARKET-WIDE MOVE",
          f"Futures {avg:+.1f}% on average (" + ", ".join(k.split("=")[0] + f" {v:+.1f}%" for k, v in fut.items()) + ")."]
    if abs(oil_move) >= othr:
        L_.append(f"Oil {oil_move:+.1f}% ({'cheaper energy helps airlines, cruise lines, consumers, transport; hurts oil producers' if oil_move < 0 else 'costlier energy helps oil producers; hurts airlines, cruise lines, consumers'}).")
    if q.get("GC=F", {}).get("chg_pct") is not None and abs(q["GC=F"]["chg_pct"]) >= 2:
        L_.append(f"Gold {q['GC=F']['chg_pct']:+.1f}%.")
    if heads:
        L_.append("Why (headlines):")
        L_ += [f"• {h}" for h in heads]
    if bm:
        lag = sorted(bm.items(), key=lambda kv: kv[1])
        L_.append("Big names so far (pre-market/now vs last close): " + ", ".join(f"${k} {v:+.1f}%" for k, v in sorted(bm.items(), key=lambda kv: -kv[1])))
        if avg > 0:
            L_.append("Not caught up yet: " + ", ".join(f"${k} {v:+.1f}%" for k, v in lag[:3]) + " — a broad rally usually lifts big tech and cyclicals; wait for the open, don't chase a gap above +5%.")
        else:
            L_.append("Hit hardest so far: " + ", ".join(f"${k} {v:+.1f}%" for k, v in lag[:3]) + ".")
    if held:
        L_.append("Your stocks: " + ", ".join("$" + t for t in held[:12]))
    L_.append("What to do: check your own stocks first; the market is moving as one, so single-stock rules matter less today. Context, not a buy signal.")
    _send("\n".join(L_))
    s.setdefault("moves", []).append(key); s["moves"] = s["moves"][-30:]; _save(s)
    return "\n".join(L_)


# ---------------- (1) before-event two-outcome briefs ----------------
_SYS = ("You are a markets economist writing a plain-English pre-event brief for a retail investor. For the event given, write two "
        "outcomes. Do NOT give probabilities or predict which wins. Return JSON only: {\"what\":\"one sentence\", \"outcome_a\":{\"name\":..., "
        "\"means\":\"what changes in the economy/policy\", \"up\":[sectors/tickers that tend to gain], \"down\":[tend to lose], \"market\":\"S&P/oil/rates/dollar direction\"}, "
        "\"outcome_b\":{same keys}, \"watch\":\"the first thing to check when the result is known\"}. Use only widely known facts; keep each field under 30 words.")


def _discover(today):
    heads = []
    for q in ("election OR vote OR ruling OR deadline OR hearing next week markets", "tariff deadline OR Supreme Court ruling OR Senate vote OR government shutdown OR debt ceiling",
              "FDA decision date OR antitrust ruling OR OPEC meeting OR Fed chair"):
        heads += _gnews(q, 8)
    if not heads:
        return []
    import llm_util
    ask = ("From these headlines list dated, scheduled political/regulatory/economic events happening between "
           f"{today.isoformat()} and {(today + timedelta(days=7)).isoformat()} that could move markets. JSON list only: "
           "[{\"name\":..., \"date\":\"YYYY-MM-DD\"}]. Skip anything without a clear date. Max 5.")
    txt, _ = llm_util.complete("You extract scheduled events from headlines. JSON only.", ask, json.dumps(heads), max_tokens=500, timeout=60)
    try:
        return [e for e in json.loads(re.search(r"\[.*\]", txt or "", re.S).group(0)) if e.get("name") and e.get("date")]
    except Exception:
        return []


def run_events():
    today = date.today()
    s = _j(STATE, {})
    sent = s.setdefault("events", {})
    evs = []
    try:
        import macro_calendar
        for e in macro_calendar.upcoming(3):
            if e.get("kind") in ("cpi", "nfp", "pce", "gdp", "fomc", "ppi"):
                evs.append({"name": e["name"], "date": e["date"], "note": e.get("what", "")})
    except Exception as e:
        print(f"[event_guard] macro: {e!r}")
    evs += [e for e in _j(INPUT, []) if isinstance(e, dict)]
    if s.get("disc_day") != today.isoformat():
        s["disc_day"] = today.isoformat()
        try:
            evs += [{**e, "note": "auto-detected from headlines"} for e in _discover(today)]
        except Exception as e:
            print(f"[event_guard] discover: {e!r}")
        _save(s)
    import llm_util
    n = 0
    for e in evs:
        try:
            d = date.fromisoformat(str(e["date"])[:10])
        except Exception:
            continue
        if not (today <= d <= today + timedelta(days=2)):
            continue
        key = f"{e['name'][:60]}|{d}"
        if key in sent or n >= 3:
            continue
        txt, _ = llm_util.complete(_SYS, f"Event: {e['name']} on {d}. {e.get('note', '')}", "{}", max_tokens=700, timeout=75)
        try:
            j = json.loads(re.search(r"\{.*\}", txt or "", re.S).group(0))
        except Exception:
            continue
        held = _held()
        def blk(o):
            return [f"{o.get('name', '?')}: {o.get('means', '')}", f"  Tends to gain: {', '.join(map(str, o.get('up', [])))}",
                    f"  Tends to lose: {', '.join(map(str, o.get('down', [])))}", f"  Market: {o.get('market', '')}"]
        msg = [f"EVENT PLAN — {e['name']} ({'today' if d == today else d.isoformat()})", j.get("what", ""), "", "OUTCOME A"] + blk(j.get("outcome_a", {})) + \
              ["", "OUTCOME B"] + blk(j.get("outcome_b", {})) + ["", "First thing to check: " + str(j.get("watch", ""))]
        if held:
            msg.append("Your stocks to re-check after the result: " + ", ".join("$" + t for t in held[:12]))
        msg.append("Scenarios, not forecasts — no probabilities. Decide before the result, not after the gap.")
        _send("\n".join(msg), "macro")
        sent[key] = datetime.now().isoformat(timespec="minutes"); n += 1
    s["events"] = dict(list(sent.items())[-80:]); _save(s)
    return n


def _loop():
    time.sleep(60)
    last_ev = 0
    while True:
        try:
            wd = datetime.now().weekday()
            check_move()
            if time.time() - last_ev > 6 * 3600:
                last_ev = time.time(); run_events()
        except Exception as e:
            print(f"[event_guard] {e!r}")
        time.sleep(int(os.environ.get("EVENT_GUARD_MIN", "10")) * 60)


def start():
    global _started
    if _started or os.environ.get("EVENT_GUARD", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="event-guard").start()


if __name__ == "__main__":
    import sys
    print(check_move(force=True) if "move" in sys.argv else run_events())
