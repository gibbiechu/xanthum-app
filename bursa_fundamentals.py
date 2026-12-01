"""
bursa_fundamentals.py — the "Internal Earnings Financial Analyst" for Bursa Watch (2026-10-01).

Owner's logic: before a mid-cap reports, look at its OWN numbers. Is profit growing?
Is revenue growing? Is the next report likely to beat last quarter / the same quarter
last year? Stocks with improving financials going into a report are the ones worth
buying BEFORE the report — volume spikes alone (the old rule) never fired and never
looked at the business.

Data: yfinance quarterly income statement (real reported quarters). Nothing invented.
The "expectation" for the next report is a TREND EXTRAPOLATION of the company's own
recent year-on-year growth — not analyst consensus (no free consensus for Bursa).
Say so wherever it is shown. History, not a guarantee.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

CACHE = Path(__file__).parent / "bursa_fundamentals_cache.json"
TTL_S = 12 * 3600


def _load() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def _row(df, names):
    for n in names:
        if n in df.index:
            return df.loc[n]
    return None


def _growth(new, old):
    try:
        if old is None or new is None or old == 0:
            return None
        return (new - old) / abs(old) * 100
    except Exception:
        return None


def analyze(ticker: str, use_cache: bool = True) -> dict:
    """Quarterly profit/revenue trend + a plain verdict. Always returns a dict."""
    tk = ticker.upper()
    cache = _load()
    hit = cache.get(tk)
    if use_cache and hit and time.time() - hit.get("ts", 0) < TTL_S:
        return hit["data"]
    out = {"ticker": tk, "grade": "UNKNOWN", "score": 0, "points": [], "quarters": []}
    try:
        import yfinance as yf
        q = yf.Ticker(tk).quarterly_income_stmt
        if q is None or q.empty:
            out["note"] = "no quarterly statements available"
            return out
        q = q.sort_index(axis=1)  # oldest -> newest
        rev = _row(q, ["Total Revenue", "Operating Revenue"])
        ni = _row(q, ["Net Income Common Stockholders", "Net Income", "Net Income From Continuing Operation Net Minority Interest"])
        if ni is None:
            out["note"] = "no net-income line"
            return out
        cols = list(q.columns)
        qs = []
        for i, c in enumerate(cols):
            qs.append({"period": str(c)[:10],
                       "revenue": float(rev[c]) if rev is not None and rev[c] == rev[c] else None,
                       "net_income": float(ni[c]) if ni[c] == ni[c] else None})
        out["quarters"] = qs[-6:]
        if len(qs) < 5:
            out["note"] = "fewer than 5 quarters of history — can't compare year-on-year"
            return out
        last, prev, yago = qs[-1], qs[-2], qs[-5]
        yoy_np = _growth(last["net_income"], yago["net_income"])
        qoq_np = _growth(last["net_income"], prev["net_income"])
        yoy_rev = _growth(last["revenue"], yago["revenue"])
        prev_yoy_np = _growth(prev["net_income"], qs[-6]["net_income"]) if len(qs) >= 6 else None
        margin = lambda x: (x["net_income"] / x["revenue"] * 100) if x["net_income"] is not None and x["revenue"] else None
        m_now, m_ago = margin(last), margin(yago)
        out.update(period=last["period"], net_income=last["net_income"], revenue=last["revenue"],
                   profit_yoy=None if yoy_np is None else round(yoy_np, 1),
                   profit_qoq=None if qoq_np is None else round(qoq_np, 1),
                   revenue_yoy=None if yoy_rev is None else round(yoy_rev, 1),
                   margin_now=None if m_now is None else round(m_now, 1),
                   margin_year_ago=None if m_ago is None else round(m_ago, 1))
        s, pts = 0, []
        if last["net_income"] is not None and last["net_income"] < 0:
            s -= 2; pts.append("latest quarter is a LOSS")
        if yoy_np is not None:
            if yoy_np >= 300: s += 2; pts.append(f"profit up {yoy_np:.0f}% year-on-year (off a very small base — treat the % with caution)")
            elif yoy_np >= 15: s += 2; pts.append(f"profit up {yoy_np:.0f}% vs same quarter last year")
            elif yoy_np > 0: s += 1; pts.append(f"profit up {yoy_np:.0f}% year-on-year")
            elif yoy_np <= -15: s -= 2; pts.append(f"profit DOWN {abs(yoy_np):.0f}% year-on-year")
            else: pts.append(f"profit down {abs(yoy_np):.0f}% year-on-year")
        if yoy_rev is not None:
            if yoy_rev >= 10: s += 2; pts.append(f"revenue up {yoy_rev:.0f}% year-on-year")
            elif yoy_rev > 0: s += 1; pts.append(f"revenue up {yoy_rev:.0f}% year-on-year")
            else: s -= 1; pts.append(f"revenue DOWN {abs(yoy_rev):.0f}% year-on-year")
        if qoq_np is not None and qoq_np > 0:
            s += 1; pts.append(f"profit up {qoq_np:.0f}% vs the previous quarter")
        if yoy_np is not None and prev_yoy_np is not None and yoy_np > prev_yoy_np and yoy_np > 0:
            s += 1; pts.append("year-on-year profit growth is accelerating")
        if m_now is not None and m_ago is not None and m_now > m_ago:
            s += 1; pts.append(f"profit margin widened ({m_ago:.1f}% → {m_now:.1f}%)")
        out["score"], out["points"] = s, pts
        out["grade"] = "STRONG" if s >= 5 else "OK" if s >= 3 else "WEAK"
        # Expectation for the NEXT report = the company's own trend (not consensus).
        if out["grade"] == "STRONG" and (qoq_np or 0) >= 0:
            out["expectation"] = "Next report likely to show growth if the trend holds (own-trend estimate, not analyst consensus)."
        elif out["grade"] == "WEAK":
            out["expectation"] = "Trend does not point to a strong report."
        else:
            out["expectation"] = "Mixed — no clear edge from the financials."
    except Exception as e:
        out["note"] = f"fundamentals unavailable ({e!r})"
        return out
    cache[tk] = {"ts": time.time(), "data": out}
    try:
        CACHE.write_text(json.dumps(cache))
    except Exception:
        pass
    return out


# ── ownership: who controls the stock? (owner rule 2026-10-01) ─────────────
OWN_CACHE = Path(__file__).parent / "bursa_ownership_cache.json"


def ownership(ticker: str) -> dict:
    """Market cap + insider/institution holding %, from yfinance (real, may lag).
    Small family-controlled firms: insiders hold most shares, so a volume surge is far
    more likely to be informed. Big fund-held firms: institutions already move the price,
    so volume tells you little about the report. Cached 24h."""
    tk = ticker.upper()
    try:
        cache = json.loads(OWN_CACHE.read_text())
    except Exception:
        cache = {}
    hit = cache.get(tk)
    if hit and time.time() - hit.get("ts", 0) < 24 * 3600:
        return hit["data"]
    out = {"ticker": tk}
    try:
        import yfinance as yf
        i = yf.Ticker(tk).info
        out.update(market_cap=i.get("marketCap"), insiders_pct=i.get("heldPercentInsiders"),
                   institutions_pct=i.get("heldPercentInstitutions"))
    except Exception as e:
        out["note"] = f"ownership unavailable ({e!r})"
        return out
    cache[tk] = {"ts": time.time(), "data": out}
    try:
        OWN_CACHE.write_text(json.dumps(cache))
    except Exception:
        pass
    return out


# ── report-date estimate for stocks with no published date ────────────────
def _add_months(d, n):
    import calendar
    from datetime import date
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def next_report_estimate(ticker: str) -> dict | None:
    """When must the next quarterly report land? Bursa rule: within 2 months of quarter end.
    Uses the last quarter this company ACTUALLY reported (yfinance) + 3 months = the quarter that
    just closed; deadline = that quarter-end + 2 months. Real rule applied to real data; the exact
    day is unknown, so the estimate sits ~3 weeks before the deadline (when most small caps file)."""
    from datetime import datetime, timedelta
    f = analyze(ticker)
    per = f.get("period") or ((f.get("quarters") or [{}])[-1].get("period"))
    if not per:
        return None
    try:
        last = datetime.fromisoformat(per[:10]).date()
    except Exception:
        return None
    qe = _add_months(last, 3)
    # if even that quarter is already reported-or-too-old, roll forward until the quarter-end is recent/future
    today = datetime.now().date()
    while qe + timedelta(days=62) < today:
        qe = _add_months(qe, 3)
    deadline = qe + timedelta(days=60)
    est = deadline - timedelta(days=21)
    lab = {3: "Q1", 6: "Q2", 9: "Q3", 12: "Q4"}.get(qe.month)
    return {"quarter_end": qe.isoformat(), "deadline": deadline.isoformat(), "est_date": est.isoformat(),
            "label": f"{lab + ' ' if lab else ''}quarter ending {qe.strftime('%d %b %Y')}",
            "last_reported_period": last.isoformat()}
