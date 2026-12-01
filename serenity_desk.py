"""
serenity_desk.py — the Serenity desk (2026-09-30). Serenity (@aleabitoreddit) is the
most important voice: EVERY post is read, analysed, and remembered.

  poll        every SERENITY_POLL_MIN (default 20) minutes read ONLY his new posts via the
              official X API (since_id → you pay per new post, nothing for quiet polls),
              under his own daily budget SERENITY_DAILY_BUDGET_MYR (default RM3.00),
              separate from the general Voices budget.
  analyse     an LLM reads each new post: which real tickers, bullish / bearish / neutral,
              is it an explicit buy call, one-line why. Cashtags are always kept.
  repeat      a stock he keeps coming back to is the strongest signal. Bullish mentions are
              counted over 30 days: 2 = "REPEATED", 3+ on 2+ different days = "HIGH CONVICTION".
  alert       Telegram the moment a new bullish post appears: his words + tickers + why + how
              many times he has said it.
  research    every positive ticker (max SERENITY_MAX_RESEARCH_PER_DAY, repeaters first) runs
              through the full research engine automatically and arrives as a PDF with a
              "What Serenity said" panel; clearing the gates it is paper-traded.
  digest      text 'serenity' in Telegram any time for what he said + his repeat list.

Opinions of one person, not XANTHUM signals; the research engine gives its own verdict —
it can and will disagree. Read-only, never places an order.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
STATE = ROOT / "serenity_state.json"
HANDLE = "aleabitoreddit"
X_API = "https://api.x.com/2"
_LOCK = threading.Lock()
_started = False


# ───────── state ─────────
def _load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"since_id": None, "posts": {}, "usage": {}, "researched": {}, "alerted": [], "errors": None}


def _save(s: dict) -> None:
    ps = s["posts"]
    if len(ps) > 600:                       # keep ~600 newest
        keep = sorted(ps.values(), key=lambda p: p["date"], reverse=True)[:600]
        s["posts"] = {p["id"]: p for p in keep}
    STATE.write_text(json.dumps(s, default=str))


def _budget(s: dict) -> dict:
    myr = float(os.environ.get("SERENITY_DAILY_BUDGET_MYR", "3.00") or 3.0)
    rate = float(os.environ.get("X_USDMYR", "4.07") or 4.07)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    u = s.setdefault("usage", {})
    if u.get("date") != today:
        u.clear()
        u.update({"date": today, "posts": 0})
    return {"left_posts": max(0, int((myr / rate - u["posts"] * 0.005) / 0.005)), "myr": myr, "posts": u["posts"]}


def _user_id() -> str | None:
    try:
        return json.loads((ROOT / "voices_xids.json").read_text())[HANDLE]["id"]
    except Exception:
        pass
    r = requests.get(f"{X_API}/users/by/username/{HANDLE}", headers=_hdr(), timeout=15)
    return (r.json().get("data") or {}).get("id") if r.status_code == 200 else None


def _hdr() -> dict:
    return {"Authorization": f"Bearer {os.environ.get('X_BEARER_TOKEN', '').strip()}"}


# ───────── fetch ─────────
def fetch_new(s: dict) -> list[dict]:
    if not os.environ.get("X_BEARER_TOKEN", "").strip():
        s["errors"] = "X_BEARER_TOKEN not set"
        return []
    b = _budget(s)
    if b["left_posts"] < 5:
        s["errors"] = f"Serenity's daily X budget (RM{b['myr']:.2f}) is used — resumes tomorrow (raise SERENITY_DAILY_BUDGET_MYR)."
        return []
    uid = _user_id()
    if not uid:
        s["errors"] = "could not resolve Serenity's X user id"
        return []
    first = not s.get("since_id")   # first ever poll: only the latest 20 posts (~RM0.4), not his whole history
    params = {"max_results": max(5, min(20 if first else 100, b["left_posts"])), "exclude": "retweets",
              "tweet.fields": "created_at,entities,public_metrics,referenced_tweets,note_tweet"}
    if s.get("since_id"):
        params["since_id"] = s["since_id"]
    r = requests.get(f"{X_API}/users/{uid}/tweets", headers=_hdr(), params=params, timeout=25)
    if r.status_code == 402:
        s["errors"] = "X API: out of credits — top up in the X Developer Console."
        return []
    if r.status_code == 429:
        s["errors"] = "X API rate-limited — will retry next poll."
        return []
    if r.status_code != 200:
        s["errors"] = f"X HTTP {r.status_code}: {r.text[:160]}"
        return []
    s["errors"] = None
    data = r.json().get("data") or []
    s["usage"]["posts"] = s["usage"].get("posts", 0) + len(data)
    out = []
    for tw in data:
        text = ((tw.get("note_tweet") or {}).get("text") or tw.get("text") or "").strip()
        tags = [c.get("tag", "").upper() for c in (tw.get("entities") or {}).get("cashtags", []) or []]
        out.append({"id": tw["id"], "date": tw.get("created_at") or "", "text": text, "cashtags": tags,
                    "likes": (tw.get("public_metrics") or {}).get("like_count"),
                    "url": f"https://x.com/{HANDLE}/status/{tw['id']}", "analysis": None})
    if data:
        s["since_id"] = max((tw["id"] for tw in data), key=int)
    return out


# ───────── analysis ─────────
_PROMPT = ("You read posts by Serenity, an AI/semiconductor supply-chain stock analyst on X. For EACH post decide which real "
           "listed US/Malaysian tickers it is about and his stance. Reply ONLY with a JSON array: "
           '[{"id":"<post id>","tickers":[{"symbol":"NVDA","stance":"bullish|bearish|neutral","buy_call":true|false,'
           '"why":"<=20 words, his reason"}],"summary":"<=25 words: what he is saying"}]. '
           "stance=bullish only if he is positive on the stock / says he bought / it is a pick; buy_call=true only for an explicit "
           "buy/long/accumulate. Use a cashtag's symbol as given. Company names -> ticker only if you are certain. "
           "No tickers -> empty list. Use ONLY the post text.")


_BULL = re.compile(r"\b(buy|buying|bought|loaded|loading|added|adding|accumulat\w*|long|bullish|calls?|top pick|undervalued|"
                   r"breakout|upside|conviction|love|strong|bottom|cheap|hold(?:ing)?|core|pick|winner)\b", re.I)
_BEAR = re.compile(r"\b(sell|sold|selling|trim(?:med|ming)?|short|shorting|puts?|avoid|bearish|overvalued|exit(?:ed)?|dump\w*|"
                   r"not a fan|downside|bubble|crash|fade)\b", re.I)


def _rule_stance(text: str, sym: str) -> tuple[str, bool, str]:
    """LLM-free fallback: read the sentence(s) around the cashtag."""
    sents = re.split(r"(?<=[.!?\n])\s+", text)
    mine = [x for x in sents if re.search(r"\$" + re.escape(sym) + r"\b", x, re.I)] or sents
    seg = " ".join(mine)
    b, r = len(_BULL.findall(seg)), len(_BEAR.findall(seg))
    stance = "bullish" if b > r else "bearish" if r > b else "neutral"
    buy = bool(re.search(r"\b(buy|bought|loaded|added|adding|accumulat\w*|long)\b", seg, re.I)) and stance == "bullish"
    return stance, buy, seg[:140]


def analyse(posts: list[dict]) -> None:
    todo = [p for p in posts if p.get("analysis") is None]
    for i in range(0, len(todo), 8):
        batch = todo[i:i + 8]
        res = {}
        try:
            import llm_util
            data = json.dumps([{"id": p["id"], "text": p["text"][:900], "cashtags": p["cashtags"]} for p in batch])
            text, _ = llm_util.complete(_PROMPT, "Analyse these posts.", data, lang="en", max_tokens=1600, timeout=70, data_label="POSTS")
            m = re.search(r"\[.*\]", text or "", re.S)
            for a in (json.loads(m.group(0)) if m else []):
                res[str(a.get("id"))] = a
        except Exception as e:
            print(f"[serenity] LLM analysis failed: {e!r}")
        for p in batch:
            a = res.get(p["id"])
            if a is None:   # LLM down → rule-based read of the sentence around each cashtag
                ts = []
                for t in p["cashtags"]:
                    st, buy, seg = _rule_stance(p["text"], t)
                    ts.append({"symbol": t, "stance": st, "buy_call": buy, "why": seg})
                p["analysis"] = {"tickers": ts, "summary": p["text"][:140], "llm": False}
            else:
                seen = {t.get("symbol", "").upper() for t in a.get("tickers", [])}
                ts = [t for t in a.get("tickers", []) if t.get("symbol")]
                ts += [{"symbol": c, "stance": "unknown", "buy_call": False, "why": ""} for c in p["cashtags"] if c not in seen]
                for t in ts:
                    t["symbol"] = t["symbol"].upper().lstrip("$")
                p["analysis"] = {"tickers": ts, "summary": a.get("summary") or p["text"][:140], "llm": True}


def tally(s: dict, days: int = 30) -> dict[str, dict]:
    """ticker → {bullish posts, distinct days, bearish, last date, tier}"""
    cut = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    out: dict[str, dict] = {}
    for p in s["posts"].values():
        if (p.get("date") or "")[:10] < cut or not p.get("analysis"):
            continue
        for t in p["analysis"]["tickers"]:
            d = out.setdefault(t["symbol"], {"symbol": t["symbol"], "bull": 0, "bear": 0, "days": set(), "buy_calls": 0,
                                             "last": "", "why": "", "posts": []})
            if t.get("stance") == "bullish":
                d["bull"] += 1
                d["days"].add((p.get("date") or "")[:10])
                d["buy_calls"] += 1 if t.get("buy_call") else 0
                d["why"] = t.get("why") or d["why"]
                d["posts"].append(p["id"])
            elif t.get("stance") == "bearish":
                d["bear"] += 1
            d["last"] = max(d["last"], (p.get("date") or "")[:10])
    for d in out.values():
        n, nd = d["bull"], len(d["days"])
        d["n_days"] = nd
        d["tier"] = ("HIGH CONVICTION" if n >= 3 and nd >= 2 else "REPEATED" if n >= 2 else "NEW" if n == 1 else "")
        d["days"] = sorted(d["days"])
    return out


# ───────── research + telegram ─────────
def _send(msg: str) -> None:
    try:
        import telegram_bridge
        telegram_bridge.send("intel", msg)
    except Exception:
        pass


def _alert_new(s: dict, new_posts: list[dict], tal: dict) -> None:
    import serenity_predict
    for p in sorted(new_posts, key=lambda p: p["date"]):
        an = p.get("analysis") or {}
        pr = (s.get("predictions") or {}).get(p["id"]) or {}
        pos = [t for t in an.get("tickers", []) if t.get("stance") == "bullish"]
        tradable = [c for c in pr.get("calls", []) if c["direction"] != "FLAT"] or pr.get("second_order")
        if not pos and not tradable:
            continue
        for t in pos:              # 2026-10-03: explicit buy call -> instant alert + paper trade (voices_watch)
            if t.get("buy_call"):
                try:
                    import voices_watch
                    voices_watch.on_buy("Serenity", t["symbol"], p["text"], p.get("url", ""))
                except Exception as e:
                    print(f"[serenity] voice-buy hook failed: {e!r}")
        if pr and tradable:        # prediction first: what it MEANS, not just what she said
            msg = [f"⭐🔮 SERENITY post — what it means:", f"“{p['text'][:300]}”", serenity_predict.format_post(pr), p["url"],
                   "AI forecast from this post + verified data (price/RSI/news). Often wrong — confidence is graded at 5/20 days; "
                   "text 'serenity' for the running hit rate. Not advice."]
            _send("\n".join(msg))
            continue
        lines = [f"⭐ SERENITY just posted (bullish):", f"“{p['text'][:420]}”"]
        for t in pos:
            d = tal.get(t["symbol"], {})
            tier = f" — {d['tier']} ({d['bull']}× bullish in 30d on {d['n_days']} day(s))" if d.get("tier") in ("REPEATED", "HIGH CONVICTION") else ""
            lines.append(f"→ ${t['symbol']}{' 🟢BUY CALL' if t.get('buy_call') else ''}{tier}" + (f"\n   {t['why']}" if t.get("why") else ""))
        lines.append(p["url"])
        lines.append("Deep research is running — the PDF follows. His opinion, not a XANTHUM signal; the engine may disagree.")
        _send("\n".join(lines))


def research_candidates(s: dict, tal: dict) -> list[str]:
    cap = int(os.environ.get("SERENITY_MAX_RESEARCH_PER_DAY", "4") or 4)
    today = datetime.now().strftime("%Y-%m-%d")
    done_today = [k for k, v in s["researched"].items() if v.get("date") == today]
    room = max(0, cap - len(done_today))
    cands = []
    for sym, d in tal.items():
        if not d["bull"] or not re.fullmatch(r"[A-Z.\-]{1,6}", sym):
            continue
        prev = s["researched"].get(sym)
        if prev and (datetime.now() - datetime.strptime(prev["date"], "%Y-%m-%d")).days < 3 and d["bull"] <= prev.get("bull", 0):
            continue    # already researched recently and no new bullish mention
        cands.append((-(d["bull"] >= 2), -d["bull"], d["last"] and -int(d["last"].replace("-", "")), sym))
    cands.sort()
    return [c[-1] for c in cands][:room]


def research(sym: str, s: dict, tal: dict) -> None:
    import server
    import voices_pick
    jid = str(uuid.uuid4())
    with server.JOBS_LOCK:
        server.JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None, "result": None, "error": None, "cancel": False}
    res = server.job_deep_dive(jid, sym)
    d = tal.get(sym, {})
    if res.get("error") and not res.get("report"):
        _send(f"⚠️ Serenity pick ${sym}: couldn't research it ({res['error'][:120]}).")
        s["researched"][sym] = {"date": datetime.now().strftime("%Y-%m-%d"), "bull": d.get("bull", 0), "error": True}
        return
    card = dict(res.get("card") or {})
    card["origin"] = "SERENITY"
    card["origin_label"] = "From Serenity (@aleabitoreddit)"
    card["serenity"] = {"tier": d.get("tier"), "bull": d.get("bull"), "n_days": d.get("n_days"), "buy_calls": d.get("buy_calls"),
                        "posts": [{"date": s["posts"][i]["date"][:16], "text": s["posts"][i]["text"][:500], "url": s["posts"][i]["url"]}
                                  for i in d.get("posts", [])[-6:] if i in s["posts"]]}
    hd = res.get("header") or {}
    _fv = voices_pick.final_verdict(card, hd)
    card["nvpm_verdict"] = _fv["label"]
    card["final_verdict"] = _fv
    res["card"] = card
    voices_pick.research_pdf(sym, res, f"⭐ Serenity pick ${sym} — {d.get('tier') or 'bullish mention'} · {card['final_verdict']['text']}. "
                                       f"Full research PDF.")
    s["researched"][sym] = {"date": datetime.now().strftime("%Y-%m-%d"), "bull": d.get("bull", 0),
                            "verdict": card["nvpm_verdict"], "signal": card.get("signal"), "conviction": card.get("conviction"),
                            "card": card}
    try:
        server.paper_backfill_today()
    except Exception:
        pass


def poll_once(research: bool = True) -> dict:
    with _LOCK:
        s = _load()
        new = fetch_new(s)
        for p in new:
            s["posts"][p["id"]] = p
        analyse([p for p in s["posts"].values() if p.get("analysis") is None])
        try:   # predict what each recent post means (last 3 days only — never back-fill the whole history)
            import serenity_predict
            cut = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
            serenity_predict.predict_new(s, [p for p in s["posts"].values() if (p.get("date") or "") >= cut])
            serenity_predict.grade(s)
        except Exception as e:
            print(f"[serenity] prediction step failed (non-fatal): {e!r}")
        tal = tally(s)
        _save(s)
        if new:
            _alert_new(s, [s["posts"][p["id"]] for p in new], tal)
        for sym in (research_candidates(s, tal) if (research and os.environ.get("VOICES_RESEARCH", "0") == "1") else []):
            try:
                research(sym, s, tal)
            except Exception as e:
                print(f"[serenity] research {sym} failed: {e!r}")
                _send(f"⚠️ Serenity pick ${sym}: research crashed ({e}).")
            _save(s)
        return {"new": len(new), "errors": s.get("errors")}


def _loop():
    time.sleep(20)
    while True:
        try:
            r = poll_once()
            if r.get("errors"):
                print(f"[serenity] {r['errors']}")
        except Exception as e:
            print(f"[serenity] poll failed: {e!r}")
        time.sleep(max(5, int(os.environ.get("SERENITY_POLL_MIN", "20") or 20)) * 60)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="serenity-desk").start()
    print("[serenity] desk started — every post read, bullish tickers researched automatically")


# ───────── read side ─────────
def positive_tickers() -> list[str]:
    """Bullish-in-last-30-days tickers, repeaters first — feeds the scan universe."""
    try:
        tal = tally(_load())
        return [d["symbol"] for d in sorted(tal.values(), key=lambda d: (-d["bull"], d["symbol"])) if d["bull"] and re.fullmatch(r"[A-Z]{1,5}", d["symbol"])][:15]
    except Exception:
        return []


def researched_cards_today() -> list[dict]:
    today = datetime.now().strftime("%Y-%m-%d")
    return [v["card"] for v in _load().get("researched", {}).values() if v.get("date") == today and v.get("card")]


def digest(hours: int = 48) -> str:
    s = _load()
    cut = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M")
    posts = sorted([p for p in s["posts"].values() if (p.get("date") or "") >= cut], key=lambda p: p["date"], reverse=True)
    tal = tally(s)
    L = [f"⭐ SERENITY — last {hours}h: {len(posts)} post(s) read"]
    if s.get("errors"):
        L.append(f"⚠ {s['errors']}")
    for p in posts[:8]:
        an = p.get("analysis") or {}
        tks = ", ".join(f"${t['symbol']} ({t['stance']})" for t in an.get("tickers", [])) or "no ticker"
        L.append(f"\n• {p['date'][5:16].replace('T', ' ')} — {an.get('summary') or p['text'][:140]}\n  {tks}")
        pr = (s.get("predictions") or {}).get(p["id"])
        if pr and (pr.get("calls") or pr.get("second_order")):
            import serenity_predict
            L.append(serenity_predict.format_post(pr))
    rep = [d for d in tal.values() if d["tier"] in ("REPEATED", "HIGH CONVICTION")]
    if rep:
        L.append("\n🔁 HE KEEPS COMING BACK TO (bullish, 30d):")
        for d in sorted(rep, key=lambda d: -d["bull"])[:8]:
            r = s["researched"].get(d["symbol"], {})
            L.append(f"• ${d['symbol']} — {d['bull']}× on {d['n_days']} day(s) [{d['tier']}]"
                     + (f" · engine: {r.get('verdict') or r.get('signal')} {r.get('conviction')}/10" if r.get("date") else ""))
    try:
        import serenity_predict
        tr = serenity_predict.track_record(s)
        if tr["graded"]:
            L.append(f"\n🎯 Forecast record (5-day, {tr['graded']} graded): {tr['hit_rate']}% right · by confidence: {tr['by_conf']}"
                     + (" — too few to trust yet." if tr["graded"] < 20 else ""))
        else:
            L.append("\n🎯 Forecast record: none graded yet (first grades arrive ~7 days after each call).")
    except Exception:
        pass
    b = _budget(s)
    L.append(f"\nPosts read today: {b['posts']} (budget left ≈ {b['left_posts']} posts). Text 'research TICKER' for any name.")
    L.append("⚠ His opinion, not a XANTHUM signal.")
    return "\n".join(L)
