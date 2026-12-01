"""
relationship_graph.py — a MiroFish-style node/edge relationship graph, but
built entirely from data XANTHUM already fetches for free (OpenBB/yfinance
price history via openbb_bridge.get_price_history). No external API, no
API key, no LLM call, no extra cost — just correlation math on bars we
already have in memory.

Nodes  = tickers (your holdings + today's scan universe)
Edges  = pairs whose daily-return correlation is strong (|r| >= EDGE_MIN)
Node color/size = short-term momentum (RSI-ish % up days) so it reads as
bull/bear at a glance, same visual language as the MiroFish screenshot
without needing MiroFish itself.

Pure stdlib math — no numpy/pandas dependency required, so it can't
silently break the way the OpenBB provider layer did.
"""
from __future__ import annotations

import openbb_bridge

EDGE_MIN = 0.55          # only draw an edge if |correlation| >= this
MAX_NODES = 14           # keep the graph readable
LOOKBACK_DAYS = 60       # ~3 months of daily closes


def _daily_returns(ticker: str) -> list[float]:
    bars = openbb_bridge.get_price_history(ticker, interval="1d", period_days=LOOKBACK_DAYS)
    closes = [b["close"] for b in bars if b.get("close")]
    if len(closes) < 10:
        return []
    return [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(1, len(closes))]


def _pearson(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n < 5:
        return 0.0
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return cov / (va * vb) ** 0.5


def build_graph(tickers: list[str]) -> dict:
    """Returns {"nodes": [...], "edges": [...]}. Fails soft to empty graph."""
    tickers = list(dict.fromkeys(t.upper() for t in tickers if t))[:MAX_NODES]
    returns: dict[str, list[float]] = {}
    for t in tickers:
        try:
            r = _daily_returns(t)
            if r:
                returns[t] = r
        except Exception:
            continue

    nodes = []
    for t in returns:
        r = returns[t]
        up_days = sum(1 for x in r if x > 0)
        pct_up = up_days / len(r) if r else 0.5
        momentum = sum(r[-10:]) if len(r) >= 10 else sum(r)
        try:
            name = openbb_bridge.company_name(t)
        except Exception:
            name = t
        nodes.append({
            "id": t,
            "name": name if name and name != t else t,
            "pct_up": round(pct_up, 3),
            "bias": "bull" if pct_up >= 0.55 else ("bear" if pct_up <= 0.45 else "flat"),
            "momentum_10d": round(momentum * 100, 2),
        })

    edges = []
    keys = list(returns.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            r = _pearson(returns[keys[i]], returns[keys[j]])
            if abs(r) >= EDGE_MIN:
                edges.append({
                    "a": keys[i], "b": keys[j],
                    "corr": round(r, 2),
                    "sign": "pos" if r > 0 else "neg",
                })

    return {"nodes": nodes, "edges": edges,
            "note": "Correlation math on free price history already fetched "
                    "for your scan/positions — no external API, no API key, no cost."}
