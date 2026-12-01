# XANTHUM — competitor gap + engine roadmap (2026-10-03)

## Competitors vs XANTHUM

| Competitor (price) | What they're known for | XANTHUM |
|---|---|---|
| Trade Ideas / Holly ($118–228/mo) | Overnight strategy simulation, real-time intraday scanner, Odds Maker | Quant-validated tier + walk-forward ✓ · no intraday real-time scanner ✗ (free data is ~15-min delayed) |
| TrendSpider ($39+/mo) | Auto trendlines, multi-timeframe, pattern detection | MTF read + S/R levels ✓ · auto chart patterns w/ historical hit rate ✗ |
| Tickeron (~$50/mo) | Pattern AI with confidence % | Conviction + per-bucket real win rate ✓ (better: live, not backtest-only) |
| Danelfin (free–$107) | AI Score 1–10 for any stock | **NEW: XANTHUM Score 1–10, any ticker, factor breakdown + honest validation** |
| TipRanks (Smart Score) | Score + expert accountability | Voices graded by track record ✓, Serenity forecasts graded ✓ |
| Seeking Alpha Quant | Factor grades, AI analyst reports | Deep Dive verdict + research PDF ✓ · valuation/revisions grades partial |
| Finviz Elite | Heatmap, screener, alerts | **NEW: Market Map heatmap + price alerts** · NL screener ✓ |
| LevelFields ($39/mo) | Event-driven signals from past event reactions | Scenarios (macro events) ✓ · company-event study (FDA, buyback, CEO exit) ✗ |
| Unusual Whales | Options flow, Congress trades | Options lens ✓, Congress sweep ✓ |
| ChartingLens ($9.99) | Daily signals w/ entry/stop/target + forward track record | ✓ — XANTHUM's hash-chained ledger is stricter than theirs |

**Where XANTHUM is already ahead:** tamper-proof forward track record, post-mortems that turn losing checks into rules, anti-hallucination fact-check, Bursa coverage, Telegram-first workflow.

## Remaining gaps (ranked by value ÷ effort)
1. **Company-event study (LevelFields-style)** — for each headline type (buyback, FDA, guidance raise, CEO exit, insider cluster), measure the avg 5/20-day move after past occurrences; show it on catalysts. Data: existing news + yfinance. ~1 day.
2. **Chart-pattern detector with measured hit rate** (flags, cup-handle, double bottom) — only ship patterns whose walk-forward hit rate beats baseline. ~2 days.
3. **Earnings calendar view** for holdings + scan cards, with expected move from options. ~0.5 day.
4. **Intraday mode** — not possible honestly on free delayed data; skip unless a paid real-time feed is added.

## Engine improvements (brainstorm)
- **Biggest lever = more debates, not more scanning.** 34 setups → only 5 debated (TA_TOP_N=5). Rank by a cheap pre-score first (XANTHUM Score + RS), debate the top 8–10 on Qwen (cheap). Measure cost per day.
- **Stage-2 walk-forward (pending task 103):** RS ranking, market regime filter, volume confirmation, exits. Adopt only if out-of-sample beats current rules.
- **Debate health monitor:** if >50% of debates fail in a scan, Telegram immediately (startup self-test now covers import failures).
- **Regime switch:** when SPY < 200-day, cut size by half and require conviction 8 — already partly in risk_engine; verify on walk-forward.
- **Bursa:** add the RM50–100k/day liquidity filter and re-backtest (noise from untraded penny stocks killed the edge).
- **Calibration:** once ≥100 closed paper trades, re-map conviction numbers to actual win rates so "8/10" means what it says.

## UI/UX done today
- Market Map page (heatmap, 1d/5d/1m toggle, tap a tile → score it), XANTHUM Score card with factor bars, alerts manager.
- Telegram: `alert NVDA > 250`, `alerts`, `unalert ID`.
- Keyboard: `/` = jump to Research ticker box, `m` = Market Map.
- Phone: installable app (PWA), scrollable nav, scrollable tables.

## UI/UX next
- Dashboard "Today" strip: regime, # of setups, # debated, best card, holdings at risk — one glance.
- Dense card mode toggle (list vs cards) for the Morning Scan.
- Consistent empty/error states ("debates failed — engine down" in red, not "no signals").
