import pandas as pd, numpy as np, pickle
tx=pd.read_pickle("tx.pkl"); px=pickle.load(open("px.pkl","rb")); spy=px["SPY"]
tx=tx[tx.tk.isin(px)]
months=pd.date_range("2021-04-30","2026-03-31",freq="BME")
rec=[]
g={k:v.sort_values("date") for k,v in tx.groupby("tk")}
for tk,p in px.items():
    if tk=="SPY" or len(p)<300: continue
    t=g.get(tk, tx.iloc[:0])
    for D in months:
        idx=p.index.searchsorted(D,side="right")   # first bar AFTER D = entry (no look-ahead)
        if idx+60>=len(p) or idx<130: continue
        w=t[(t.date>D-pd.Timedelta(days=90))&(t.date<=D)]
        s=w[w.TRANS_CODE=="S"]; b=w[w.TRANS_CODE=="P"]
        e=p.iloc[idx]; si=spy.index.searchsorted(p.index[idx]); se=spy.iloc[si]
        r20=p.iloc[idx+20]/e-1-(spy.iloc[min(si+20,len(spy)-1)]/se-1)
        r60=p.iloc[idx+60]/e-1-(spy.iloc[min(si+60,len(spy)-1)]/se-1)
        raw60=p.iloc[idx+60]/e-1
        prior=p.iloc[idx-1]/p.iloc[idx-127]-1          # 6-month run-up before (sellers sell after rises)
        rec.append(dict(tk=tk,D=D,sold=s.val.sum(),nsell=s.ACCESSION_NUMBER.nunique(),bought=b.val.sum(),
            planned=(s.val[s.plan].sum()/s.val.sum()) if len(s) else np.nan,r20=r20,r60=r60,raw60=raw60,prior=prior,
            fly=raw60>=0.20))
d=pd.DataFrame(rec); d.to_pickle("panel.pkl")
def grp(x):
    if x.bought>0: return "4 any insider BUY"
    if x.sold==0: return "0 no insider trades"
    if x.sold<1e6: return "1 sold <$1M"
    if x.sold<10e6: return "2 sold $1-10M"
    return "3 sold >$10M"
d["g"]=d.apply(grp,axis=1)
d["r60_dm"]=d.r60-d.groupby("tk").r60.transform("mean")   # vs the SAME stock's own average
print("rows",len(d),"stocks",d.tk.nunique())
agg=d.groupby("g").agg(n=("r60","size"),ex20=("r20","mean"),ex60=("r60","mean"),med60=("r60","median"),
     vs_own60=("r60_dm","mean"),fly20pct=("fly","mean"),prior6m=("prior","median"))
print((agg*[1,100,100,100,100,100,100]).round(2).to_string())
# heavy selling = >$10M AND ≥3 filings, not planned
h=d[(d.bought==0)&(d.sold>10e6)&(d.nsell>=3)]
print("\nHEAVY (>$10M, >=3 filings, no buys): n",len(h),"ex60 %.2f%%"%(h.r60.mean()*100),"vs own %.2f%%"%(h.r60_dm.mean()*100),"fly %.1f%%"%(h.fly.mean()*100))
pl=d[(d.sold>0)&(d.bought==0)&d.planned.notna()]
for lab,m in [("mostly 10b5-1 planned",pl.planned>=0.8),("mostly NOT planned",pl.planned<=0.2)]:
    x=pl[m]; print(lab,"n",len(x),"ex60 %.2f%%"%(x.r60.mean()*100),"vs own %.2f%%"%(x.r60_dm.mean()*100),"fly %.1f%%"%(x.fly.mean()*100))
# by year, sold>$10M minus none (vs own)
print("\nper-year: vs-own 60d, sold>$10M minus no-trades")
for y,x in d.groupby(d.D.dt.year):
    a=x[x.g=="3 sold >$10M"].r60_dm.mean(); b=x[x.g=="0 no insider trades"].r60_dm.mean()
    print(y, "%.2f%%"%((a-b)*100), "n_sell", (x.g=="3 sold >$10M").sum())
# bootstrap-ish SE
for k in ["3 sold >$10M","4 any insider BUY"]:
    x=d[d.g==k].r60_dm; print(k,"vs own mean %.2f%% ± %.2f%% (2 s.e., clustered-ish by month)"%(x.mean()*100, 2*x.groupby(d.loc[x.index,"D"]).mean().std()/np.sqrt(d.D.nunique())*100))
