"""Earnings GAP test (2026-10-28, owner: VRT +14% pre-market on earnings and XANTHUM said nothing).
SEC 8-K 2.02 reaction sessions (975 stocks 2015->), liquid >= $5 & >= $20M/day. Buy at the reaction-day OPEN
(proxy for buying in pre-market — real pre-market fills are worse/better unknown), exits: same close (D0),
next close (D1), 5 and 20 sessions. 0.2% cost. Baseline = all liquid stock-days, same exit, same month."""
import json, pathlib, sys, math
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, SPLIT
ROOT = pathlib.Path(__file__).resolve().parent.parent
ED = json.loads((ROOT/"backtest_data_us"/"earn_dates.json").read_text())
P = panel(); O,C,V = P["Open"],P["Close"],P["Volume"]
dates = C.index
liq = (C>=5)&((C*V).rolling(20).median()>=20e6)
ev=set()
for tk,l in ED.items():
    if tk not in C.columns: continue
    for a in l:
        t=pd.Timestamp(a).tz_convert("America/New_York"); day=pd.Timestamp(t.date()); pos=dates.searchsorted(day)
        if pos>=len(dates): continue
        R = pos if dates[pos]!=day else (pos if (t.hour,t.minute)<(9,30) else pos+1)
        if 30<R<len(dates)-21: ev.add((tk,R))
exits={"D0":0,"D1":1,"D5":4,"D20":19}
base={k:((C.shift(-n)/O-1-COST).where(liq)) for k,n in exits.items()}
bm={k:v.mean(1).groupby(dates.to_period("M")).mean() for k,v in base.items()}
rows=[]
for tk,R in ev:
    if not liq[tk].iat[R-1]: continue
    c0=C[tk].iat[R-1]; o=O[tk].iat[R]
    if not (c0>0 and o>0): continue
    r={"d":dates[R],"gap":o/c0-1}
    for k,n in exits.items():
        x=C[tk].iat[R+n]; r[k]=x/o-1-COST if x==x else np.nan
        r[k+"e"]=r[k]-bm[k].get(dates[R].to_period("M"),0)
    rows.append(r)
df=pd.DataFrame(rows).dropna()
df["m"]=df.d.dt.to_period("M")
out={}
def blk(x,k):
    if len(x)<20: return None
    mon=x.groupby("m")[k+"e"].mean(); se=mon.std(ddof=1)/math.sqrt(len(mon))
    return {"n":len(x),"net":round(100*x[k].mean(),2),"med":round(100*x[k].median(),2),"win":round(100*(x[k]>0).mean()),"edge":round(100*x[k+"e"].mean(),2),"band":round(196*se,2)}
for lab,f in [("gap up >=+4%",df.gap>=.04),("gap up >=+6%",df.gap>=.06),("gap up >=+10%",df.gap>=.10),("gap up 4-10%",(df.gap>=.04)&(df.gap<.10)),
              ("gap down <=-6%",df.gap<=-.06),("flat |gap|<2%",df.gap.abs()<.02)]:
    s=df[f]
    for k in exits:
        o_={"IS":blk(s[s.d<SPLIT],k),"OOS":blk(s[s.d>=SPLIT],k)}
        out[f"{lab} {k}"]=o_; print(f"{lab:16} {k:3} IS {o_['IS']}  OOS {o_['OOS']}")
(ROOT/"research/earnings_gap_bt_20261028_result.json").write_text(json.dumps(out,indent=1,default=str))
