"""Historical US earnings-release dates from SEC EDGAR (8-K item 2.02), for the 976 stocks in backtest_data_us.
Resumable: earn_dates.json {ticker: [[acceptance_iso, ...]]}. Run repeatedly until 'done'."""
import json, sys, time, urllib.request, pathlib, pandas as pd
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "backtest_data_us" / "earn_dates.json"
UA = {"User-Agent": "XANTHUM research ginnie6006@gmail.com"}
def get(u):
    for _ in range(3):
        try: return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read())
        except Exception: time.sleep(1)
    return None
tick = set()
for f in sorted((ROOT / "backtest_data_us").glob("px_*.pkl")):
    tick |= set(pd.read_pickle(f).keys())
tick.discard("SPY")
cik = {v["ticker"]: str(v["cik_str"]).zfill(10) for v in get("https://www.sec.gov/files/company_tickers.json").values()}
res = json.loads(OUT.read_text()) if OUT.exists() else {}
t0 = time.time()
for tk in sorted(tick):
    if tk in res: continue
    if time.time() - t0 > 150: print("partial", len(res), "/", len(tick)); break
    c = cik.get(tk.replace("-", "."), cik.get(tk))
    if not c: res[tk] = []; continue
    j = get(f"https://data.sec.gov/submissions/CIK{c}.json")
    if not j: continue
    out = []
    def take(b):
        for a, items in zip(b.get("acceptanceDateTime", []), b.get("items", [])):
            if "2.02" in (items or "") and a[:4] >= "2015": out.append(a)
    take(j["filings"]["recent"])
    for fl in j["filings"].get("files", []):
        if fl.get("filingTo", "9999")[:4] < "2015": continue
        b = get("https://data.sec.gov/submissions/" + fl["name"])
        if b: take(b)
        time.sleep(0.11)
    res[tk] = sorted(set(out)); time.sleep(0.11)
    if len(res) % 50 == 0: OUT.write_text(json.dumps(res))
OUT.write_text(json.dumps(res))
print("done" if len(res) >= len(tick) else "partial", len(res), "/", len(tick))
