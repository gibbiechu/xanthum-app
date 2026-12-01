"""Combined prediction model 2026-11-05 (owner: "rules too fixed — one model that combines everything so MSFT/APP are caught the day before").
Pooled gradient-boosted model on features known at close of day t (price/volume/setup flags/earnings timing/market regime).
Target: next session close >= +5% vs today's close (liquid stocks). Train 2016-21, test 2022->. Entry options: today's close (= pre-market/after-hours
entry the night before) and next open. Compares top-K per day vs base rate and vs the old single rules (shock/vrev flags)."""
import sys, json, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel
from sklearn.ensemble import HistGradientBoostingClassifier
P = panel(); O,H,L,C,V = (P[k] for k in ("Open","High","Low","Close","Volume"))
spy = C["SPY"]; C = C.drop(columns=["SPY"]); O=O[C.columns];H=H[C.columns];L=L[C.columns];V=V[C.columns]
dv = (C*V).rolling(20).median(); liquid = (C>=5)&(dv>=20e6)
ret = C.pct_change(); vavg = V.rolling(20).mean()
F = {}
F["ret1"]=ret; F["ret3"]=C.pct_change(3); F["ret5"]=C.pct_change(5); F["ret20"]=C.pct_change(20); F["ret60"]=C.pct_change(60)
F["volx"]=V/vavg; F["volx5"]=V.rolling(5).mean()/vavg
F["gap"]=O/C.shift(1)-1; F["closepos"]=(C-L)/(H-L).replace(0,np.nan)
F["dd60"]=C/C.rolling(60).max()-1; F["h52"]=C/C.rolling(252).max()-1
F["sma50"]=C/C.rolling(50).mean()-1; F["sma200"]=C/C.rolling(200).mean()-1
F["atr_ratio"]=((H-L).rolling(10).mean()/C)/((H-L).rolling(60).mean()/C)
F["atr"]=(H-L).rolling(20).mean()/C
d=C.diff(); g=d.clip(lower=0).rolling(2).mean(); l=(-d.clip(upper=0)).rolling(2).mean(); F["rsi2"]=100-100/(1+g/l.replace(0,np.nan))
F["rs60"]=F["ret60"].sub(spy.pct_change(60),axis=0); F["rs5"]=F["ret5"].sub(spy.pct_change(5),axis=0)
up=V.where(ret>0,0).rolling(10).sum(); dn=V.where(ret<0,0).rolling(10).sum(); F["accum"]=up/dn.replace(0,np.nan)
F["spy5"]=pd.DataFrame({c:spy.pct_change(5) for c in C.columns}); F["spy_sma200"]=pd.DataFrame({c:spy/spy.rolling(200).mean()-1 for c in C.columns})
F["spy1"]=pd.DataFrame({c:spy.pct_change(1) for c in C.columns})
# earnings timing: reaction session of each release
ed=json.load(open(Path(__file__).resolve().parent.parent/"backtest_data_us"/"earn_dates.json"))
idx=C.index; nxt=pd.DataFrame(np.nan,index=idx,columns=C.columns); since=nxt.copy()
for tk,L_ in ed.items():
    if tk not in C.columns: continue
    rs=[]
    for s in L_:
        t=pd.Timestamp(s).tz_localize(None) if pd.Timestamp(s).tzinfo else pd.Timestamp(s)
        day=t.normalize()
        if t.hour+ t.minute/60 >= 21.5 or t.hour>=20: day=day+pd.Timedelta(days=1)   # after the close (UTC 20-21h) -> next session
        pos=idx.searchsorted(day); 
        if pos<len(idx): rs.append(pos)
    rs=np.array(sorted(set(rs)))
    if not len(rs): continue
    pos=np.arange(len(idx)); k=np.searchsorted(rs,pos,side="left")
    nx=np.where(k<len(rs),rs[np.minimum(k,len(rs)-1)]-pos,np.nan); nxt[tk]=nx
    k2=np.searchsorted(rs,pos,side="right")-1; pv=np.where(k2>=0,pos-rs[np.maximum(k2,0)],np.nan); since[tk]=pv
F["days_to_earn"]=nxt.clip(upper=60); F["earn_tomorrow"]=(nxt==1).astype(float); F["days_since_earn"]=since.clip(upper=90)
y=(C.shift(-1)/C-1>=0.05)
names=list(F)
idxs=np.asarray(liquid.values&np.isfinite(C.shift(-1).values)&np.isfinite(F["sma200"].values)); 
X=np.stack([F[n].values[idxs] for n in names],1); Y=y.values[idxs]
dts=np.repeat(C.index.values[:,None],C.shape[1],1)[idxs]; cols=np.tile(np.arange(C.shape[1]),(C.shape[0],1))[idxs]
tr=dts<np.datetime64("2022-01-01"); te=~tr
print("rows",len(Y),"train",tr.sum(),"test",te.sum(),"base next-day +5% rate IS",Y[tr].mean(),"OOS",Y[te].mean())
m=HistGradientBoostingClassifier(max_depth=4,learning_rate=0.06,max_iter=250,min_samples_leaf=400,l2_regularization=5,random_state=0)
m.fit(X[tr],Y[tr]); p=m.predict_proba(X[te])[:,1]
df=pd.DataFrame({"d":dts[te],"c":cols[te],"p":p,"y":Y[te]})
nxt_open=O.shift(-1).values; nxt_close=C.shift(-1).values; c0=C.values
rows=np.nonzero(idxs)  # (i,j)
ii=rows[0][te]; jj=rows[1][te]
df["r_close_close"]=nxt_close[ii,jj]/c0[ii,jj]-1
df["r_open_close"]=nxt_close[ii,jj]/nxt_open[ii,jj]-1
df["gap_next"]=nxt_open[ii,jj]/c0[ii,jj]-1
from sklearn.metrics import roc_auc_score
print("AUC OOS",roc_auc_score(df.y,df.p))
print("base: hit",df.y.mean(),"avg close->close",df.r_close_close.mean())
for k in (3,5,10):
    top=df.sort_values(["d","p"],ascending=[True,False]).groupby("d").head(k)
    print(f"top{k}/day n={len(top)} hit+5%={top.y.mean()*100:.1f}% (base {df.y.mean()*100:.2f}%, lift {top.y.mean()/df.y.mean():.1f}x) avg close->close {top.r_close_close.mean()*100:.2f}%  open->close {top.r_open_close.mean()*100:.2f}%  avg gap {top.gap_next.mean()*100:.2f}%")
# how much is just the earnings flag?
e=F["earn_tomorrow"].values[idxs][te]==1
print("earn-tomorrow subset: hit",df.y[e].mean(),"n",e.sum(),"| no-earn hit",df.y[~e].mean())
top=df.sort_values(["d","p"],ascending=[True,False]).groupby("d").head(5); et=e[top.index.map(lambda x: df.index.get_loc(x))]
print("share of top5 that are earnings-tomorrow:",et.mean())
# importance via permutation on sample
rng=np.random.default_rng(0); s=rng.choice(te.sum(),40000,replace=False); Xs=X[te][s]; ys=Y[te][s]; base=roc_auc_score(ys,m.predict_proba(Xs)[:,1]); imp={}
for i,n in enumerate(names):
    Z=Xs.copy(); Z[:,i]=rng.permutation(Z[:,i]); imp[n]=round(base-roc_auc_score(ys,m.predict_proba(Z)[:,1]),4)
print("importance",sorted(imp.items(),key=lambda x:-x[1])[:10])
import pickle; pickle.dump((m,names),open(Path(__file__).resolve().parent/"combined_model.pkl","wb"))
