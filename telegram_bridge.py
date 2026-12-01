"""
telegram_bridge.py — sends XANTHUM alerts to Telegram, free, using the
standard Telegram Bot API (no usage fee).

Three SEPARATE bots, by design — you asked for this split so each kind of
alert can be muted/watched independently instead of one noisy feed:
  "news"   — headlines for stocks you hold
  "top5"   — the morning scan's top 5 (only sent when YOU ask for it — see
             telegram_listener.py; there is no automatic daily push anymore).
             Renamed from "top3" on 2026-09-17, per direct request, once
             TA_TOP_N itself went 3->5 in server.py now that per-debate LLM
             cost (Qwen) is low enough that 5 a scan is no longer a real
             cost concern.
  "levels" — support/resistance touch nudges on your holdings

Each bot is configured independently in .env (TELEGRAM_<NAME>_BOT_TOKEN /
TELEGRAM_<NAME>_CHAT_ID). Missing config for a given bot just makes that
bot's send() calls silent no-ops — the other two keep working. _cfg() below
also falls back to the old TELEGRAM_TOP3_* keys for the "top5" bot, so the
rename doesn't require touching your existing .env — same real Telegram
bot/token, just a name that matches what it actually sends now.

XANTHUM stays read-only: this module can only send/receive TEXT messages.
Nothing here executes a command against your broker — an inbound Telegram
message can only ever trigger a read-only action (run a scan, in
telegram_listener.py), never place, modify, or cancel an order.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BOT_NAMES = ("news", "top5", "levels", "intel", "research", "bursa", "paper", "insider", "macro")

# Telegram's Bot API has no "fetch chat history" endpoint for bots — it can
# only long-poll NEW inbound updates, never re-read what it already sent. So
# the only way to show a "chat history" tab in the dashboard is to keep our
# own local log of every outbound send, right here at the one place they all
# funnel through. Capped so this can't grow forever.
LOG_PATH = Path(__file__).parent / "telegram_log.json"
LOG_CAP = 500


def _log_message(name: str, text: str, ok: bool) -> None:
    try:
        log = []
        if LOG_PATH.exists():
            try:
                log = json.loads(LOG_PATH.read_text())
            except Exception:
                log = []
        log.append({"bot": name, "text": text, "sent_at": datetime.now(timezone.utc).isoformat(), "ok": ok})
        log = log[-LOG_CAP:]
        LOG_PATH.write_text(json.dumps(log, indent=2))
    except Exception as e:
        print(f"[telegram_bridge] local log write failed (non-fatal): {e}")


def history(name: str | None = None, limit: int = 100) -> list[dict]:
    """Local send log for the dashboard's Chatbots tab — NOT fetched from
    Telegram (it can't be, see LOG_PATH's comment above); this is exactly
    what this process has sent since the log file started. `name` filters
    to one bot ('news'/'top5'/'levels'); omit for all. Newest last."""
    if not LOG_PATH.exists():
        return []
    try:
        log = json.loads(LOG_PATH.read_text())
    except Exception:
        return []
    if name:
        log = [m for m in log if m.get("bot") == name]
    return log[-limit:]


def _pair(name: str) -> tuple[str, str]:
    """The bot's own env pair, no fallback."""
    token = os.environ.get(f"TELEGRAM_{name.upper()}_BOT_TOKEN", "").strip()
    chat_id = os.environ.get(f"TELEGRAM_{name.upper()}_CHAT_ID", "").strip()
    if name == "top5" and not (token and chat_id):   # legacy "top3" keys
        token = token or os.environ.get("TELEGRAM_TOP3_BOT_TOKEN", "").strip()
        chat_id = chat_id or os.environ.get("TELEGRAM_TOP3_CHAT_ID", "").strip()
    return token, chat_id


# Bot layout (2026-10-01): top5 = Morning Scan · levels = holdings alerts + daily check-in · intel = Voices+Prediction+Serenity ·
# research = research PDFs on request · bursa = EVERYTHING Malaysia (Malaysia terminal only).
# A bot that isn't created yet falls back along this chain, so nothing is ever lost while you set bots up.
_CHAIN = {"paper": ("paper", "levels", "top5"), "bursa": ("bursa", "levels", "top5"), "intel": ("intel", "top5"), "research": ("research", "top5"),
          "news": ("news", "levels", "top5"), "insider": ("insider", "news", "levels", "top5"), "macro": ("macro", "news", "levels", "top5"), "levels": ("levels", "top5"), "top5": ("top5",)}


def _cfg(name: str) -> tuple[str, str]:
    if os.environ.get("XANTHUM_MARKET") == "MY" and not (name in ("paper", "news") and _pair(name)[0]):
        t, c = _pair("bursa")          # Malaysia terminal: every message goes to the Bursa bot
        if t and c:
            return t, c
    for n in _CHAIN.get(name, (name,)):
        t, c = _pair(n)
        if t and c:
            return t, c
    return "", ""


def configured(name: str) -> bool:
    token, chat_id = _cfg(name)
    return bool(token and chat_id)


def any_configured() -> bool:
    return any(configured(n) for n in BOT_NAMES)


_TG_MAX_CHARS = 3800  # Telegram's hard cap is 4096; leave headroom for a "(2/3)" suffix


def _chunk_text(text: str, size: int = _TG_MAX_CHARS) -> list[str]:
    """Splits on line breaks where possible so a chunk boundary doesn't land
    mid-sentence/mid-number — only hard-cuts if a single line is itself
    longer than `size` (basically never for these replies)."""
    if len(text) <= size:
        return [text]
    chunks, buf = [], ""
    for line in text.split("\n"):
        candidate = (buf + "\n" + line) if buf else line
        if len(candidate) > size and buf:
            chunks.append(buf)
            buf = line
        else:
            buf = candidate
    if buf:
        chunks.append(buf)
    return chunks


def _send_one(token: str, chat_id: str, text: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": text,
                       "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    last = None
    for attempt in range(3):          # network blips (timeouts) shouldn't silently drop an alert
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status == 200
        except Exception as e:
            last = e
            import time as _t; _t.sleep(2 * (attempt + 1))
    raise last


def _send_doc(token: str, chat_id: str, path, caption: str) -> bool:
    import uuid
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in (("chat_id", chat_id), ("caption", caption[:1000])):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{path.name}"\r\n'
                  f'Content-Type: application/pdf\r\n\r\n').encode() + path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    data = b"".join(parts)
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument", data=data, method="POST",
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status == 200
        except urllib.error.HTTPError as e:
            print(f"[telegram] sendDocument {e.code} {e.read().decode()[:200]}")
            return False
        except Exception:
            import time as _t; _t.sleep(2 * (attempt + 1))
    return False


import re as _re
import threading as _thr
_REPLY = _thr.local()          # telegram_listener marks reply threads: answers to the owner are never deduped/re-routed
_DEDUP_LOCK = _thr.Lock()
_DEDUP_PATH = Path(__file__).parent / "telegram_dedupe.json"
# 2026-10-18 owner: "Telegram so much junk — no duplicate messages, put messages into the right bot".
# Window per alert family (hours) — the same alert header (numbers ignored) on the same bot is sent once per window.
_DEDUP_RULES = [
    (r"FALLING|SURGING|GIVING BACK|touched (support|resistance)|PROFIT", 6),
    (r"you hold this|→ (SELL|TRIM|HOLD|ADD|DCA)", 12),
    (r"RED FLAG|MUST-LOOK|INSIDER|ACTIVIST|FOOTPRINT|CATALYST", 24),
    (r"BURSA BUY|BURSA WATCH|52-WEEK", 24),
    (r"POLICY RADAR|MARKET PREDICTION|MONEY ROTATION|REGIME|URGENT", 6),
]
_ALERT_START = _re.compile(r"^[^\w\s\[]")    # alerts start with an emoji/symbol; plain chat answers don't


def _norm_key(text: str) -> str:
    t = _re.sub(r"^\[[^\]]*\]\s*", "", text)
    head = (t.splitlines() or [""])[0]
    keep = _re.findall(r"\b\d{4,5}\.(?:KL|HK)\b", head)          # Bursa / HK codes are tickers, not numbers
    for i, k in enumerate(keep):
        head = head.replace(k, f"@{i}@", 1)
    head = _re.sub(r"[-+−]?\$?\d[\d.,:%]*", "#", head)
    for i, k in enumerate(keep):
        head = head.replace(f"@#@", k, 1) if f"@{i}@" not in head else head.replace(f"@{i}@", k, 1)
    return head[:160]


def _route(name: str, text: str) -> str:
    """Macro / central-bank / market-wide news has no stock in it → the macro bot, not the insider/news bots."""
    if name in ("insider", "news"):
        t = _re.sub(r"^\[[^\]]*\]\s*", "", text)
        first = t.split("\n", 1)[0]
        has_ticker = bool(_re.search(r"\$[A-Z]{1,5}(\.[A-Z]{1,2})?\b", t[:400]))
        if not has_ticker and _re.search(r"Central bank|Macro data|risk-off|MARKET PREDICTION|Fed |FOMC|CPI|inflation|"
                                         r"rates?\b|yields?|Treasury|recession|tariff", first, _re.I):
            if configured("macro"):
                return "macro"
    return name


def _is_duplicate(name: str, text: str) -> bool:
    if getattr(_REPLY, "on", False) or os.environ.get("TELEGRAM_DEDUPE", "1") == "0":
        return False
    body = _re.sub(r"^\[[^\]]*\]\s*", "", text)
    if not _ALERT_START.match(body):
        return False
    hours = 3
    first = body.split("\n", 1)[0]
    for pat, h in _DEDUP_RULES:
        if _re.search(pat, first, _re.I):
            hours = h
            break
    key = name + "|" + _norm_key(text)
    tick = _re.search(r"\$([A-Z]{1,5})\b", first)
    if name == "insider" and tick:                      # one insider/catalyst message per stock per day
        key = "insider|$" + tick.group(1)
    now = time.time()
    with _DEDUP_LOCK:
        try:
            seen = json.loads(_DEDUP_PATH.read_text())
        except Exception:
            seen = {}
        seen = {k: v for k, v in seen.items() if now - v < 48 * 3600}
        if key in seen and now - seen[key] < hours * 3600:
            return True
    _PENDING_KEY.k = key
    return False


_PENDING_KEY = _thr.local()


def _mark_sent() -> None:
    """Only a DELIVERED message blocks its repeats (a failed send must be retried, e.g. the Morning Scan)."""
    key = getattr(_PENDING_KEY, "k", None)
    _PENDING_KEY.k = None
    if not key:
        return
    with _DEDUP_LOCK:
        try:
            seen = json.loads(_DEDUP_PATH.read_text())
        except Exception:
            seen = {}
        seen[key] = time.time()
        try:
            tmp = _DEDUP_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(seen))
            os.replace(tmp, _DEDUP_PATH)
        except Exception:
            pass


# 2026-10-19 owner (final word): NO paper-trade messages on Telegram, ever. Paper trades still run and are shown on the
# dashboard (Paper Trade page / Track Record); only the Telegram messages about them are blocked, for every bot and lane.
# TELEGRAM_PAPER=1 turns them back on. Replies to the owner's own Telegram questions are never blocked.
_PAPER_NOISE = re.compile(
    r"(STOP HIT|TARGET HIT|POST-MORTEM|CLOSED \(|XANTHUM learned a rule|Paper trade opened|paper trades? filled|"
    r"BUY ZONE filled|BURSA WATCH EXIT|paper-bought|🔄 .*rotated|ROTATED|PAPER TRADE)", re.I)


# 2026-11-12 owner: "why am I still receiving director buy signals" — insider / director / 13D / footprint alerts are no
# longer SENT anywhere (Telegram, app inbox, push). The radars keep logging and grading them, and signals.py still reads
# them as evidence. Tested: insider buying alone has no edge. INSIDER_ALERTS=1 restores.
_INSIDER_NOISE = re.compile(r"INSIDER BUYING|ACTIVIST STAKE|INSIDER FOOTPRINT|DIRECTOR BUY|\(Insider buying\)|"
                            r"\(Activist stake|\(Insider footprint|INSIDER SIGNAL", re.I)


def _is_insider_noise(text: str) -> bool:
    if os.environ.get("INSIDER_ALERTS", "0") == "1":
        return False
    return bool(_INSIDER_NOISE.search("\n".join((text or "").splitlines()[:2])))


def _is_paper_noise(name: str, text: str) -> bool:
    if os.environ.get("TELEGRAM_PAPER", "0") == "1":
        return False
    if name == "paper":
        return True
    head = "\n".join((text or "").splitlines()[:2])
    return bool(_PAPER_NOISE.search(head))


# 2026-10-20 owner: these stay plain TEXT messages (they need to be read in one glance on the lock screen); every other alert
# is a XANTHUM file. URGENT RED FLAG (insider buying / activist / footprint / buy-catalyst news), the MUST-LOOK buy brief,
# and POLICY RADAR.
_TEXT_ONLY = re.compile(r"URGENT RED FLAG|MUST-LOOK|POLICY RADAR|URGENT BRIEF", re.I)


def _text_only(text: str) -> bool:
    return bool(_TEXT_ONLY.search("\n".join((text or "").splitlines()[:2])))


# 2026-10-20 owner: the Bursa bot sends 3 files a day (not one message per alert) until the market closes.
# Alerts for the "bursa" bot are queued and sent as ONE combined file at each BURSA_BATCH_TIMES slot (local MYT):
# 10:30 (first hour), 12:35 (lunch break) and 17:10 (after the close). Anything queued after the last slot goes out in the next
# day's first file. Urgent red-flag / MUST-LOOK / policy text messages are never queued. BURSA_BATCH=0 → send at once again.
_BQ_PATH = Path(__file__).parent / "telegram_queue_bursa.json"
_BQ_LOCK = _thr.Lock()
_BQ_STARTED = False
_FLUSH = _thr.local()


def _bq_load() -> dict:
    try:
        d = json.loads(_BQ_PATH.read_text())
        return d if isinstance(d, dict) else {"items": [], "flushed": {}}
    except Exception:
        return {"items": [], "flushed": {}}


def _bq_save(d: dict) -> None:
    tmp = _BQ_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    os.replace(tmp, _BQ_PATH)


def _bq_slots() -> list[str]:
    return [s.strip() for s in os.environ.get("BURSA_BATCH_TIMES", "10:30,12:35,17:10").split(",") if s.strip()]


def _bq_add(text: str) -> None:
    from datetime import datetime as _dt
    with _BQ_LOCK:
        d = _bq_load()
        d.setdefault("items", []).append({"at": _dt.now().strftime("%Y-%m-%d %H:%M"), "text": text})
        _bq_save(d)
    _bq_start()


def _bq_flush(slot_name: str = "") -> bool:
    """Send everything queued for the Bursa bot as ONE XANTHUM file."""
    from datetime import datetime as _dt
    with _BQ_LOCK:
        d = _bq_load()
        items = list(d.get("items") or [])
    if not items:
        return True
    label = ""
    parts = []
    for it in items:
        t = it.get("text") or ""
        m = _re.match(r"^\[([^\]]*)\]\s*", t)
        if m:
            label = label or m.group(0).strip()
            t = t[m.end():]
        lines = t.splitlines() or [""]
        head = _re.sub(r"^[^\w$]+", "", lines[0]).strip()
        parts.append(f"{it.get('at', '')[11:16]} · {head[:80]}:")
        parts += lines[1:]
        parts.append("")
    hour = _dt.now().hour
    when = slot_name or ("morning" if hour < 12 else "midday" if hour < 15 else "close")
    title = f"Bursa Desk — {when} update · {len(items)} alert{'s' if len(items) != 1 else ''}"
    text = (label + " " if label else "") + title + "\n\n" + "\n".join(parts)
    codes = []
    for it in items:
        for c in _re.findall(r"\b\d{4}[A-Z]?\.KL\b", (it.get("text") or "")[:300]):
            if c not in codes:
                codes.append(c)
    cap = f"XANTHUM · Bursa Desk\n{title}" + (f"\n{', '.join(codes[:12])}" if codes else "")
    pdf = None
    try:
        import tg_file
        if tg_file.enabled():
            pdf = tg_file.build("bursa", text)
    except Exception as e:
        print(f"[telegram:bursa] batch file build failed: {e!r}")
    _FLUSH.on = True
    try:
        ok = send("bursa", text, pdf=pdf, caption=cap)
    finally:
        _FLUSH.on = False
    try:   # 2026-10-25: one grouped XANTHUM-app push per Bursa file (the inbox already has each alert)
        import notify_hub
        notify_hub.bursa_batch_pushed(len(items), f"{when} update")
    except Exception:
        pass
    if ok:
        with _BQ_LOCK:
            d = _bq_load()
            sent = {(i.get("at"), i.get("text")) for i in items}
            d["items"] = [i for i in d.get("items") or [] if (i.get("at"), i.get("text")) not in sent]
            _bq_save(d)
    return ok


def _bq_loop() -> None:
    import time as _t
    from datetime import datetime as _dt
    while True:
        try:
            now = _dt.now()
            day, hm = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
            with _BQ_LOCK:
                d = _bq_load()
            done = (d.get("flushed") or {}).get(day, [])
            due = [s for s in _bq_slots() if s <= hm and s not in done]
            if due:
                slot = due[-1]
                names = {0: "morning", 1: "midday", 2: "close"}
                idx = _bq_slots().index(slot)
                if _bq_flush(names.get(idx, "")):
                    with _BQ_LOCK:
                        d = _bq_load()
                        fl = d.setdefault("flushed", {})
                        fl[day] = sorted(set(fl.get(day, []) + due))
                        d["flushed"] = {k: v for k, v in fl.items() if k >= (now.strftime("%Y-%m-") + "01") or k == day}
                        _bq_save(d)
        except Exception as e:
            print(f"[telegram:bursa] batch loop: {e!r}")
        _t.sleep(60)


def _bq_start() -> None:
    global _BQ_STARTED
    if _BQ_STARTED:
        return
    _BQ_STARTED = True
    _thr.Thread(target=_bq_loop, daemon=True, name="bursa-batch").start()


def start_bursa_batch() -> None:
    """Called at server start in the MY terminal so a queue left from before a restart is still flushed."""
    if os.environ.get("BURSA_BATCH", "1") != "0" and (_BQ_PATH.exists() or os.environ.get("XANTHUM_MARKET") == "MY"):
        _bq_start()


def send(name: str, text: str, pdf=None, caption: str | None = None) -> bool:
    """Sends via the named bot ('news'/'top5'/'levels'). Returns False (never
    raises) if that bot isn't configured or the send fails — one bot being
    unset never breaks the others.

    2026-09-18: now splits a reply longer than Telegram's ~4096-char message
    cap into multiple messages instead of silently truncating it at 4000
    chars — the chatbot's replies got noticeably longer/more detailed per
    direct instruction (real analyst-depth answers, not one-liners), so a
    single-message cap would have started cutting real analysis off
    mid-sentence."""
    if not getattr(_REPLY, "on", False) and _is_paper_noise(name, text):
        print(f"[telegram:{name}] paper-trade message blocked (TELEGRAM_PAPER=0): {text[:70]!r}")
        return True
    if not getattr(_REPLY, "on", False) and _is_insider_noise(text):
        print(f"[telegram:{name}] insider/director alert not sent (INSIDER_ALERTS=0): {text[:70]!r}")
        return True
    flushing = getattr(_FLUSH, "on", False)
    if not getattr(_REPLY, "on", False) and not flushing:
        name = _route(name, text)
        if _is_duplicate(name, text):
            print(f"[telegram:{name}] duplicate skipped: {text[:70]!r}")
            return True
    mirror = not getattr(_REPLY, "on", False) and not flushing
    token, chat_id = _cfg(name)
    try:
        import market_cfg
        if market_cfg.MARKET and not text.startswith(market_cfg.LABEL) and not text.startswith("["):
            text = f"[{market_cfg.LABEL}] {text}"
    except Exception:
        pass
    plain = _text_only(text)
    if mirror:   # 2026-10-25: mirror every alert into the XANTHUM app (inbox + push) WITH its XANTHUM file, so the app can open it
        try:
            if pdf is None and not plain:
                try:
                    import tg_file
                    if tg_file.enabled():
                        pdf = tg_file.build(name, text)
                except Exception as _fe:
                    print(f"[notify] file build failed: {_fe!r}")
            import notify_hub
            notify_hub.record(name, text, pdf=pdf)
        except Exception as _ne:
            print(f"[notify] mirror failed: {_ne!r}")
    if not (token and chat_id):
        return False
    if (name == "bursa" and not flushing and not plain and not getattr(_REPLY, "on", False)
            and os.environ.get("BURSA_BATCH", "1") != "0" and pdf is None):
        _bq_add(text)
        _mark_sent()
        print(f"[telegram:bursa] queued for the next Bursa file: {text[:70]!r}")
        return True
    # 2026-10-20 owner: every alert arrives as ONE standard XANTHUM file (tg_file.py); answers to the owner's own questions stay text.
    # Exceptions (stay text): URGENT RED FLAG / MUST-LOOK buy messages and POLICY RADAR.
    if not getattr(_REPLY, "on", False) and not plain:
        try:
            import tg_file
            if tg_file.enabled():
                pdf = pdf or tg_file.build(name, text)
                ok = _send_doc(token, chat_id, pdf, caption or tg_file.caption(name, text))
                if ok:
                    _log_message(name, text, True)
                    _mark_sent()
                    return True
                print(f"[telegram:{name}] file send failed — falling back to text")
        except Exception as e:
            print(f"[telegram:{name}] file build failed ({e!r}) — sending text")
    chunks = _chunk_text(text)
    all_ok = True
    for i, chunk in enumerate(chunks):
        piece = chunk if len(chunks) == 1 else f"{chunk}\n\n({i+1}/{len(chunks)})"
        try:
            ok = _send_one(token, chat_id, piece)
            all_ok = all_ok and ok
        except urllib.error.HTTPError as e:
            print(f"[telegram:{name}] send failed: {e.code} {e.read().decode()[:200]}")
            all_ok = False
        except Exception as e:
            print(f"[telegram:{name}] send failed: {e}")
            all_ok = False
    _log_message(name, text, all_ok)
    if all_ok:
        _mark_sent()
    else:
        _PENDING_KEY.k = None
    return all_ok


def get_updates(name: str, offset: int | None = None, timeout: int = 25) -> list[dict]:
    """Long-polls the named bot for new inbound messages (used only by the
    'top5' bot, to hear you ask for a scan). Returns [] on any failure or if
    unconfigured — never raises."""
    token, _ = _cfg(name)
    if not token:
        return []
    try:
        params = f"?timeout={timeout}"
        if offset is not None:
            params += f"&offset={offset}"
        url = f"https://api.telegram.org/bot{token}/getUpdates{params}"
        with urllib.request.urlopen(url, timeout=timeout + 10) as r:
            data = json.loads(r.read().decode())
        _fail_count[name] = 0
        return data.get("result") or []
    except urllib.error.HTTPError as e:
        if e.code == 409:
            # 409 Conflict = ANOTHER process is already long-polling this same
            # bot (usually a second copy of server.py still running). Telegram
            # only allows one. Say so clearly once a minute instead of
            # spamming the terminal every second, and back off.
            global _last_409
            now = time.time()
            if now - _last_409 > 60:
                print(f"[telegram:{name}] 409 Conflict — another XANTHUM server (or script) is already "
                      f"listening to this bot. Only one can. Run:  ps aux | grep '[s]erver.py'  and stop the "
                      f"extra copy. Sending messages still works; only listening is blocked.")
                _last_409 = now
            time.sleep(30)
            return []
        print(f"[telegram:{name}] get_updates failed: HTTP {e.code}")
        return []
    except Exception as e:
        # 2026-10-03: network down (Mac asleep / wifi off) used to return instantly -> the listener loop spun
        # thousands of times and filled the log. Back off exponentially (2s..60s), log once per minute.
        n = _fail_count.get(name, 0) + 1
        _fail_count[name] = n
        now = time.time()
        if now - _last_fail_log.get(name, 0) > 60:
            print(f"[telegram:{name}] get_updates failed ({n}x, retrying with backoff): {e}")
            _last_fail_log[name] = now
        time.sleep(min(60, 2 ** min(n, 6)))
        return []


_fail_count: dict = {}
_last_fail_log: dict = {}
_last_409 = 0.0


def format_top5(cards: list[dict]) -> str:
    if not cards:
        return "📊 XANTHUM — no clean setups in today's top scorers. NO TRADE across the board."
    lines = ["📊 XANTHUM — Top picks (on-demand)", ""]
    for c in cards[:5]:
        sizing = c.get("sizing") or {}
        qty_note = f" · {sizing.get('qty')} sh (~${sizing.get('notional')})" if sizing.get("qty") else ""
        lines.append(f"{c.get('signal')} {c.get('ticker')} — conviction {c.get('conviction')}/10{qty_note}")
        if c.get("price"):
            lines.append(f"  Entry {c.get('price')}  Stop {c.get('stop')}  T1 {c.get('target_1')}")
        if c.get("reason"):
            lines.append(f"  {c['reason'][:180]}")
        lines.append("")
    lines.append("⚠ Analysis only — not financial advice. Full detail in XANTHUM.")
    return "\n".join(lines)


_RATING_ACTION = {
    "STRONG BUY": "Direction still points UP — evidence leans toward this continuing to climb. Hold, or add if you were looking to.",
    "BUY": "Leans bullish — more likely to keep drifting up than down from here. Hold.",
    "HOLD": "Mixed evidence, no strong edge either way. Hold and keep watching — not a clean call to act on yet.",
    "SELL": "Leans bearish — more likely to drift lower than recover cleanly from here. Consider trimming.",
    "STRONG SELL": "Evidence points to further downside from here. Worth deciding now, not drifting — consider selling.",
}


def format_level_touch(ticker: str, level_type: str, price: float, level: float, review: dict) -> str:
    """Level-touch alert, now carrying the same real rating Portfolio
    Manager shows (off actual trend/RSI/support-resistance structure via
    analysis.position_review()) — not just 'a level was touched,' but the
    actual should-I-hold-or-sell read and which way it's more likely to go
    from here. Still explicitly a read, not an instruction — the decision
    stays yours, same posture as every other XANTHUM output."""
    rating = review.get("rating") or "HOLD"
    action = _RATING_ACTION.get(rating, _RATING_ACTION["HOLD"])
    top_keep = (review.get("keep") or [None])[0]
    top_concern = (review.get("concern") or [None])[0]
    lines = [
        f"🎯 {ticker} just touched {level_type} at {level:,.2f} (price now {price:,.2f}).",
        f"Rating: {rating} — {action}",
    ]
    if top_concern:
        lines.append(f"⚠ {top_concern}")
    if top_keep:
        lines.append(f"✓ {top_keep}")
    lines.append("This is a read from price structure, not an instruction — check the chart yourself before acting.")
    return "\n".join(lines)


def format_profit_protect(ticker: str, review: dict) -> str | None:
    """The 'you're up money right now but the evidence just turned against
    you — this is your window' alert. Checked on the same ~15min cadence as
    level touches (position_watcher.py), specifically so a same-day pop
    that's about to round-trip gets flagged same-day, not caught after the
    fact at the next daily digest or, worse, not until it's already a loss.

    Returns None (send nothing) if price/pnl_pct are missing — added
    2026-09-22 after a real reported bug: a NaN chart value used to sail
    straight through into the alert text ("up +6.4% right now at nan...").
    atlas_bridge.get_stock_data() now scrubs NaN to None at the source, but
    this is the second, explicit layer: a profit-protect alert with no real
    price is meaningless anyway, so it's better to visibly skip it (this
    return value + the caller checking it) than to silently rely on a
    TypeError from formatting None being caught by an outer try/except —
    the same 'never broadcast a value you can't validate' principle, made
    explicit here instead of accidental."""
    pnl_pct = review.get("pnl_pct")
    price = review.get("price")
    if price is None or pnl_pct is None:
        return None
    eng = review.get("engine")
    if eng:
        lines = [f"🧭 {ticker} → {eng['verdict']} (was {review.get('verdict_changed') or '—'}) · "
                 f"P&L {pnl_pct:+.1f}% at {price:,.2f} · engine score {eng['score']:+.2f}"]
        for x in eng.get("risk", []):
            lines.append(x)
        for x in eng.get("top_against", []):
            lines.append(f"▼ {x}")
        for x in eng.get("top_for", [])[:2]:
            lines.append(f"▲ {x}")
        lines.append("TRIM = take some off; SELL = most of the evidence has turned. Your call — XANTHUM never trades.")
        return "\n".join(lines)
    rating = review.get("rating") or "SELL"
    top_concern = (review.get("concern") or [None])[0]
    lines = [
        f"💰 {ticker} is up {pnl_pct:+.1f}% right now at {price:,.2f} — but the rating just turned {rating}.",
        "This is the kind of setup that's given back gains before: up on the day, then fading before you act.",
    ]
    if top_concern:
        lines.append(f"⚠ {top_concern}")
    lines.append("Worth locking some or all of this in now rather than waiting — a read from price structure, not an instruction.")
    return "\n".join(lines)


def format_daily_digest(reviews: list[dict]) -> str:
    """Once-a-day portfolio check-in on the 'levels' bot, covering every real
    holding regardless of whether any support/resistance level was actually
    touched today. This is the gap that let something like a slow bleed sit
    unflagged for weeks: level-touch alerts only fire when price crosses a
    specific line, so a position that just grinds lower without ever
    touching a discrete level never triggered anything, even while the
    rating itself had already turned SELL. This runs the same real rating
    (analysis.position_review(), off actual trend/RSI/structure) on every
    position once a day and says so plainly, worst-rated first."""
    if not reviews:
        return "📋 XANTHUM daily check-in — no open MooMoo positions right now."
    order = {"STRONG SELL": 0, "SELL": 1, "HOLD": 2, "BUY": 3, "STRONG BUY": 4}
    reviews = sorted(reviews, key=lambda r: order.get(r.get("rating"), 2))
    lines = ["📋 XANTHUM daily check-in — every open position, rated fresh today", ""]
    flagged = [r for r in reviews if r.get("rating") in ("SELL", "STRONG SELL")]
    for r in reviews:
        rating = r.get("rating") or "HOLD"
        mark = "🔴" if rating == "STRONG SELL" else "🟠" if rating == "SELL" else "🟢" if rating in ("BUY", "STRONG BUY") else "⚪"
        pnl = r.get("pnl_pct")
        pnl_s = f" ({pnl:+.1f}%)" if pnl is not None else ""
        label = r.get("action") or rating
        lines.append(f"{mark} {r.get('ticker')}{pnl_s} — {label}")
        top_concern = (r.get("concern") or [None])[0]
        if rating in ("SELL", "STRONG SELL") and top_concern:
            lines.append(f"   ⚠ {top_concern}")
        elif r.get("hold_note"):
            lines.append(f"   🏃 {r['hold_note']}")
        for c in (r.get("concern") or []):
            if str(c).startswith("Insiders") and c != top_concern:
                lines.append(f"   🕵 {c}")
        try:   # 2026-10-13: Street rating on every holding
            import analyst_view
            al = analyst_view.line(str(r.get("ticker")), r.get("price") or r.get("current_price"))
            if al:
                lines.append(f"   🏦 {al}")
        except Exception:
            pass
    lines.append("")
    if flagged:
        lines.append(f"{len(flagged)} position(s) rating SELL or worse today — worth a look, not a drift.")
    else:
        lines.append("Nothing rating SELL today.")
    lines.append("A daily read from price structure, not an instruction — check the chart yourself before acting.")
    return "\n".join(lines)


def format_news(ticker: str, title: str, why: str, url: str) -> str:
    return f"📰 {ticker}: {title}\n{why}\n{url}"


def format_bursa_entry(fire: dict, track_stats: dict) -> str:
    """Bursa Watch pre-earnings volume-spike ENTRY alert, added 2026-09-21
    per direct request to make this automated instead of requiring a manual
    scan. Deliberately carries the real, current win_rate() numbers inline,
    every single time — this strategy's own module docstring says there is
    NO backtest evidence of a proven edge yet (best real-date test: 50% win
    rate on n=10), so an automated "you should enter" nudge on real money
    must not read as more confident than the data actually supports. If
    track_stats['n'] < 30 this says so in the alert itself, not just in a
    dashboard tab you'd have to go check."""
    n = track_stats.get("n") or 0
    wr = track_stats.get("win_rate")
    wr_line = (f"Track record so far: {wr * 100:.0f}% win rate on {n} resolved fire(s)."
               if wr is not None else "Track record so far: no resolved fires yet.")
    confidence_note = (
        "⚠ Only a handful of resolved trades — NOT statistically proven yet. Treat as watch-and-learn, "
        "size small or skip." if n < 30 else "30+ resolved trades — becoming a real sample."
    )
    lines = [
        f"🟢 BURSA WATCH ENTRY — {fire.get('ticker')} ({fire.get('company_name', fire.get('ticker'))})",
        f"Confirmed volume spike: {fire.get('volume_ratio')}x trailing avg ({fire.get('volume_source')}), "
        f"closed up, {fire.get('days_to_earnings')} day(s) before earnings ({fire.get('earnings_date')}).",
        f"Last price: {fire.get('last_price')}",
        wr_line,
        confidence_note,
    ]
    chart = fire.get("chart_url")
    if chart:
        lines.append(chart)
    lines.append("A signal to go look, not an instruction — this system never places trades.")
    return "\n".join(lines)


def format_bursa_exit(trade: dict) -> str:
    """Bursa Watch EXIT alert — fires the moment resolve_all_pending() closes
    an open fire, either at the +10% profit target or the earnings-minus-3-
    day deadline, whichever came first. Without this, resolve_all_pending()
    only ran (and only got looked at) inside a full morning scan, so an exit
    could sit resolved-but-unseen for a day or more."""
    ret = trade.get("return_pct")
    win = trade.get("win")
    reason = {"profit_target": "hit the +10% profit target", "deadline": "hit the earnings-minus-3-day deadline"}.get(
        trade.get("exit_reason"), trade.get("exit_reason") or "exited")
    mark = "🟢" if win else "🔴"
    lines = [
        f"{mark} BURSA WATCH EXIT — {trade.get('ticker')}",
        f"{reason.capitalize()}. Entry {trade.get('entry_price')} → exit {trade.get('exit_price')} "
        f"({ret:+.2f}% after fees).",
        (f"📄 Paper trade closed too ({trade['paper_closed']:g} sh) — Paper Trade page updated."
         if trade.get("paper_closed") else
         "Model track record only — there was NO paper trade for this one (conviction < 7, or paper cap full), "
         "so the Paper Trade page won't change."),
        "Check MooMoo if you actually bought it.",
    ]
    return "\n".join(lines)
