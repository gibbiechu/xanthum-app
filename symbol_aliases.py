"""symbol_aliases.py — Yahoo symbol aliases (XAUUSD→GC=F etc.). Split out of the removed kronos_bridge.py (2026-10-05)."""
from __future__ import annotations

SYMBOL_ALIASES = {
    "XAUUSD": "GC=F", "XAGUSD": "SI=F",
    "GOLD": "GC=F", "SILVER": "SI=F",
    "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD",
}

# XAUUSD/XAGUSD are SPOT quotes; GC=F/SI=F are FUTURES contracts — genuinely
# different instruments (futures carry a premium/discount to spot from
# interest rates, storage costs, and time-to-expiry — they are not just two
# names for the same number). This substitution only exists because Yahoo
# Finance's free tier has no working spot XAUUSD/XAGUSD symbol at all — it
# 404s. Anything mapped here is flagged as a PROXY, not a same-instrument
# rename, so the UI can say so instead of implying they match.
PROXY_ALIASES = {"XAUUSD", "XAGUSD"}


def normalize_symbol(symbol: str) -> str:
    key = symbol.strip().upper().rstrip(".")
    return SYMBOL_ALIASES.get(key, symbol.strip())


def is_proxy_alias(symbol: str) -> bool:
    return symbol.strip().upper().rstrip(".") in PROXY_ALIASES
