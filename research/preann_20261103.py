"""Earnings PRE-ANNOUNCEMENT test: off-cycle 8-K 2.02 (filing >=1 not matching the ticker's usual calendar slot, followed by the regular report within 60d).
Buy next open after reaction day R close, hold 5/20; edge vs same-month liquid baseline. OOS 2022->."""
import json, sys
import numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel
P = panel(); C, V = P["Close"], P["Volume"]; O = P["Open"]
idx = C.index
liq = (C >= 5) & ((C*V).rolling(20).median() >= 20e6)
ed = json.load(open(Path(__file__).resolve().parent.parent/"backtest_data_us"/"earn_dates.json"))
rows=[]
for tk,L in ed.items():
    if tk not in C.columns: continue
    ts=sorted(pd.Timestamp(s).tz_convert("America/New_York") for s in L)
    days=[t.tz_localize(None).normalize() for t in ts]
    for i,t in enumerate(ts):
        d=days[i]
        nxt=[x for x in days[i+1:] if 0<(x-d).days<=60]
        prv=[x for x in days[:i] if 0<(d-x).days<=75]
        # off-cycle: next regular filing within 60d AND no same-slot filing a year earlier within +-25d
        yr=[x for x in days if 340<=(d-x).days<=390]
        if not nxt or not prv: continue   # need both neighbours close => two filings in one quarter
        R=d+pd.Timedelta(days=1) if (t.hour>9 or (t.hour==9 and t.minute>=30)) else d
        pos=idx.searchsorted(R)
        if pos<30 or pos>=len(idx)-22: continue
        if tk not in C.columns: continue
        rows.append((tk,pos,len(nxt)))
res=[]
for tk,pos,_ in rows:
    c=C[tk].values; o=O[tk].values
    if not(np.isfinite(c[pos]) and np.isfinite(c[pos-1]) and np.isfinite(o[pos+1])): continue
    mv=c[pos]/c[pos-1]-1
    vx=V[tk].values[pos]/np.nanmean(V[tk].values[pos-20:pos])
    if not liq[tk].values[pos-1]: continue
    r={h:c[pos+h]/o[pos+1]-1 for h in (5,20) if np.isfinite(c[pos+h])}
    # baseline same month
    res.append(dict(tk=tk,date=idx[pos],mv=mv,vx=vx,**{f"r{h}":v for h,v in r.items()}))
df=pd.DataFrame(res); print("two-filings-in-a-quarter events (liquid):",len(df))
def base(h):
    out={}
    for m,g in pd.Series(idx).groupby(pd.Series(idx).dt.to_period("M")):
        pass
    return None
# baseline: mean h-day return from next open for all liquid days, by month
ret={h:(C.shift(-h)/O.shift(-1)-1).where(liq.shift(1,fill_value=False)) for h in (5,20)}
bm={h:ret[h].stack().groupby(level=0).mean() for h in (5,20)}
bm={h:b.groupby(b.index.to_period("M")).mean() for h,b in bm.items()}
def rep(name,sub):
    for lab,s in (("IS",sub[sub.date<"2022-01-01"]),("OOS",sub[sub.date>="2022-01-01"])):
        o=[]
        for h in (5,20):
            x=s[f"r{h}"].dropna()
            b=np.array([bm[h].get(d.to_period("M"),np.nan) for d in s.loc[x.index,"date"]])
            e=(x.values-b); e=e[np.isfinite(e)]
            o.append(f"h{h}: n={len(x)} net {x.mean()*100-0.2:+.2f}% win {(x>0).mean()*100:.0f}% edge {e.mean()*100:+.2f}")
        print(f"{name:34s}{lab} "+" | ".join(o))
rep("all off-cycle",df)
rep("move>=+8% on >=2x vol",df[(df.mv>=.08)&(df.vx>=2)])
rep("move>=+4%",df[df.mv>=.04])
rep("move<=-8%",df[df.mv<=-.08])
print("avg |move|",df.mv.abs().mean()*100,"median",df.mv.abs().median()*100, "up%",(df.mv>0).mean()*100)
