"""2026-10-14 owner: 'the urgent just need tell me what happened, which stock, suggested entry, exit, how big the effect
is, why it must be bought'. One plain message, built from the headline + real price levels. The LLM only explains the
headline in simple words and rates size; every number (entry/stop/targets) comes from market data, never from the LLM."""
from __future__ import annotations

import json
import re

SYS = ("You brief a retail investor in plain, simple English (no jargon). Use ONLY the headline and facts given; never invent "
       "numbers, names or events. Reply ONLY JSON: "
       '{"happened":"<=30 words: what happened, simply","why_this_stock":"<=18 words: how it hits THIS stock",'
       '"size":"SMALL|MEDIUM|LARGE","size_why":"<=22 words: how big is the effect vs the company (e.g. deal size vs market cap, % of revenue) - say unknown if not in the facts",'
       '"why_buy":"<=30 words: the case for buying now","priced_in":"<=14 words: is it likely already priced in (use the move-so-far fact)"}')


def _fmt_money(x):
    return f"${x:,.2f}" if x >= 1 else f"${x:,.4f}"


def compose(ticker: str, headline: str, link: str, kind_label: str, lv: dict, facts: list[str] | None = None,
            hold_days: int | None = None, extra_lines: list[str] | None = None) -> str:
    ctx = {"ticker": ticker, "headline": headline[:300], "kind": kind_label, "facts": facts or []}
    d = {}
    try:
        import llm_util
        txt, _ = llm_util.complete(SYS, "Brief this urgent alert.", json.dumps(ctx, ensure_ascii=False), lang="en", max_tokens=420, timeout=45)
        m = re.search(r"\{.*\}", txt or "", re.S)
        if m:
            d = json.loads(m.group(0))
    except Exception as e:
        print(f"[urgent_brief] llm: {e!r}")
    px, stop, t1, t2 = lv["price"], lv["stop"], lv["t1"], lv["t2"]
    pct = lambda a: f"{(a / px - 1) * 100:+.0f}%"
    size = str(d.get("size", "")).upper()
    size = size if size in ("SMALL", "MEDIUM", "LARGE") else "UNKNOWN"
    icon = {"LARGE": "🔥", "MEDIUM": "🟠", "SMALL": "🟡"}.get(size, "⚪")
    L = [f"🚨 MUST-LOOK — ${ticker}  ({kind_label})",
         f"📰 WHAT HAPPENED: {d.get('happened') or headline[:220]}",
         f"🎯 STOCK HIT: ${ticker} — {d.get('why_this_stock') or 'named in the headline'}",
         f"💰 ENTRY ~{_fmt_money(px)} (prices may be ~15 min delayed)",
         f"🚪 EXIT: stop {_fmt_money(stop)} ({pct(stop)}) · target 1 {_fmt_money(t1)} ({pct(t1)}) · target 2 {_fmt_money(t2)} ({pct(t2)})"
         + (f" · sell by day {hold_days} even if neither hit" if hold_days else ""),
         f"📏 HOW BIG: {icon} {size} — {d.get('size_why') or 'size not stated in the news'}",
         f"✅ WHY BUY: {d.get('why_buy') or 'fresh catalyst on this stock'}",
         f"⏳ ALREADY PRICED IN? {d.get('priced_in') or 'check the move so far before buying'}"]
    for x in (facts or [])[:3]:
        L.append(f"• {x}")
    for x in (extra_lines or []):
        L.append(x)
    if link:
        L.append(f"🔗 {link}")
    L.append("Paper-traded automatically. Not advice.")
    return "\n".join(L)
