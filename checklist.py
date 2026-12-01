"""
checklist.py — "operation checklist" for a signal card: a short list of
pass/fail/unknown checks, separate from the prose reasoning already on the
card. Every signal card already computes all of the underlying facts (R:R,
earnings proximity, macro flags, confluence agreement) — this just re-
presents them as a scannable checklist instead of leaving you to dig for
them across the reasons/news/confluence blocks.

Every item is one of:
  ok=True   — check passed
  ok=False  — check failed, worth a second look before acting
  ok=None   — not applicable / not enough data to check (never silently
              hidden — shown as "—" rather than dropped, same "don't fake
              confidence" rule as everything else in this project)

This produces a read, not a gate — nothing here blocks a signal from being
shown or auto-paper-traded; it's informational only.
"""
from __future__ import annotations


def build(card: dict) -> list[dict]:
    items = []

    # 1. R:R above the project's own 1.5 minimum (CLAUDE.md rule).
    rr = card.get("rr_t1") or card.get("rr")
    if rr:
        items.append({"label": "R:R above 1.5 minimum", "ok": rr >= 1.5,
                      "note": f"R:R is {rr}"})
    else:
        items.append({"label": "R:R above 1.5 minimum", "ok": None, "note": "No R:R computed (NO TRADE)"})

    # 2. No earnings in the next 7 days.
    intel = card.get("intel") or {}
    flags = intel.get("flags") or []
    earnings_flag = next((f for f in flags if "EARNINGS" in str(f).upper()), None)
    items.append({"label": "No earnings report in the next 7 days",
                  "ok": earnings_flag is None, "note": earnings_flag or "Clear"})

    # 3. No macro event window (Fed/CPI/NFP) open right now.
    macro_flag = next((f for f in flags if "MACRO" in str(f).upper()), None)
    items.append({"label": "No major macro event (Fed/CPI/NFP) this week",
                  "ok": macro_flag is None, "note": macro_flag or "Clear"})

    # 4. Confluence: at least half of the available independent lenses agree
    # (only applies to cards that went through the pool/confluence step).
    cf = card.get("confluence")
    if cf and cf.get("total"):
        agree_ratio = cf["agree"] / cf["total"]
        items.append({"label": "At least half of independent methods agree",
                      "ok": agree_ratio >= 0.5,
                      "note": f"{cf['agree']}/{cf['total']} lenses agree"})
    else:
        items.append({"label": "At least half of independent methods agree",
                      "ok": None, "note": "Confluence not checked for this card"})

    # 5. Stop distance is volatility-sane (only meaningful for gold/crypto
    # cards from the ATR-based bias engine — stock cards from the debate
    # pipeline don't carry an ATR field, so this is N/A there, not failed).
    atr = card.get("atr")
    entry, stop = card.get("entry") or card.get("price"), card.get("stop")
    if atr and entry and stop:
        stop_atr_mult = abs(entry - stop) / atr if atr else None
        sane = stop_atr_mult is not None and 0.5 <= stop_atr_mult <= 4.0
        items.append({"label": "Stop distance is volatility-sane (0.5x-4x ATR)",
                      "ok": sane, "note": f"{stop_atr_mult:.1f}x ATR" if stop_atr_mult else "—"})
    else:
        items.append({"label": "Stop distance is volatility-sane (0.5x-4x ATR)",
                      "ok": None, "note": "N/A for this instrument"})

    return items
