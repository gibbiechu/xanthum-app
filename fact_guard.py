"""fact_guard.py — cross-check every price / target an LLM writes against data-feed numbers.  2026-10-13

Owner (after looking at barebone.ai: "every figure is sourced from the same institutional data feeds … to reduce
hallucinations"): XANTHUM already pins facts into the debate and fact-checks it (signal_audit.fact_check). This
does the same for the free-text AI answers: Portfolio Manager takes/overall and the Telegram chat summaries.

check(text, facts) — facts = {TICKER: {"price": float, "target_avg"/"target_high"/"target_low": float}}
  • a "$123.45" written near a ticker and near price words (at / price / trading / closed / now / currently)
    must be within ±PRICE_TOL (8%) of the real price;
  • a "$" amount near "target" / "PT" must be within ±12% of the Street average, high or low target.
Returns a list of {"ticker", "said", "real", "kind"}. annotate() appends one "⚠️ Fact check" line to the text.
Nothing is rewritten silently — the reader sees what the AI said and what the data says.
"""
from __future__ import annotations

import re

PRICE_TOL = 0.08
TARGET_TOL = 0.12
_AMT = re.compile(r"(?:US\$|\$|RM|HK\$)\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)")
_PRICE_W = re.compile(r"\b(at|price[ds]?|trading|trades|closed|close|now|currently|sits?|last|quoted?)\b", re.I)
_TARGET_W = re.compile(r"\b(target|pt|price target|objective)\b", re.I)
_SKIP_W = re.compile(r"\b(stop|support|resistance|entry|buy zone|cost|avg cost|average cost|paid|bought|sold|trail|"
                     r"level|t1|t2|million|billion|m\b|b\b|bn\b|k\b|revenue|cap|value)\b", re.I)


def _windows(text: str, tickers: list[str]):
    """(ticker, chunk) — text after each mention up to the next mention of any ticker (max 160 chars)."""
    pos = []
    for tk in tickers:
        base = re.escape(tk.split(".")[0]) if tk.endswith((".KL", ".HK")) else re.escape(tk)
        for m in re.finditer(rf"(?<![A-Za-z0-9])\$?{base}(?![A-Za-z0-9])", text):
            pos.append((m.start(), m.end(), tk))
    pos.sort()
    for i, (a, b, tk) in enumerate(pos):
        end = min(pos[i + 1][0] if i + 1 < len(pos) else len(text), b + 160)
        yield tk, text[b:end]


def check(text: str, facts: dict) -> list[dict]:
    if not text or not facts:
        return []
    out, seen = [], set()
    for tk, chunk in _windows(text, list(facts)):
        f = facts.get(tk) or {}
        for m in _AMT.finditer(chunk):
            try:
                val = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            before = chunk[max(0, m.start() - 28):m.start()]
            after = chunk[m.end():m.end() + 4]
            if _SKIP_W.search(before) or re.match(r"\s?(m|b|bn|k|million|billion)\b", after, re.I):
                continue
            if _TARGET_W.search(before):
                tg = [x for x in (f.get("target_avg"), f.get("target_high"), f.get("target_low")) if x]
                if tg and min(abs(val / x - 1) for x in tg) > TARGET_TOL:
                    k = (tk, "target", val)
                    if k not in seen:
                        seen.add(k)
                        out.append({"ticker": tk, "kind": "target", "said": val, "real": f.get("target_avg")})
            elif _PRICE_W.search(before) and f.get("price"):
                if abs(val / f["price"] - 1) > PRICE_TOL:
                    k = (tk, "price", val)
                    if k not in seen:
                        seen.add(k)
                        out.append({"ticker": tk, "kind": "price", "said": val, "real": f["price"]})
    return out


def annotate(text: str, facts: dict) -> tuple[str, list[dict]]:
    bad = check(text, facts)
    if not bad:
        return text, bad
    note = "; ".join(f"{b['ticker']} {b['kind']} said {b['said']:g}, data says {b['real']:g}" for b in bad[:4])
    return f"{text}\n⚠️ Fact check (data feed): {note}", bad


def facts_from(obj, out: dict | None = None, depth: int = 0) -> dict:
    """Collect {TICKER: {"price": …}} from any JSON-like result (dicts that carry ticker + price)."""
    out = out if out is not None else {}
    if depth > 6:
        return out
    if isinstance(obj, dict):
        tk = obj.get("ticker") or obj.get("symbol")
        px = obj.get("price") or obj.get("current_price") or obj.get("last_price")
        if isinstance(tk, str) and tk and isinstance(px, (int, float)) and px > 0:
            out.setdefault(tk.upper(), {}).setdefault("price", float(px))
        for v in obj.values():
            facts_from(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:200]:
            facts_from(v, out, depth + 1)
    return out


def with_targets(facts: dict) -> dict:
    """Adds Street targets (analyst_view, cached) to each ticker in facts."""
    try:
        import analyst_view
        for tk, f in facts.items():
            d = analyst_view.rating(tk) or {}
            for k in ("target_avg", "target_high", "target_low"):
                if d.get(k):
                    f[k] = d[k]
    except Exception:
        pass
    return facts
