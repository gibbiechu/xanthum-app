# Open-source scan for XANTHUM — 28 Oct 2026

Question: what on GitHub can make XANTHUM better **for an investor who trades in Moomoo** (not a quant lab)?
Stars and dates are from public pages on 26–28 Oct 2026.

## What already exists in XANTHUM (no need to copy)
- Multi-agent debate → **TradingAgents** (108k★, vendored).
- Buffett-style checklist → **ai-berkshire** (vendored, long-term mode).
- Market data → **OpenBB**; broker data → **Moomoo OpenD** (read-only).
- Backtests, paper lanes, post-mortems, hash-chained signal ledger, PWA + push alerts, Telegram.

## Worth taking (ranked by value for a Moomoo investor ÷ effort)

| # | Project | What it gives | How it fits XANTHUM | Effort |
|---|---|---|---|---|
| 1 | **dgunning/edgartools** (MIT, v5.31, 4.8M downloads, no API key) | Clean Python for every SEC filing since 1994: 10-K/10-Q/8-K text, XBRL financials, Form 4, 13F | Replace our hand-written EDGAR parsers; add **"Ask the filing"**: plain-English answers from the latest 10-Q/8-K of a holding (what changed in guidance, risks, dilution) | Medium |
| 2 | **virattt/ai-hedge-fund** (MIT, 64k★) | 12 investor personas (Buffett, Munger, Lynch, Burry, Druckenmiller, Wood…) + valuation/fundamentals/sentiment/technical agents + risk manager | Extend the Berkshire checklist into an **Investor Panel**: 4–5 persona verdicts per holding, shown as a vote ("3 of 5 would hold"). Paper/research only — same as its README | Medium (LLM cost per stock) |
| 3 | **mnemox-ai/tradememory-protocol** (MIT, MCP) | Memory layer: before a trade, recall what happened in similar past situations; after, record outcome + reasoning, SHA-256 audit | We already have post-mortems + ledger. Copy the **idea**: every card/holding verdict shows "last 5 times XANTHUM saw this setup: 3 won, avg +4%" | Low (our own data) |
| 4 | **NoFxAiOS/nofx** (12.9k★) | "The model proposes, the runtime disposes": hard risk limits in code the AI cannot change | Already our rule (MooMoo read-only, audit caps). Add a **position-risk guard** in the cockpit: warn before any idea that would push one sector > 50% or one stock > 20% | Low |
| 5 | **ranaroussi/quantstats** | One-call portfolio tearsheet: Sharpe, drawdown, monthly returns vs SPY | Monthly **"report card" PDF** for the real Moomoo account (needs a daily value history — start logging account value daily now) | Low–Medium |
| 6 | **Ghostfolio** (AGPL, ~9.5k★) / **Wealthfolio** (AGPL, ~7.4k★) | Self-hosted wealth trackers: time-weighted return, dividends, X-ray risk rules, CSV import | Borrow features, not code (AGPL): **dividends calendar**, **time-weighted return**, **X-ray rules** ("one stock > 20%", "one sector > 50%"). The cockpit X-ray is a first version | Low (ideas only) |
| 7 | **TNT-Likely/PanWatch** (A/HK/US, TradingAgents-based) | Multi-account portfolio, condition price alerts (AND/OR, cooldowns, expiry), pre-market/intraday/close agents, PWA | Closest twin of XANTHUM. Gaps it shows: **condition alerts you set yourself** ("NBIS < $150 AND volume 2×") and a **guided first-run tour** | Medium |
| 8 | **questflowai/investorskills** (MIT) | Investor "skills" as SKILL.md (Buffett, Livermore…): how they size, filter, and what kills a thesis | Feed into the persona panel (#2) as the rules each persona follows | Low |
| 9 | **HKUDS/Vibe-Trading** (MIT, 34k★) | Agent harness with backtest engine, optimizer, multi-market data incl. HK | Watch, don't adopt — overlaps what we have; useful reference for HK data fallbacks | — |
| 10 | **financial-datasets/mcp-server**, **sec-edgar-mcp**, **alpaca-mcp** | MCP servers for data | Only if we move the chat to an MCP agent; not needed now | — |

## Not worth it (and why)
- **Stock-price LSTM "95% accuracy" repos** — measure price level error; "tomorrow = today" scores 97–99% on the same metric (tested 10-13).
- **Kronos / time-series foundation models** — tested, no edge (removed 10-05).
- **Auto-execution bots (NoFx live, Alpaca MCP live, Hyperliquid agents)** — XANTHUM never places orders; Moomoo stays read-only.
- **Prediction-market repos (pmxt, Polymarket datasets)** — not our users' market.

## Built today (from this research)
**Simple mode → Investor Cockpit** (cockpit.py + webui): account strip, ranked "Do this today" list for YOUR holdings with an
"In Moomoo" how-to per item (order type, shares, price, stop, price alert), earnings-tonight warnings with the $ swing,
risk X-ray, coming-up calendar for your stocks, new ideas sized to your account (1% risk), what changed in 24h, honest record,
and an Ask box. Pro mode untouched.

## Suggested next builds (in order)
1. **Daily account-value log** (needed for quantstats report card and time-weighted return) — tiny, start now.
2. **edgartools "Ask the filing"** on each holding (Research page + cockpit link).
3. **"Last time this happened"** line on every verdict/idea from our own post-mortems and backtests.
4. **Investor Panel** (ai-hedge-fund personas + investorskills rules) for holdings only, weekly, cached.
5. **Your own price alerts** (PanWatch-style conditions) delivered through the existing push/Telegram pipe.

Sources: github.com/virattt/ai-hedge-fund · github.com/TauricResearch/TradingAgents · github.com/NoFxAiOS/nofx ·
github.com/mnemox-ai/tradememory-protocol · github.com/questflowai/investorskills · github.com/HKUDS/Vibe-Trading ·
github.com/TNT-Likely/PanWatch · github.com/LLMQuant/awesome-trading-agents · edgartools.readthedocs.io ·
ultralab.tw/en/blog/ai-finance-github-projects-2026 · openalternative.co/compare/ghostfolio/vs/wealthfolio
