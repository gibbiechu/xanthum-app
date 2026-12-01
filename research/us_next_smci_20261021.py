"""NEXT-SMCI / NEXT-TESLA search (owner 2026-10-21). Idea: the stocks that become SMCI/TSLA are re-rated by an earnings
reaction that is huge, on huge volume, and HOLDS (gap-and-go), usually in high-volatility names already showing strength.
Rules fixed before running. Event = SEC 8-K 2.02 reaction session R. Signal known at close of R; enter next open (R+1),
exit after h sessions (20/40/60) at close. 0.2% cost. Edge vs average liquid stock-day of the same month with same hold.
IS 2016-21, OOS 2022->. PASS: IS edge>0 AND OOS edge-band>0 AND OOS n>=100 AND OOS net>0. Survivor-biased."""
import json, math, sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, SPLIT
ROOT = pathlib.Path(__file__).resolve().parent.parent
ED = json.loads((ROOT/"backtest_data_us"/"earn_dates.json").read_text())
P = panel(); O,H,L,C,V = P["Open"],P["High"],P["Low"],P["Close"],P["Volume"]
dates = C.index
liq = (C>=5)&((C*V).rolling(20).median()>=20e6)
vavg = V.rolling(20).mean().shift(1)
vol60 = C.pct_change(fill_method=None).rolling(60).std()
r126 = C/C.shift(126)-1
rs_rank = r126.where(liq).rank(axis=1, pct=True)
hi252 = C.rolling(252).max()
ev=set()
for tk,l in ED.items():
    if tk not in C.columns: continue
    for a in l:
        t=pd.Timestamp(a).tz_convert("America/New_York"); day=pd.Timestamp(t.date()); pos=dates.searchsorted(day)
        if pos>=len(dates): continue
        R = pos if dates[pos]!=day else (pos if (t.hour,t.minute)<(9,30) else pos+1)
        if 260<R<len(dates)-62: ev.add((tk,R))
ev=sorted(ev,key=lambda x:(x[1],x[0]))
def feats(tk,R):
    c0=C[tk].iat[R-1]; o=O[tk].iat[R]; c=C[tk].iat[R]
    return dict(gap=o/c0-1, day=c/c0-1, hold=c>=o, volx=V[tk].iat[R]/vavg[tk].iat[R], vol60=vol60[tk].iat[R-1],
                rs=rs_rank[tk].iat[R-1], nh=c/hi252[tk].iat[R-1], dv=(C[tk]*V[tk]).iloc[R-21:R-1].median())
setups = {
 "E1 gap>=8% held, vol>=3x":            lambda f: f["gap"]>=.08 and f["hold"] and f["volx"]>=3,
 "E2 E1 + high-vol stock (>=3.5%/d)":   lambda f: f["gap"]>=.08 and f["hold"] and f["volx"]>=3 and f["vol60"]>=.035,
 "E3 day>=+10%, vol>=2x":               lambda f: f["day"]>=.10 and f["volx"]>=2,
 "E4 E1 + RS top 20%":                  lambda f: f["gap"]>=.08 and f["hold"] and f["volx"]>=3 and f["rs"]>=.8,
 "E5 E1 + within 15% of 52w high":      lambda f: f["gap"]>=.08 and f["hold"] and f["volx"]>=3 and f["nh"]>=.85,
 "E6 day>=+15% (monster)":              lambda f: f["day"]>=.15 and f["volx"]>=2,
 "E7 E3 + RS top 30% + high-vol":       lambda f: f["day"]>=.10 and f["volx"]>=2 and f["rs"]>=.7 and f["vol60"]>=.03,
}
holds=(20,40,60)
def base_ret(h):
    r=(C.shift(-h)/O.shift(-1)-1-COST).where(liq); s=r.sum(1); n=r.notna().sum(1); per=dates.to_period("M")
    return s.groupby(per).sum()/n.groupby(per).sum()
BR={h:base_ret(h) for h in holds}
rows={(k,h):[] for k in setups for h in holds}
F={}
for tk,R in ev:
    if not liq[tk].iat[R]: continue
    try: f=feats(tk,R)
    except Exception: continue
    if not all(np.isfinite([f["gap"],f["day"],f["volx"]])): continue
    for k,fn in setups.items():
        try: ok=fn(f)
        except Exception: ok=False
        if not ok: continue
        e=R+1
        for h in holds:
            x=e+h-1
            if x>=len(dates): continue
            en=O[tk].iat[e]; ex=C[tk].iat[x]
            if np.isfinite(en) and en>0 and np.isfinite(ex): rows[(k,h)].append((dates[e],tk,ex/en-1-COST))
out={}
for (k,h),lst in rows.items():
    if len(lst)<30: continue
    t=pd.DataFrame(lst,columns=["d","tk","r"]); t["m"]=t.d.dt.to_period("M"); t["edge"]=t.r-t.m.map(BR[h]); t["y"]=t.d.dt.year
    def blk(x):
        if len(x)<30: return {"n":len(x)}
        mon=x.groupby("m")["edge"].mean(); se=mon.std(ddof=1)/math.sqrt(len(mon)) if len(mon)>1 else 9
        return {"n":len(x),"net":round(100*x.r.mean(),2),"med":round(100*x.r.median(),2),"win":round(100*(x.r>0).mean(),1),
                "ge20":round(100*(x.r>=.2).mean(),1),"edge":round(100*x.edge.mean(),2),"band":round(196*se,2)}
    IS,OOS=blk(t[t.d<SPLIT]),blk(t[t.d>=SPLIT])
    yrs={int(y):round(100*g.edge.mean(),2) for y,g in t.groupby("y") if len(g)>=15}
    ok = ("edge" in IS and "edge" in OOS and IS["edge"]>0 and OOS["edge"]-OOS["band"]>0 and OOS["n"]>=100 and OOS["net"]>0)
    out[f"{k} | F{h}"]={"all":blk(t),"IS":IS,"OOS":OOS,"years":yrs,"PASS":bool(ok),
                        "top_tickers":t.groupby("tk").r.count().sort_values(ascending=False).head(6).to_dict()}
    print(("PASS " if ok else "     ")+f"{k} | F{h}","IS",IS.get("edge"),"OOS",OOS.get("edge"),"±",OOS.get("band"),"n",OOS.get("n"),"net",OOS.get("net"),"med",OOS.get("med"),">=20%",OOS.get("ge20"))
(pathlib.Path(__file__).with_name("us_next_smci_20261021_result.json")).write_text(json.dumps(out,indent=1))
