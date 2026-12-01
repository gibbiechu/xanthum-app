"""Bursa LONG-TERM search (2026-11-04, owner: "bursa focus majority on long term"). Same harness/data as bursa_search2.
Rules fixed before running: PASS = IS edge>0, OOS edge-band>0, OOS net>0, >=60% yrs+, >=100 OOS trades. Holds 60/120/180 sessions."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "research"))
import bursa_strategy_search as B
import bursa_search2_20261028 as S
B.SPLIT = pd.Timestamp("2023-01-01")
P = S.panel(); O,H,L,C,V = (P[k] for k in ("Open","High","Low","Close","Volume"))
dates = C.index
val = (C*V).rolling(20).median().shift(1); liq = (C>=0.20)&(val>=500_000)
s50, s200 = C.rolling(50).mean(), C.rolling(200).mean()
d = C.diff(); g = d.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); l = (-d.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
rsi = 100-100/(1+g/l.replace(0,np.nan))
v20 = V.rolling(20).mean().shift(1)
hi252 = C.rolling(252,min_periods=60).max().shift(1)
nbar = C.notna().cumsum()
rs126 = C.pct_change(126).where(liq).rank(axis=1,pct=True)
mret = C.pct_change().where(liq.shift(1)).clip(-.5,.5).mean(1).fillna(0); midx=(1+mret).cumprod()
mkt_up = pd.DataFrame(np.repeat((midx>midx.rolling(200).mean()).values[:,None],C.shape[1],1),index=dates,columns=C.columns)
lowvol = C.pct_change().rolling(60).std() 
vrank = lowvol.where(liq).rank(axis=1,pct=True)
val_ok = (val>=2_000_000)
trend = (C>s200)&(s50>s200)&(s200>s200.shift(20))
r50 = C/s50-1; near50 = (r50>=-0.03)&(r50<=0.12)
fw = {n:{"hold":n,"R":C.shift(-n)/O.shift(-1)-1-B.COST} for n in (60,120,180)}
V_=[]
h52 = (C>=hi252)&(nbar>=120)&(V>=1.5*v20)
for n in (60,120,180):
    V_ += [(f"T1 trend stack (>200d,50>200,200 rising), near 50d, RSI40-72, hold {n}", trend&near50&(((rsi>=40)&(rsi<=72))), n),
           (f"T2 T1 + RS126 top 30%, hold {n}", trend&near50&((rsi>=40)&(rsi<=72))&(rs126>=0.7), n),
           (f"T3 T1 + RM2M/day liquidity, hold {n}", trend&near50&((rsi>=40)&(rsi<=72))&val_ok, n),
           (f"T4 T1 + market>200d, hold {n}", trend&near50&((rsi>=40)&(rsi<=72))&mkt_up, n),
           (f"T5 RS126 top 20% + trend stack + low-vol half, hold {n}", trend&(rs126>=0.8)&(vrank<=0.5), n),
           (f"A 52w-high 1.5x vol, hold {n}", h52, n),
           (f"A2 52w-high + RM2M liquidity, hold {n}", h52&val_ok, n),
           (f"A3 52w-high + RS126 top 20% + RM2M, hold {n}", h52&(rs126>=0.8)&val_ok, n)]
res=[]
for name,sig,n in V_:
    r=B.evaluate(name,sig,fw[n],liq,dates)
    if not r: continue
    res.append(r); o,i=r["out"],r["in"]
    print(f"{'PASS' if r['PASS'] else '    '} {name:62} IS n={i.get('n',0):5} edge {i.get('edge',0):+.2f} | OOS n={o.get('n',0):5} net {o.get('net',0):+.2f}% win {o.get('win',0):.0f}% edge {o.get('edge',0):+.2f} (±{o.get('band',0):.2f}) yrs+ {r['pos_years']:.0%}",flush=True)
(ROOT/"research/bursa_longterm_20261104_result.json").write_text(json.dumps(res,indent=1,default=str))
