#!/usr/bin/env python3
"""
setup_markets.py — turns XANTHUM into two separate terminals (2026-10-01):

    markets/us/   → XANTHUM US        http://localhost:8777
    markets/my/   → XANTHUM Malaysia  http://localhost:8778

One shared codebase (symlinked), but each market has its OWN data: paper trades, journal/positions,
scan caches, signal confirmations, post-mortems, Telegram tag, .env overrides.
Safe to re-run: code symlinks are refreshed, existing market data is NEVER overwritten
(use --reset-data to rebuild a market's data from the root files again).
The root files stay untouched as a backup. signal_ledger.jsonl is copied whole to both
(hash chain intact — never rewritten); each terminal just *views* its own market's rows.
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MK = ROOT / "markets"
RESET = "--reset-data" in sys.argv
SKIP_PY = {"setup_markets.py", "strategy_hunt.py_"}
CODE_EXTRA = ["vendor", "logo.png", "icon-192.png", "icon-512.png", "i18n_zh.json", "dashboard.html", "config.json", "requirements-stocks.txt"]

CFG = {
    "US": {"dir": "us", "port": 8777, "env": {
        "XANTHUM_MARKET": "US", "MOOMOO_MARKET": "US", "AUTO_SCAN_TIMES": "07:00", "TELEGRAM_LISTENER": "1",
        "VOICES_IN_SCAN": "0", "VOICES_PICK_AFTER_SCAN": "0", "DAILY_INTEL_TIME": "13:00", "DAILY_INTEL_MAX_RESEARCH": "2",
        "QUANT_ONLY_CARDS": "0"}},
    "MY": {"dir": "my", "port": 8778, "env": {
        "XANTHUM_MARKET": "MY", "MOOMOO_MARKET": "MY", "AUTO_SCAN_ENABLED": "0", "AUTO_SCAN_TIMES": "09:20",
        "PAPER_CAPITAL": "100000", "QUANT_ONLY_CARDS": "0", "TELEGRAM_LISTENER": "1",
        "SERENITY_AUTO": "0", "VOICES_AUTO": "0", "VOICES_IN_SCAN": "0"}},
    # 2026-10-11: Hong Kong terminal — research, Morning Scan on click, its own paper book. NO automations, NO Telegram
    # (every bot token is blanked below), so it can never send or change anything for US / Malaysia.
    "HK": {"dir": "hk", "port": 8779, "env": {
        "XANTHUM_MARKET": "HK", "MOOMOO_MARKET": "HK", "AUTO_SCAN_ENABLED": "0", "PAPER_CAPITAL": "100000",
        "QUANT_ONLY_CARDS": "0", "TELEGRAM_LISTENER": "0", "SERENITY_AUTO": "0", "VOICES_AUTO": "0", "VOICES_IN_SCAN": "0",
        "GROK_ANALYST": "0", "BURSA_PAPER": "0"}},
}


def is_my(t):
    return str(t or "").upper().endswith(".KL")


def mk_of(t):
    t = str(t or "").upper()
    return "MY" if t.endswith(".KL") else "HK" if t.endswith(".HK") else "US"


def split_list(rows, mk, key="ticker"):
    return [r for r in rows if mk_of(r.get(key)) == mk]


def write(p: Path, obj):
    p.write_text(json.dumps(obj, indent=1, default=str))


def build(mk):
    c = CFG[mk]
    d = MK / c["dir"]
    d.mkdir(parents=True, exist_ok=True)
    # --- code: symlinks (refreshed every run) ---
    for f in ROOT.glob("*.py"):
        if f.name in SKIP_PY:
            continue
        link = d / f.name
        rel = os.path.relpath(f, d)   # relative, so links work on any machine
        if link.is_symlink() and os.readlink(link) == rel:
            continue
        try:
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(rel)
        except OSError as e:
            print(f"  (skipped {f.name}: {e})")
    for name in CODE_EXTRA:
        src = ROOT / name
        if not src.exists():
            continue
        link = d / name
        rel = os.path.relpath(src, d)
        if link.is_symlink() and os.readlink(link) == rel:
            continue
        try:
            if link.is_symlink() or link.is_file():
                link.unlink()
            if not link.exists():
                link.symlink_to(rel)
        except OSError as e:
            print(f"  (skipped {name}: {e})")
    # --- .env: root env + this market's overrides ---
    base = (ROOT / ".env").read_text().splitlines() if (ROOT / ".env").exists() else []
    envd = dict(c["env"])
    if mk == "HK":   # silence every Telegram bot in the HK terminal
        for l in base:
            k = l.split("=", 1)[0].strip()
            if k.startswith("TELEGRAM_") and (k.endswith("_BOT_TOKEN") or k.endswith("_CHAT_ID")):
                envd[k] = ""
    keys = set(envd)
    lines = [l for l in base if l.split("=", 1)[0].strip() not in keys]
    lines += ["", f"# --- {mk} terminal overrides (setup_markets.py) ---"] + [f"{k}={v}" for k, v in envd.items()]
    (d / ".env").write_text("\n".join(lines) + "\n")
    # --- data (never overwrite unless --reset-data) ---
    def put(name, obj=None, copy=False):
        dst = d / name
        if dst.exists() and not RESET:
            return
        if copy:
            if (ROOT / name).exists():
                shutil.copy2(ROOT / name, dst)
        else:
            write(dst, obj)

    def jl(name, default):
        try:
            return json.loads((ROOT / name).read_text())
        except Exception:
            return default

    put("paper_trades.json", split_list(jl("paper_trades.json", []), mk))
    tr = jl("trades.json", {"open_trades": [], "closed_trades": []})
    put("trades.json", {**tr, "open_trades": split_list(tr.get("open_trades", []), mk),
                        "closed_trades": split_list(tr.get("closed_trades", []), mk)})
    put("post_mortems.json", split_list(jl("post_mortems.json", []), mk))
    snap = jl("signal_snapshots.json", {})
    put("signal_snapshots.json", {k: v for k, v in snap.items() if (not isinstance(v, dict)) or (mk_of(v.get("ticker")) == mk)})
    for name in ("signal_confirm.json", "researched_tickers.json", "holding_verdicts.json"):
        dd = jl(name, {})
        put(name, {k: v for k, v in dd.items() if k.startswith("_") or (mk_of(k) == mk)})
    sd = jl("scan_dedup_cache.json", {})
    put("scan_dedup_cache.json", {k: v for k, v in sd.items() if k.split("|")[-1] == mk})
    for name in ("signal_ledger.jsonl", "scan_tuning.json", "learned_rules.json", "audit_cases.json",
                 "watchlist.json", "account_equity_last.json", "walkforward_result.json", "walkforward_stage2.json",
                 "strategy_hunt.json", "strategy_rank.json"):
        put(name, copy=True)
    if mk == "MY":
        for name in ("bursa_earnings_manual.json", "i3investor_earnings_cache.json"):
            put(name, copy=True)
    elif mk == "HK":
        pass
    else:
        for name in ("serenity_state.json", "voices_watchlist.json", "voices_xids.json", "voices_cache.json",
                     "voices_picks.json", "daily_brief_track.json", "voices_xusage.json"):
            put(name, copy=True)
    (d / "reports").mkdir(exist_ok=True)
    (d / "run_instance.py").write_text(f'''import os, sys
here = os.path.dirname(os.path.abspath(__file__))
os.chdir(here)
sys.path.insert(0, here)
sys.argv = ["server.py", "--no-open", "--port", "{c["port"]}"]
import server
server.main()
''')
    n = len(jl(str(d / "paper_trades.json"), [])) if False else len(json.loads((d / "paper_trades.json").read_text()))
    print(f"✓ {mk}: markets/{c['dir']}  port {c['port']}  paper trades: {n}")


if __name__ == "__main__":
    for m in ("US", "MY", "HK"):
        build(m)
    print("Done. Start both with ./start_all.sh")
