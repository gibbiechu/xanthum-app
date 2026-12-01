"""Full paper record, US + MY, book + archive (owner-deleted / removed lanes) + duplicates excluded.
Open trades marked at a fresh price. Each trade compared with the index over the same dates."""
import json, sys, os, statistics as st, collections, math
from datetime import datetime, timedelta
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import paper_trades as pt
import yfinance as yf
import pandas as pd
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
def load(p):
    try: return json.load(open(p))
    except Exception: return []
out = {}
for m, idx in (("us", "SPY"), ("my", "^KLSE")):
    d = f"{ROOT}/markets/{m}"
    book = load(f"{d}/paper_trades.json"); arch = load(f"{d}/paper_trades_deleted.json")
    rows, seen = [], set()
    for src, L in (("book", book), ("archive", arch)):
        for t in L:
            k = t.get("id") or (t["ticker"], t.get("entry_date"))
            if k in seen: continue
            seen.add(k); t = dict(t); t["_src"] = src; rows.append(t)
    # same-day duplicate copies (ticker+date+strategy) — keep first
    dd, rows2 = set(), []
    for t in rows:
        k = (t["ticker"], str(t.get("entry_date"))[:10], t.get("strategy_id"), round(float(t.get("entry_price") or 0), 2))
        if k in dd: continue
        dd.add(k); rows2.append(t)
    rows = [t for t in rows2 if float(t.get("entry_price") or 0) > 0]
    opn = sorted({t["ticker"] for t in rows if t.get("status") == "open"})
    px = {}
    if opn:
        df = yf.download(opn, period="5d", interval="1d", progress=False, group_by="ticker", threads=8, auto_adjust=False)
        for tk in opn:
            try:
                c = (df[tk]["Close"] if len(opn) > 1 or isinstance(df.columns, pd.MultiIndex) else df["Close"]).dropna()
                if len(c): px[tk] = float(c.iloc[-1])
            except Exception: pass
    first = min(str(t.get("entry_date"))[:10] for t in rows)
    ix = yf.download(idx, start=(datetime.fromisoformat(first) - timedelta(days=5)).strftime("%Y-%m-%d"), progress=False, auto_adjust=False)
    ixc = ix["Close"]; ixc = (ixc[idx] if isinstance(ixc, pd.DataFrame) else ixc).dropna()
    def ixat(ds):
        ds = pd.Timestamp(ds[:10]) - (pd.Timedelta(days=1) if m == "us" else pd.Timedelta(0))
        s = ixc[ixc.index >= ds]
        return float(s.iloc[0]) if len(s) else float(ixc.iloc[-1])
    recs = []
    for t in rows:
        e = float(t["entry_price"]); q = float(t.get("qty") or 0)
        if t.get("status") == "closed" and t.get("exit_price") is not None:
            x = float(t["exit_price"]); end = str(t.get("exit_date") or "")[:10]; state = "closed"
        else:
            x = px.get(t["ticker"]) or e; end = datetime.now().strftime("%Y-%m-%d"); state = "open"
        sgn = -1 if str(t.get("direction", "LONG")).upper() == "SHORT" else 1
        r = sgn * (x / e - 1) * 100; pnl = sgn * (x - e) * q
        try: ir = (ixat(end) / ixat(str(t["entry_date"])) - 1) * 100
        except Exception: ir = 0.0
        cat = pt.category_of(t)
        if cat == "daytrade" and t.get("backfilled"): cat = "daytrade (backfilled)"
        recs.append(dict(cat=cat, state=state, src=t["_src"], r=r, pnl=pnl, ix=ir, notional=e*q, tk=t["ticker"], reason=t.get("deleted_reason","")))
    out[m] = recs
json.dump(out, open(f"{ROOT}/research/full_record_20261028_rows.json", "w"), default=str)
def summ(rs):
    c = [x for x in rs if x["state"]=="closed"]; o = [x for x in rs if x["state"]=="open"]
    f = lambda v: st.mean(v) if v else float('nan')
    return dict(n=len(rs), closed=len(c), win=(100*sum(x["r"]>0 for x in c)/len(c)) if c else float('nan'),
                avg=f([x["r"] for x in c]), med=st.median([x["r"] for x in c]) if c else float('nan'),
                pnl_c=sum(x["pnl"] for x in c), open=len(o), pnl_o=sum(x["pnl"] for x in o),
                beat=(100*sum(x["r"]>x["ix"] for x in rs)/len(rs)) if rs else float('nan'),
                vs_ix=f([x["r"]-x["ix"] for x in rs]), money=sum(x["notional"] for x in rs))
for m, recs in out.items():
    print(f"\n######## {m.upper()}  ({len(recs)} trades: book {sum(r['src']=='book' for r in recs)}, archive {sum(r['src']=='archive' for r in recs)})")
    hdr = f"{'lane':38s} {'n':>4} {'closed':>6} {'win%':>5} {'avg%':>6} {'med%':>6} {'closed$':>9} {'open':>4} {'open$':>8} {'beat ix%':>8} {'vs ix pts':>9}"
    print(hdr)
    g = collections.defaultdict(list)
    for r in recs: g[r["cat"]].append(r)
    for k, rs in sorted(g.items(), key=lambda kv: -len(kv[1])):
        s = summ(rs); print(f"{pt.CATEGORY_LABEL.get(k,k)[:38]:38s} {s['n']:4d} {s['closed']:6d} {s['win']:5.0f} {s['avg']:6.2f} {s['med']:6.2f} {s['pnl_c']:9.0f} {s['open']:4d} {s['pnl_o']:8.0f} {s['beat']:8.0f} {s['vs_ix']:9.2f}")
    s = summ(recs); print(f"{'ALL':38s} {s['n']:4d} {s['closed']:6d} {s['win']:5.0f} {s['avg']:6.2f} {s['med']:6.2f} {s['pnl_c']:9.0f} {s['open']:4d} {s['pnl_o']:8.0f} {s['beat']:8.0f} {s['vs_ix']:9.2f}")
    b = [r for r in recs if r["src"]=="book"]; sb = summ(b)
    print(f"{'(book only — what the page shows)':38s} {sb['n']:4d} {sb['closed']:6d} {sb['win']:5.0f} {sb['avg']:6.2f} {sb['med']:6.2f} {sb['pnl_c']:9.0f} {sb['open']:4d} {sb['pnl_o']:8.0f} {sb['beat']:8.0f} {sb['vs_ix']:9.2f}")
