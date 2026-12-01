# XANTHUM

Decision-support app for self-directed investors (US, Bursa Malaysia, Hong Kong). It scans markets, explains each call, watches your holdings, and grades its own track record. **It never places orders** — the Moomoo link is read-only by design (see "Hard rules").

> Status: research-stage. Nothing here has a proven live edge yet; the paper-trade ledgers and `research/` studies are the evidence. Read `CLAUDE.md` for the full dated change log and the honest results of every study.

## What it does

| Layer | What | Main modules |
|---|---|---|
| Data | Moomoo OpenD (read-only), Yahoo/OpenBB, SEC EDGAR, FRED, Treasury, press wires, Google News | `moomoo_*.py`, `openbb_bridge.py`, `sec_insider.py`, `press_wire.py` |
| Market Brain | Regime read (trend, VIX, rates, breadth, live futures) + which tested setups work now | `market_brain.py`, `rotation_radar.py`, `macro_*.py` |
| Morning Scan | Universe → chart read → tested setups → conviction → audit → card | `scanner.py`, `run.py`, `server.py` (`job_scan`), `signal_audit.py` |
| Tested setups | shock, power, V-reversal, small shock, RS leader, leader dip, ETF dip, buy zones; Bursa 52-week-high | `us_edge.py`, `power_setup.py`, `buy_zone.py`, `bursa_52w.py` |
| Smart money | Form 4, 13D, 8-K, press wire, footprints, Congress, alt data | `insider_radar.py`, `filings_8k.py`, `early_radar.py`, `alt_data.py` |
| Holdings | 9-lens HOLD/ADD/TRIM/SELL engine, Portfolio Manager, cockpit | `holding_engine.py`, `holdings_review.py`, `portfolio_manager.py`, `cockpit.py` |
| Story | Catalyst chain, peer/bear case, post-mortems, learned rules | `catalyst_chain.py`, `peer_bear.py`, `post_mortem.py` |
| Records | Hash-chained signal ledger, paper-trade lanes, benchmark scoreboard | `signal_ledger.py`, `paper_trades.py`, `benchmark_score.py` |
| Delivery | Web app (PWA, push, inbox), Telegram bots, PDFs | `server.py`, `webui.py`, `notify_hub.py`, `telegram_bridge.py`, `tg_file.py` |
| AI | Qwen (main), Claude (fallback), TradingAgents debate (off for daily scan), swappable analyst brain | `ask_xanthum.py`, `signal_engine.py`, `ai_brain.py` |

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e vendor/TradingAgents           # vendored debate framework
cp .env.example .env                           # then fill in keys (see below)
python xanthum.py                              # builds markets/* and starts all terminals
```

- Double-click **`Start XANTHUM.command`** on macOS (start from a double-click, not a pasted terminal command — pasted commands put the whole process tree under XProtect's script scan; see CLAUDE.md 2026-10-12).
- Open **http://localhost:8777**. One page, three markets: US (8777, front door), Malaysia (8778), Hong Kong (8779, view-only). The US server reverse-proxies `/mk/my` and `/mk/hk`.
- Each market terminal has its own data folder under `markets/<us|my|hk>/` (paper books, ledgers, caches, `.env`). `setup_markets.py` builds them with symlinks to the shared code. Do not merge their data.

### Keys (`.env`)

Nothing is required to boot; every integration degrades gracefully. Useful ones: `DASHSCOPE_API_KEY` (Qwen), `ANTHROPIC_API_KEY`, `FINNHUB_API_KEY`, `ALPHA_VANTAGE_API_KEY`, `SEC_USER_AGENT` (EDGAR requires a contact string), `TELEGRAM_*_BOT_TOKEN/CHAT_ID`, `XAI_API_KEY` (optional). Moomoo needs the local **OpenD** gateway running (quote rights: US LV3, HK LV1; no Malaysia right, so Bursa data is delayed via Yahoo). Hundreds of feature flags exist as `os.environ.get(...)` (grep for them); each lane has an off switch documented in `CLAUDE.md`.

## Repo map

- `server.py` HTTP server + all API routes + background job threads. `webui.py` the single-page UI (HTML/CSS/JS in one Python string).
- `research/` every backtest/study with its `_result.json`. Rules are fixed before running; adoption needs out-of-sample edge. Start with `us_strategy_search.py`, `bursa_search2_20261028.py`, `regime_study_20261018.py`.
- `vendor/` TradingAgents (vendored). HermesAgent and tradingview-mcp are optional/off and git-ignored.
- `markets/` generated per-market runtime folders (git-ignored).
- `tools/` UI/UX helper data. `moomoo_algo/` Moomoo DSL snippets (not importable Python).
- `CLAUDE.md` project memory/change log (large). `AUTOMATION.md`, `PHONE.md`, `ROADMAP.md`, `AGENTS.md` operating notes.
- Data folders `backtest_data*/`, `sec_cache/`, `telegram_files/` are git-ignored; rebuild with `research/*_download*.py`.

## Hard rules

1. **No order placement anywhere.** `moomoo_bridge.py` uses quote/read APIs only; `moomoo_data.py` refuses `place_/modify_/cancel_/unlock` calls by name. Do not add execution, even gated or optional.
2. Backtests: next-bar-open fills, stop wins when a bar spans stop and target, costs always charged, edge measured against a same-period baseline with confidence bands. Survivor bias is real in the stock lists used.
3. Never rewrite or delete lines of `signal_ledger.jsonl` (hash-chained).
4. Every card passes `signal_audit.py`; when a new mistake is found, add a case to `self_test`.
5. No paper-trade messages on Telegram (owner rule); paper trades appear on the dashboard only.
6. Not financial advice; analysis only.

## State of the evidence (2026-11-07)

Morning Scan, 104 graded signals: 34% win, −0.17R. Insider alerts roughly a coin flip so far (n≈41). Earnings direction not predictable (29,092 reports, 52% up); move size is. Several tested setups (shock, leader dip, power, Bursa 52-week-high) show out-of-sample edge in backtests but are survivor-biased and young live. See `CLAUDE.md` and `research/*_result.json` before trusting any lane.

## Known weak spots

Yahoo rate limits (401 crumb); OpenD timeouts; war.gov blocked; Bursa announcements unreachable; Qwen read timeouts (sticky fallback exists); `webui.py` and `server.py` are very large single files and the obvious refactor targets. Absolute paths from the author's Mac remain in `*.plist` launch agents and a few scripts.
