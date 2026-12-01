"""
bursa_universe.py — the WHOLE Bursa (Main + ACE) instead of 25 hand-picked mid-caps (2026-10-01).

Stage 0  seed list : SMFA's public stock_code_table.csv (github.com/kj-lai/SMFA, ~800 codes) refreshed weekly,
                     + the original watchlist. REITs/trusts dropped. Names/codes that Yahoo can't price are
                     silently dropped (the seed is old: delistings / new listings drift — see note below).
Stage 1  cheap scan: ONE batched Yahoo download (3 months of daily bars) for every ticker, no LLM, no per-ticker
                     web calls. Flags the volume trigger: today >= 2x its 20-day avg with a green close, OR the
                     last-5-day avg >= 1.5x the prior 20 days. Cached 4h.
Stage 2  full check: only the flagged names go through pre_earnings_watch (report date, financials, ownership,
                     technicals, OpenD data...). Costs: zero Claude tokens — all free data.

Note: new listings after the seed list was made won't appear until the seed is refreshed upstream; add them to
bursa_extra_codes.json (a plain JSON list like ["0301", "03032"]) and they're picked up next run.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
SEED_URL = "https://raw.githubusercontent.com/kj-lai/SMFA/master/stock_code_table.csv"
UNI_FILE = HERE / "bursa_universe.json"
SCREEN_FILE = HERE / "bursa_screen.json"
EXTRA_FILE = HERE / "bursa_extra_codes.json"
UNI_TTL = 7 * 86400
SCREEN_TTL = 4 * 3600
MIN_TURNOVER_RM = 20_000      # stage-1 floor: ignore dead stocks (alerts still WARN below RM150k)
MAX_CANDIDATES = 40


def _jload(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


DEAD_FILE = HERE / "bursa_dead_codes.json"


def _mark_dead(codes: list) -> None:
    """2026-10-25: ~340 'possibly delisted' lines per scan in the MY log — the old SMFA seed still lists delisted codes.
    A code with NO Yahoo data on 2 different days is skipped for 14 days (then re-tried)."""
    if not codes:
        return
    d = _jload(DEAD_FILE, {})
    today = time.strftime("%Y-%m-%d")
    for c in codes:
        days = set(d.get(c, {}).get("days", []))
        days.add(today)
        d[c] = {"days": sorted(days)[-5:], "last": today}
    DEAD_FILE.write_text(json.dumps(d))


def _dead_now() -> set:
    d = _jload(DEAD_FILE, {})
    cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - 14 * 86400))
    return {c for c, v in d.items() if len(v.get("days", [])) >= 2 and v.get("last", "") >= cut}


def universe(force: bool = False) -> dict:
    """{code: name}. Weekly refresh from the seed CSV; falls back to the cached copy / original watchlist."""
    cached = _jload(UNI_FILE, {})
    if cached.get("codes") and not force and time.time() - cached.get("ts", 0) < UNI_TTL:
        dead = _dead_now()
        return {k: v for k, v in cached["codes"].items() if k not in dead}
    codes: dict = {}
    try:
        raw = urllib.request.urlopen(urllib.request.Request(SEED_URL, headers={"User-Agent": "xanthum"}), timeout=20).read().decode()
        for line in raw.splitlines()[1:]:
            code, _, name = line.partition(",")
            code = code.strip()
            if not re.fullmatch(r"\d{4}", code):
                continue
            if re.search(r"REAL ESTATE INVESTMENT TRUST|\bREIT\b|\bTRUST\b", name.upper()):
                continue
            codes[code] = name.strip()
    except Exception as e:
        print(f"[bursa_universe] seed download failed ({e!r}) — using cache/fallback")
        codes = cached.get("codes") or {}
    # 2026-10-24: the SMFA seed is years old → ~410 listed Bursa stocks were missing (Foodie Media 0382, listed after
    # the seed, flew +19% on its FY2026 results and XANTHUM never saw it). Merge every Malaysian equity Yahoo's
    # screener knows (one paged call, ~1,080 symbols); plain 4-digit codes only (no warrants / stapled / REIT units).
    try:
        import yfinance as yf
        from yfinance import EquityQuery
        q, off = EquityQuery("eq", ["region", "my"]), 0
        while off < 4000:
            qs = (yf.screen(q, offset=off, size=250, sortField="intradaymarketcap", sortAsc=False) or {}).get("quotes", [])
            for x in qs:
                sym = str(x.get("symbol", ""))
                code = sym[:-3] if sym.endswith(".KL") else ""
                name = x.get("longName") or x.get("shortName") or ""
                if re.fullmatch(r"\d{4}", code) and not re.search(r"REAL ESTATE INVESTMENT TRUST|\bREIT\b|\bTRUST\b", name.upper()):
                    codes.setdefault(code, name)
            if len(qs) < 250:
                break
            off += 250
    except Exception as e:
        print(f"[bursa_universe] Yahoo MY screener failed ({e!r}) — seed list only")
    try:
        import scanner
        for t in scanner.MY_MIDCAP_UNIVERSE:
            codes.setdefault(t.replace(".KL", ""), "")
    except Exception:
        pass
    for c in _jload(EXTRA_FILE, []):
        codes.setdefault(str(c).zfill(4), "")
    if codes:
        UNI_FILE.write_text(json.dumps({"ts": time.time(), "codes": codes}))
    dead = _dead_now()
    return {k: v for k, v in codes.items() if k not in dead}


def screen(force: bool = False, progress=None) -> dict:
    """Stage 1. Returns {"ts", "scanned", "candidates": [{ticker,name,today_x,last5_x,turnover_rm,price,green}]}."""
    cached = _jload(SCREEN_FILE, {})
    if cached.get("candidates") is not None and not force and time.time() - cached.get("ts", 0) < SCREEN_TTL:
        return cached
    import yfinance as yf
    uni = universe()
    tickers = [f"{c}.KL" for c in uni]
    out, scanned, dead = [], 0, []
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        if progress:
            progress(f"Bursa stage-1 scan {i}/{len(tickers)}")
        try:
            df = yf.download(chunk, period="3mo", interval="1d", group_by="ticker", auto_adjust=False,
                             progress=False, threads=True)
        except Exception as e:
            print(f"[bursa_universe] batch {i} failed: {e!r}")
            continue
        for tk in chunk:
            try:
                d = df[tk].dropna(subset=["Close", "Volume"]) if len(chunk) > 1 else df.dropna(subset=["Close", "Volume"])
                if len(d) == 0:
                    dead.append(tk.replace(".KL", ""))
                if len(d) < 30:
                    continue
                scanned += 1
                c, v, o = d["Close"].astype(float), d["Volume"].astype(float), d["Open"].astype(float)
                avg20 = float(v.iloc[-21:-1].mean())
                if avg20 <= 0:
                    continue
                today_x = float(v.iloc[-1]) / avg20
                last5_x = float(v.iloc[-5:].mean()) / (float(v.iloc[-25:-5].mean()) or 1.0)
                turnover = float((c * v).iloc[-20:].mean())
                green = bool(c.iloc[-1] > o.iloc[-1])
                if turnover < MIN_TURNOVER_RM or float(c.iloc[-1]) < 0.05:
                    continue
                if (today_x >= 2.0 and green) or last5_x >= 1.5:
                    out.append({"ticker": tk, "name": uni.get(tk.replace(".KL", ""), ""), "today_x": round(today_x, 2),
                                "last5_x": round(last5_x, 2), "turnover_rm": round(turnover), "price": round(float(c.iloc[-1]), 4),
                                "green": green})
            except Exception:
                continue
    _mark_dead(dead)
    out.sort(key=lambda r: -max(r["last5_x"], r["today_x"]))
    res = {"ts": time.time(), "scanned": scanned, "total": len(tickers), "candidates": out}
    SCREEN_FILE.write_text(json.dumps(res))
    return res


def candidates(max_n: int = MAX_CANDIDATES) -> list[str]:
    try:
        return [r["ticker"] for r in screen()["candidates"][:max_n]]
    except Exception as e:
        print(f"[bursa_universe] screen failed (non-fatal): {e!r}")
        return []


if __name__ == "__main__":
    t0 = time.time()
    u = universe(force=True)
    print("universe:", len(u), "codes")
    r = screen(force=True)
    print(f"scanned {r['scanned']}/{r['total']} in {time.time()-t0:.0f}s, {len(r['candidates'])} stage-1 candidates")
    for x in r["candidates"][:15]:
        print(x)
