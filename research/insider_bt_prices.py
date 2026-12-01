import json, pandas as pd, yfinance as yf, pickle
ct=json.load(open("company_tickers.json")); rows=list(ct.values()) if isinstance(ct,dict) else ct
tx=pd.read_pickle("tx.pkl"); active=set(tx.tk)
uni=[]
for r in rows:
    t=r["ticker"].upper()
    if t in active and "-" not in t and t not in uni: uni.append(t)
    if len(uni)>=900: break
print("universe",len(uni),uni[:10])
out={}
for i in range(0,len(uni),150):
    ch=uni[i:i+150]
    df=yf.download(ch+["SPY"],start="2020-12-01",progress=False,threads=8,auto_adjust=True)["Close"]
    for c in df.columns: out[c]=df[c].dropna()
    print(i,len(out))
pickle.dump(out,open("px.pkl","wb"))
