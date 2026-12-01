# What XANTHUM does automatically (as of 2026-10-01)

Two terminals: **US** (port 8777, `markets/us/.env`) and **Malaysia** (port 8778, `markets/my/.env`).
Change a setting in that terminal's `.env`, then `./stop_all.sh && ./start_all.sh`.

| What | When | Terminal | Setting |
|---|---|---|---|
| Morning Scan (universe → chart read → debate → cards) + auto paper-trade of qualifying cards | weekdays 09:35, server local time | **US only** (Malaysia scan is manual) | `AUTO_SCAN_ENABLED`, `AUTO_SCAN_TIMES`, `AUTO_SCAN_MODE` |
| Telegram push of the scan (text: price, conviction, TP, SL) | right after each scan, once/day | both | top5 bot |
| **Daily intel, ONE run/day at 13:00**: Serenity X read once + Voices/Prediction scan once → merged ranking → only the top 2 are deep-researched (PDF to Telegram), flagged in the scan, paper-traded if they qualify. Telegram `intel now` forces it | 13:00 | US | `DAILY_INTEL_TIME`, `DAILY_INTEL_MAX_RESEARCH` |
| Insider-cluster buys, post-earnings drift, Congress buys added to scan | during scan | US | – |
| Paper trades: price check, auto close at stop/target, close alert | every 5 min | both | `PAPER_WATCH_INTERVAL_MIN` |
| Paper trades: daily conviction refresh | 17:00 | both | – |
| Paper trade back-fill of today's recommended stocks | at startup + after scan + after voices pick | both | `PAPER_MIN_CONVICTION` |
| Held positions (MooMoo, read-only): level/news/profit/insider/catalyst alerts, hold/sell verdicts | every 15 min (verdict refresh every 4h) | both (own MooMoo market) | `POSITION_WATCH_INTERVAL_MIN` |
| Bursa Watch entries/exits + a daily status digest to Telegram | every 30 min / digest once a day | MY | `BURSA_WATCH_INTERVAL_MIN` |
| Monthly walk-forward re-test of scan rules | every 30 days | both | – |
| Monthly strategy hunt (does any setup reach 70% win + profit?) | every 30 days | both | – |
| Engine self-test (audit rules replay) | at startup | both | – |
| Malaysia paper account | RM100,000 virtual capital | MY | `PAPER_CAPITAL` |
| Quant-validated-only cards | OFF — never shown as signals (strategy rank only informs) | both | `QUANT_ONLY_CARDS` |
| Telegram commands listener (research, details, export pdf, hold or sell…) | always on | US only (one bot token = one listener) | `TELEGRAM_LISTENER` |
| Claude spend cap | always | both | `CLAUDE_DAILY_BUDGET_USD`, `CLAUDE_MACRO_TRIAGE` |
| Macro/news check (Qwen web search) | once per scan | both | `CLAUDE_MACRO_TRIAGE` |

NOT automatic (click only): Notable Voices scan, Scenarios, Strategy Lab, Research, Deep Dive.
Never automatic, ever: placing any real order (read-only MooMoo).

## Telegram bots (5)
| Bot | Terminal | Gets | Accepts |
|---|---|---|---|
| Morning Scan (`top5`) | US | morning scan text only; data-outage / self-test alerts | `details X`, `export pdf` |
| Levels (`levels`) | US | holdings alerts: support/resistance hits, profit/stop, insider, events, news, paper closes, daily check-in, monthly re-tests | `hold or sell X` |
| News (`news`) | both (US+global feeds / Malaysia feeds) | 🚨 urgent stories immediately (headline + link + why-read) and a 08:00 / 20:00 digest. Feeds checked every 10 min, no LLM cost except a one-line brief (cap 40/day) | `news` = top stories now |
| Paper (`paper`) | both (US + Malaysia paper trades) | paper-trade closes (win/loss) and post-mortems — never mixed into holdings alerts | – |
| Intel (`intel`) | US | 13:00 Serenity + Voices/Prediction summary + research PDFs of the top 2 | `serenity`, `voices`, `intel now` |
| Research (`research`) | US (any stock, incl. .KL) | PDF only | `research MU`, `research 1155.KL` |
| Bursa (`bursa`) | Malaysia | everything Malaysia: scan, Bursa Watch + daily digest, positions, paper closes | `details X`, `export pdf`, `hold or sell X.KL` |
Env: TELEGRAM_<NAME>_BOT_TOKEN / _CHAT_ID. A bot not created yet falls back to the main bot.
