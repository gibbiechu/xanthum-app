"""Download ~1,000 largest US-listed stocks (SEC company_tickers order = size order), daily OHLCV 2015-06 → today.
Survivor-biased (today's list). Stored float32 in backtest_data_us/px_*.pkl (100 tickers per file) + SPY."""
import json, sys, time
from pathlib import Path
import pandas as pd, yfinance as yf
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "backtest_data_us"
OUT.mkdir(exist_ok=True)
ct = json.load(open(ROOT / "sec_cache" / "company_tickers.json"))
rows = list(ct.values()) if isinstance(ct, dict) else ct
uni = []
for r in rows:
    t = str(r.get("ticker", "")).upper()
    if not t or "-" in t or "." in t or (len(t) == 5 and t[-1] in "WRUFY"):
        continue
    if t not in uni:
        uni.append(t)
    if len(uni) >= int(sys.argv[1] if len(sys.argv) > 1 else 1000):
        break
uni = ["SPY"] + [t for t in uni if t != "SPY"]
start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
for i in range(start, len(uni), 100):
    f = OUT / f"px_{i // 100}.pkl"
    if f.exists():
        continue
    ch = uni[i:i + 100]
    for attempt in range(3):
        try:
            df = yf.download(ch, start="2015-06-01", interval="1d", auto_adjust=True, group_by="ticker",
                             progress=False, threads=8)
            break
        except Exception as e:
            print("retry", e); time.sleep(10)
    out = {}
    for tk in ch:
        try:
            x = df[tk][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).astype("float32")
            if len(x) > 300:
                out[tk] = x
        except Exception:
            pass
    pd.to_pickle(out, f)
    print(i, len(out), flush=True)
    time.sleep(2)
