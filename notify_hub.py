"""
notify_hub.py — XANTHUM's own notifications (2026-10-25, owner: "an app of XANTHUM that sends notifications, like
Telegram"). Telegram keeps running; this is a second channel.

1. INBOX  — every alert telegram_bridge.send() lets through (same dedupe / routing / paper-noise rules, never the
            owner's own chat replies) is recorded ONCE in a shared inbox file next to the code (all three terminals
            write to it, file-locked) → GET /api/notifications, bell + inbox panel in the web app.
2. PUSH   — Web Push (the standard behind "Allow notifications" in Chrome / Safari / Edge and the iPhone home-screen
            app, iOS 16.4+) straight from XANTHUM — no Google/Apple/third-party account, no extra package: VAPID
            (ES256 JWT) + RFC 8291 aes128gcm payload encryption are implemented here with `cryptography`, which is
            already in the venv. Keys are created on first use (push_vapid.json, private — never sent anywhere).
            Subscriptions: push_subs.json. A subscription that the push service says is gone (404/410) is removed.
   Works on the Mac at http://localhost:8777 right away. A phone needs the app over HTTPS (Tailscale — see PHONE.md),
   then Share → Add to Home Screen → open it → tap the bell → "Turn on".
Bursa alerts: the inbox gets each one at once; the push is grouped like the Telegram Bursa file (one push per batch).
NOTIFY=0 turns the whole hub off · NOTIFY_PUSH=0 keeps the inbox but sends no pushes.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

CODE = Path(__file__).resolve().parent            # shared by the US / MY / HK terminals (they symlink this file)
INBOX = CODE / "notifications.json"
SUBS = CODE / "push_subs.json"
VAPID = CODE / "push_vapid.json"
LOCK = CODE / ".notify.lock"
MAX_ITEMS = 600

DESK = {"top5": "Morning Scan", "news": "News Desk", "levels": "Holdings Watch", "intel": "Voices & Prediction",
        "research": "Research", "bursa": "Bursa Desk", "insider": "Insider Desk", "macro": "Macro Desk", "paper": "Paper"}
PREFS = CODE / "push_prefs.json"
# what a notification can be about (2026-10-27 owner: "I only want Morning Scan + Urgent pushed; the rest I open myself")
KINDS = [("scan", "Morning Scan"), ("urgent", "Urgent red flags"), ("earnings", "Earnings (reports & gaps)"), ("holdings", "My holdings (falling / surging)"),
         ("macro", "Macro & market"), ("news", "News & daily newsletter"), ("voices", "Voices & predictions"),
         ("insider", "Insider buying (non-urgent)"), ("bursa", "Bursa Desk"), ("research", "Research reports")]
DEFAULT_ON = {"scan": True, "urgent": True}
_BOTKIND = {"top5": "scan", "levels": "holdings", "macro": "macro", "news": "news", "intel": "voices", "insider": "insider",
            "bursa": "bursa", "research": "research"}
_URGENT = re.compile(r"URGENT RED FLAG|MUST-LOOK|MUST LOOK|URGENT BRIEF", re.I)
_EARN = re.compile(r"EARNINGS", re.I)      # 2026-11-03 owner: earnings alerts are their own tab, mutable, never "urgent"
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]+")


def _on() -> bool:
    return os.environ.get("NOTIFY", "1") != "0"


@contextmanager
def _locked():
    LOCK.touch(exist_ok=True)
    with open(LOCK, "r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _w(p: Path, obj) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, default=str))
    os.replace(tmp, p)


def _market() -> str:
    return os.environ.get("XANTHUM_MARKET", "US") or "US"


def _title_body(text: str) -> tuple[str, str]:
    lines = [l.strip() for l in str(text).splitlines() if l.strip()]
    if not lines:
        return "XANTHUM", ""
    t = _EMOJI.sub("", lines[0]).strip(" ·—-") or "XANTHUM alert"
    t = re.sub(r"^\[[^\]]{1,12}\]\s*", "", t)          # drop the "[🇺🇸 US]" market prefix
    body = " ".join(_EMOJI.sub("", l).strip() for l in lines[1:4])
    return t[:110], body[:240]


def _tickers(text: str) -> list[str]:
    out = re.findall(r"\$([A-Z]{1,5}(?:\.[A-Z]{1,2})?)\b", text) + re.findall(r"\b(\d{4}\.KL)\b", text)
    seen = []
    for t in out:
        if t not in seen:
            seen.append(t)
    return seen[:5]


# ─────────────── inbox ───────────────
def kind_of(bot: str, text: str) -> str:
    head = " ".join(str(text).splitlines()[:3])
    if _URGENT.search(head):
        return "urgent"
    if _EARN.search(head):
        return "earnings"
    return _BOTKIND.get(bot, "news")


def prefs() -> dict:
    p = _j(PREFS, None)
    on = dict(DEFAULT_ON) if not isinstance(p, dict) else {k: bool(v) for k, v in p.items()}
    return {"kinds": [{"id": k, "label": l, "on": bool(on.get(k, False))} for k, l in KINDS]}


def set_prefs(kinds: dict) -> dict:
    with _locked():
        _w(PREFS, {k: bool(v) for k, v in (kinds or {}).items() if k in dict(KINDS)})
    return prefs()


def wants(kind: str) -> bool:
    return any(x["id"] == kind and x["on"] for x in prefs()["kinds"])


def record(bot: str, text: str, pdf=None, push: bool = True) -> dict | None:
    """Called by telegram_bridge.send for every alert it lets through. Never raises."""
    if not _on() or not text:
        return None
    try:
        title, body = _title_body(text)
        kind = kind_of(bot, text)
        item = {"id": hashlib.sha1(f"{time.time()}{bot}{text[:200]}".encode()).hexdigest()[:12],
                "at": datetime.now().isoformat(timespec="seconds"), "bot": bot, "kind": kind,
                "desk": "Urgent" if kind == "urgent" else ("Earnings" if kind == "earnings" else DESK.get(bot, bot.title())),
                "market": _market(), "title": title, "body": body, "text": str(text)[:6000],
                "tickers": _tickers(str(text)), "pdf": str(pdf) if pdf else None, "read": False}
        with _locked():
            items = _j(INBOX, [])
            items.append(item)
            _w(INBOX, items[-MAX_ITEMS:])
        if push and wants(kind) and os.environ.get("NOTIFY_PUSH", "1") != "0" and not (bot == "bursa" and os.environ.get("BURSA_BATCH", "1") != "0"):
            threading.Thread(target=push_all, args=(f"{item['desk']} · {title}", body or title),
                             kwargs={"tag": item["id"], "url": f"/?inbox={item['id']}"}, daemon=True).start()
        return item
    except Exception as e:
        print(f"[notify] record failed: {e!r}")
        return None


def bursa_batch_pushed(n: int, label: str) -> None:
    """telegram_bridge calls this when it flushes the batched Bursa file → one grouped push."""
    if _on() and n and wants("bursa") and os.environ.get("NOTIFY_PUSH", "1") != "0":
        threading.Thread(target=push_all, args=(f"Bursa Desk · {label}", f"{n} Bursa alert(s) — open the inbox"),
                         kwargs={"tag": f"bursa-{int(time.time())}", "url": "/?inbox=bursa"}, daemon=True).start()


def items(since: str = "", limit: int = 120, market: str = "") -> dict:
    allx = _j(INBOX, [])
    if market:
        allx = [x for x in allx if x.get("market") == market]
    unread = sum(1 for x in allx if not x.get("read"))
    if since:
        allx = [x for x in allx if x.get("at", "") > since]
    return {"items": list(reversed(allx[-limit:])), "unread": unread, "push": push_status()}


def mark_read(ids: list | None = None) -> int:
    with _locked():
        allx = _j(INBOX, [])
        n = 0
        for x in allx:
            if (ids is None or x.get("id") in ids) and not x.get("read"):
                x["read"] = True
                n += 1
        _w(INBOX, allx)
    return n


# ─────────────── Web Push (VAPID + RFC 8291) ───────────────
def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _keys():
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    k = _j(VAPID, {})
    if not k.get("private"):
        priv = ec.generate_private_key(ec.SECP256R1())
        k = {"private": _b64u(priv.private_numbers().private_value.to_bytes(32, "big")),
             "public": _b64u(priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)),
             "created": datetime.now().isoformat(timespec="seconds")}
        _w(VAPID, k)
        try:
            os.chmod(VAPID, 0o600)
        except Exception:
            pass
    priv = ec.derive_private_key(int.from_bytes(_unb64u(k["private"]), "big"), ec.SECP256R1())
    return priv, k["public"]


def public_key() -> str:
    return _keys()[1]


def _vapid_header(endpoint: str) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    priv, pub = _keys()
    u = urlparse(endpoint)
    hdr = _b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                               "sub": os.environ.get("PUSH_CONTACT", "mailto:xanthum@example.com")}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(priv.sign(f"{hdr}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    jwt = f"{hdr}.{claims}.{_b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={pub}"


def encrypt(payload: bytes, p256dh: str, auth: str, _salt: bytes | None = None, _as_priv=None) -> bytes:
    """RFC 8291 aes128gcm body for one push message."""
    import hmac as _h
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ua_pub_b = _unb64u(p256dh)
    auth_b = _unb64u(auth)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_b)
    as_priv = _as_priv or ec.generate_private_key(ec.SECP256R1())
    as_pub_b = as_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = as_priv.exchange(ec.ECDH(), ua_pub)
    hm = lambda k, m: _h.new(k, m, hashlib.sha256).digest()  # noqa: E731
    prk_key = hm(auth_b, secret)
    ikm = hm(prk_key, b"WebPush: info\x00" + ua_pub_b + as_pub_b + b"\x01")
    salt = _salt or os.urandom(16)
    prk = hm(salt, ikm)
    cek = hm(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = hm(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    ct = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub_b)]) + as_pub_b + ct


def subscribe(sub: dict, device: str = "") -> int:
    if not (sub.get("endpoint") and (sub.get("keys") or {}).get("p256dh") and (sub.get("keys") or {}).get("auth")):
        raise ValueError("bad subscription")
    with _locked():
        subs = [s for s in _j(SUBS, []) if s.get("endpoint") != sub["endpoint"]]
        subs.append({"endpoint": sub["endpoint"], "keys": sub["keys"], "device": device[:80],
                     "added": datetime.now().isoformat(timespec="seconds")})
        _w(SUBS, subs)
    return len(subs)


def unsubscribe(endpoint: str) -> int:
    with _locked():
        subs = [s for s in _j(SUBS, []) if s.get("endpoint") != endpoint]
        _w(SUBS, subs)
    return len(subs)


def push_status() -> dict:
    subs = _j(SUBS, [])
    return {"devices": len(subs), "on": os.environ.get("NOTIFY_PUSH", "1") != "0",
            "names": [s.get("device") or urlparse(s.get("endpoint", "")).netloc for s in subs]}


def push_all(title: str, body: str, url: str = "/", tag: str = "") -> dict:
    import requests
    subs = _j(SUBS, [])
    if not subs:
        return {"sent": 0, "gone": 0}
    payload = json.dumps({"title": title[:120], "body": body[:240], "url": url, "tag": tag or str(int(time.time()))}).encode()
    sent, gone, errs = 0, [], []
    for s in subs:
        try:
            r = requests.post(s["endpoint"], data=encrypt(payload, s["keys"]["p256dh"], s["keys"]["auth"]), timeout=10,
                              headers={"Authorization": _vapid_header(s["endpoint"]), "Content-Encoding": "aes128gcm",
                                       "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "high"})
            if r.status_code in (404, 410):
                gone.append(s["endpoint"])
            elif r.status_code >= 300:
                errs.append(f"{r.status_code} {r.text[:80]}")
            else:
                sent += 1
        except Exception as e:
            errs.append(repr(e)[:80])
    for ep in gone:
        unsubscribe(ep)
    if errs:
        print(f"[notify] push errors: {errs[:3]}")
    return {"sent": sent, "gone": len(gone), "errors": errs[:3]}
