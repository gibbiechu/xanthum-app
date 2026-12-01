import json,sys
import numpy as np,pandas as pd
from pathlib import Path
sys.path.insert(0,'.')
from us_strategy_search import panel
P=panel();C=P["Close"];idx=C.index
ed=json.load(open('../backtest_data_us/earn_dates.json'))
def prof(tk):
    out=[]
    for s in sorted(ed.get(tk,[])):
        t=pd.Timestamp(s).tz_convert("America/New_York");d=t.tz_localize(None).normalize()
        if t.hour>9 or(t.hour==9 and t.minute>=30):d+=pd.Timedelta(days=1)
        p=idx.searchsorted(d)
        if p<6 or p>=len(idx):continue
        c=C[tk].values
        out.append((idx[p].date(),c[p]/c[p-1]-1,c[p]/c[p-5]-1))  # reaction move; 5d-before-close to reaction close
    return out
for tk in ("CRM","NOW","ORCL","ADBE","NVDA"):
    if tk not in C.columns:continue
    r=prof(tk);m=np.array([x[1] for x in r]);h=np.array([x[2] for x in r])
    print(tk,len(r),"reaction up %.0f%% avg %+.1f%% | buy 5d before, hold thru: avg %+.1f%% win %.0f%%"%((m>0).mean()*100,m.mean()*100,h.mean()*100,(h>0).mean()*100))
    if tk=="CRM":print([ (str(a),round(b*100,1)) for a,b,_ in r[-8:]])
