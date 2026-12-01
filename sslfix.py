"""
macOS SSL certificate fix. Python installed on macOS often ships without a
usable system CA bundle, so any HTTPS fetch via urllib (StockTwits, Reddit
RSS, etc.) fails with CERTIFICATE_VERIFY_FAILED. Pointing the standard
SSL/requests environment variables at certifi's bundle fixes it process-wide.

Import this module FIRST, before anything that opens an HTTPS connection.
"""
import os
import logging
import warnings

# 2026-10-03: macOS gives a process only 256 open files by default. Batch price downloads (140+ tickers in
# parallel) + Telegram polling + OpenD + caches blew past it -> "[Errno 24] Too many open files", failed
# downloads, "getaddrinfo() thread failed to start", sqlite "unable to open database file", SSL CA errors and
# a flood of asyncio '_ssock' tracebacks. Raise the soft limit to the hard limit (capped at 10240) at startup.
try:
    import resource as _rs
    _soft, _hard = _rs.getrlimit(_rs.RLIMIT_NOFILE)
    _want = 10240 if _hard == _rs.RLIM_INFINITY else min(10240, _hard)
    if _soft < _want:
        _rs.setrlimit(_rs.RLIMIT_NOFILE, (_want, _hard))
except Exception:
    pass

# Quiet the noisy "Model '...' is not in the known model list" RuntimeWarning
# from TradingAgents — it's cosmetic and continues fine.
warnings.filterwarnings("ignore", message=".*not in the known model list.*")

# Silence the optional-data-source chatter (Reddit rate limits, FRED not
# configured, Polymarket timeouts). These are all non-fatal fallbacks — the
# debate runs fine without them — but they spam the terminal and make a
# healthy run look broken. Raise their log level so only real errors show.
for _noisy in (
    "tradingagents.dataflows.reddit",
    "tradingagents.dataflows.fred",
    "tradingagents.dataflows.polymarket",
    "tradingagents.dataflows.stocktwits",
    "tradingagents.dataflows.interface",
    "tradingagents.dataflows",
    "urllib3",
    "urllib3.connectionpool",
):
    logging.getLogger(_noisy).setLevel(logging.CRITICAL)

try:
    import certifi
    _bundle = certifi.where()
    os.environ.setdefault("SSL_CERT_FILE", _bundle)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", _bundle)
    # Also install as the default context so urllib picks it up even if it
    # already imported ssl before these env vars were set.
    try:
        import ssl
        ssl._create_default_https_context = lambda *a, **k: ssl.create_default_context(cafile=_bundle)
    except Exception:
        pass
except ImportError:
    # certifi not installed — nothing we can do; leave defaults in place.
    pass


# ---------------------------------------------------------------------------
# 2026-10-12 NET TRACE — macOS XProtect killed XANTHUM at 10:00:19 right after two Safe-Browsing URL lookups
# (xprotectd log), but hides the URL. Every outbound HTTP(S) request is now appended (time to the millisecond,
# thread, method, host+path, no query string / no headers / no secrets) to net_trace.log in the terminal folder,
# so after the next kill the last lines show exactly what was being fetched. NET_TRACE=0 turns it off.
# ---------------------------------------------------------------------------
def _install_net_trace():
    if os.environ.get("NET_TRACE", "1") == "0":
        return
    import threading as _th
    import time as _t
    from datetime import datetime as _dt
    path = os.path.join(os.getcwd(), "net_trace.log")
    lock = _th.Lock()

    def _w(method, url):
        try:
            import re as _re
            u = _re.sub(r"/bot[0-9]+:[A-Za-z0-9_-]+", "/bot<token>", str(url).split("?", 1)[0])[:200]   # never log bot tokens
            line = f"{_dt.now().strftime('%H:%M:%S.%f')[:-3]} {_th.current_thread().name[:18]:18} {method} {u}\n"
            with lock:
                if os.path.exists(path) and os.path.getsize(path) > 5_000_000:
                    os.replace(path, path + ".1")
                with open(path, "a") as f:
                    f.write(line)
        except Exception:
            pass
    try:
        import http.client as _hc
        _orig = _hc.HTTPConnection.putrequest

        def putrequest(self, method, url, *a, **k):
            scheme = "https" if (isinstance(self, _hc.HTTPSConnection) or getattr(self, "port", None) == 443) else "http"
            _w(method, f"{scheme}://{self.host}{url}")
            return _orig(self, method, url, *a, **k)
        _hc.HTTPConnection.putrequest = putrequest
    except Exception:
        pass
    try:
        from curl_cffi import requests as _cr            # yfinance's HTTP client (does not use http.client)
        _orig2 = _cr.Session.request

        def request(self, method, url, *a, **k):
            _w(method, url)
            return _orig2(self, method, url, *a, **k)
        _cr.Session.request = request
    except Exception:
        pass
    _ = _t


_install_net_trace()


def _install_exec_trace():
    """2026-10-12: XProtect says 'scripted malware execution … path=(none)' = an in-memory script (sh -c / python -c /
    osascript -e …) was run. Every process this Python starts is now written to net_trace.log as EXEC with its argv
    (via sys.audit hooks: subprocess.Popen, os.system, os.posix_spawn, os.exec, os.startfile, webbrowser.open)."""
    if os.environ.get("NET_TRACE", "1") == "0":
        return
    import sys
    import threading as _th
    from datetime import datetime as _dt
    path = os.path.join(os.getcwd(), "net_trace.log")
    watch = {"subprocess.Popen", "os.system", "os.posix_spawn", "os.exec", "os.spawn", "os.startfile",
             "webbrowser.open", "os.fork", "os.forkpty", "pty.spawn"}

    def hook(event, args):
        if event not in watch:
            return
        try:
            a = repr(args)[:400]
            with open(path, "a") as f:
                f.write(f"{_dt.now().strftime('%H:%M:%S.%f')[:-3]} {_th.current_thread().name[:18]:18} EXEC {event} {a}\n")
        except Exception:
            pass
    try:
        sys.addaudithook(hook)
    except Exception:
        pass


_install_exec_trace()
