"""
market_cfg.py — which market THIS XANTHUM instance owns (2026-10-01).

XANTHUM now runs as two separate terminals from one codebase:
  XANTHUM US        (XANTHUM_MARKET=US, port 8777)  — own paper trades, positions, scans, ledger view
  XANTHUM Malaysia  (XANTHUM_MARKET=MY, port 8778)  — same, for Bursa (.KL) only
Unset = old combined behaviour. See setup_markets.py.
"""
import os

MARKET = (os.environ.get("XANTHUM_MARKET") or "").strip().upper()
if MARKET not in ("US", "MY", "HK"):
    MARKET = ""
LABEL = {"US": "🇺🇸 US", "MY": "🇲🇾 Malaysia", "HK": "🇭🇰 Hong Kong"}.get(MARKET, "")
PORTS = {"US": 8777, "MY": 8778, "HK": 8779}      # 2026-10-11: three terminals, one front page (US) with a market filter


def of(ticker: str) -> str:
    t = (ticker or "").upper()
    return "MY" if t.endswith(".KL") else "HK" if t.endswith(".HK") else "US"


def ok(ticker: str) -> bool:
    """True if this instance should show/handle this ticker."""
    return (not MARKET) or of(ticker) == MARKET
