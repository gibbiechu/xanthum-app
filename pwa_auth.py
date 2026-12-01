"""
pwa_auth.py — phone-app MVP layer (2026-10-03).

1. INSTALLABLE APP (PWA): /manifest.webmanifest, /sw.js, /icon-192.png, /icon-512.png. On a phone: open the
   XANTHUM address, then "Add to Home Screen" (iPhone: Share -> Add to Home Screen; Android: menu -> Install app).
   It opens full-screen with its own icon, like a native app. It still needs the Mac running (see PHONE.md).
2. LOGIN: set XANTHUM_ACCESS_TOKEN in .env. When set, EVERY route except the login page / app icons needs the
   token (cookie, set once at /login, lasts a year; or an `Authorization: Bearer` / `X-Access-Token` header).
   Not set = open, as before (fine for localhost-only). The server never places orders either way.
"""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent
COOKIE = "xanthum_token"

_PUBLIC = {"/login", "/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png", "/logo.png", "/favicon.png"}

_LOGIN = """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0a0c10"><title>XANTHUM — sign in</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0a0c10;color:#e8eaed;
font-family:-apple-system,Inter,sans-serif}form{width:min(340px,86vw);display:flex;flex-direction:column;gap:12px;text-align:center}
img{width:72px;margin:0 auto}input,button{padding:14px;border-radius:10px;border:1px solid #2a2f3a;background:#141821;color:#fff;font-size:16px}
button{background:#5b6cff;border:0;font-weight:600}.e{color:#ff6b6b;font-size:14px;min-height:18px}</style></head><body>
<form method="POST" action="/login"><img src="/icon-192.png" alt=""><h2 style="margin:0">XANTHUM</h2>
<input type="password" name="token" placeholder="Access token" autofocus autocomplete="current-password">
<div class="e">__ERR__</div><button type="submit">Sign in</button></form></body></html>"""

_MANIFEST = {
    "name": "XANTHUM", "short_name": "XANTHUM", "description": "AI investment terminal — signals, research, paper trades",
    "start_url": "/", "scope": "/", "display": "standalone", "background_color": "#0a0c10", "theme_color": "#0a0c10",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}],
}

# Minimal service worker: makes the app installable. Deliberately NO offline caching of data — stale prices/signals
# on a trading screen are worse than an error, so every request goes to the network.
# 2026-10-25: + Web Push (notify_hub.py) — show the alert, tap opens XANTHUM at the inbox.
_SW = """self.addEventListener('install',e=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{});
self.addEventListener('push',e=>{let d={};try{d=e.data?e.data.json():{}}catch(_){d={title:'XANTHUM',body:e.data?e.data.text():''}}
 e.waitUntil(self.registration.showNotification(d.title||'XANTHUM',{body:d.body||'',tag:d.tag||undefined,icon:'/icon-192.png',
 badge:'/icon-192.png',data:{url:d.url||'/'},renotify:!!d.tag}));});
self.addEventListener('notificationclick',e=>{e.notification.close();const u=(e.notification.data&&e.notification.data.url)||'/';
 e.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(ws=>{for(const w of ws){if('focus' in w){w.postMessage({inbox:u});return w.focus();}}
 return clients.openWindow(u);}));});
"""


def _token() -> str:
    return (os.environ.get("XANTHUM_ACCESS_TOKEN") or "").strip()


def _cookie_val(h) -> str:
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return ""


def _authed(h) -> bool:
    t = _token()
    if not t:
        return True
    given = _cookie_val(h)
    auth = h.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        given = given or auth[7:].strip()
    given = given or (h.headers.get("X-Access-Token") or "")
    return bool(given) and hmac.compare_digest(given.encode(), t.encode())


def _redirect(h, where: str, cookie: str | None = None) -> None:
    h.send_response(303)
    if cookie:
        h.send_header("Set-Cookie", cookie)
    h.send_header("Location", where)
    h.send_header("Content-Length", "0")
    h.end_headers()


def handle(h, method: str) -> bool:
    """Call at the top of do_GET / do_POST. Returns True if the request was fully handled here."""
    path = h.path.split("?")[0]
    if method == "GET":
        if path == "/manifest.webmanifest":
            h._send(200, json.dumps(_MANIFEST).encode(), "application/manifest+json")
            return True
        if path == "/sw.js":
            h._send(200, _SW.encode(), "application/javascript")
            return True
        if path in ("/icon-192.png", "/icon-512.png"):
            p = ROOT / path.lstrip("/")
            if p.exists():
                h._send(200, p.read_bytes(), "image/png")
            else:
                h._json({"error": "not found"}, 404)
            return True
        if path == "/login":
            h._send(200, _LOGIN.replace("__ERR__", "").encode(), "text/html; charset=utf-8")
            return True
    if method == "POST" and path == "/login":
        n = int(h.headers.get("Content-Length", 0) or 0)
        form = parse_qs((h.rfile.read(n) if n else b"").decode())
        given = (form.get("token") or [""])[0]
        t = _token()
        if t and hmac.compare_digest(given.encode(), t.encode()):
            _redirect(h, "/", f"{COOKIE}={t}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict")
        else:
            h._send(401, _LOGIN.replace("__ERR__", "Wrong token").encode(), "text/html; charset=utf-8")
        return True
    # ---- gate everything else ----
    if path not in _PUBLIC and not _authed(h):
        if method == "GET" and (path in ("/", "/index.html") or "text/html" in (h.headers.get("Accept") or "")):
            _redirect(h, "/login")
        else:
            h._json({"error": "unauthorized — sign in at /login"}, 401)
        return True
    return False
