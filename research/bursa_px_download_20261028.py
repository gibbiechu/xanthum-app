"""Fresh Bursa daily bars (10y) for the 2026-10-28 strategy search: every 4-digit Bursa equity Yahoo's screener knows
+ the old seed list + the 691 codes of backtest_data/. Saves backtest_data_my2/px_<n>.pkl ({ticker: OHLCV df})."""
import json, re, sys, time
from pathlib import Path
import pandas as pd, yfinance as yf
from yfinance import EquityQuery
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "backtest_data_my2"; OUT.mkdir(exist_ok=True)
codes = {}
for p in (ROOT / "bursa_universe.json", ROOT / "markets/my/bursa_universe.json"):
    try: codes.update(json.loads(p.read_text())["codes"])
    except Exception: pass
q, off = EquityQuery("eq", ["region", "my"]), 0
while off < 4000:
    qs = (yf.screen(q, offset=off, size=250, sortField="intradaymarketcap", sortAsc=False) or {}).get("quotes", [])
    for x in qs:
        s = str(x.get("symbol", "")); c = s[:-3] if s.endswith(".KL") else ""
        n = x.get("longName") or x.get("shortName") or ""
        if re.fullmatch(r"\d{4}", c) and not re.search(r"REAL ESTATE INVESTMENT TRUST|\bREIT\b|\bTRUST\b", n.upper()):
            codes.setdefault(c, n)
    if len(qs) < 250: break
    off += 250
for f in (ROOT / "backtest_data").glob("px_*.pkl"):
    for tk in pd.read_pickle(f): codes.setdefault(tk.replace(".KL", ""), "")
tks = sorted(c + ".KL" for c in codes)
print("tickers", len(tks)); (OUT / "names.json").write_text(json.dumps(codes))
for i in range(0, len(tks), 100):
    b = tks[i:i + 100]; out = OUT / f"px_{i // 100}.pkl"
    if out.exists(): continue
    for a in range(3):
        try:
            df = yf.download(b, period="10y", interval="1d", auto_adjust=True, progress=False, threads=8, group_by="ticker")
            break
        except Exception as e:
            print("retry", e); time.sleep(10)
    d = {}
    for tk in b:
        try:
            x = df[tk].dropna(how="all")
            if len(x) > 60: d[tk] = x[["Open", "High", "Low", "Close", "Volume"]]
        except Exception: pass
    pd.to_pickle(d, out); print(i, len(d), flush=True); time.sleep(2)
