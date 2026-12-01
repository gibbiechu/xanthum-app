import json,statistics as st,collections,math,sys
R=json.load(open('insider_daytrade_bt_20261028_rows.json'))
ok=[r for r in R if 'OPEN_close' in r]
print('graded',len(ok),'skip',collections.Counter(r.get('skip') for r in R if 'skip' in r))
G={'insider':['insider'],'activist(13D)':['activist'],'footprint':['footprint'],'news':['news'],'gov':['gov','contract'],'takeover':['takeover'],'ALL':None}
def s(v):
    v=[x for x in v if x is not None]
    if not v: return '-'
    m=st.mean(v); sd=st.pstdev(v) if len(v)>1 else 0
    return f"{m:+.2f}% med {st.median(v):+.2f} win {100*sum(x>0 for x in v)/len(v):.0f}% n{len(v)} ±{1.96*sd/math.sqrt(len(v)):.2f}"
for g,ks in G.items():
    rr=[r for r in ok if ks is None or r['kind'] in ks]
    if not rr: continue
    print(f"\n== {g} ({len(rr)})")
    for f in ['PRE_close','PRE_T1','PRE_D1','PRE_T2S3','PRE_T3S3','OPEN_T2S3','OPEN_close','OPEN_T1','OPEN_T2','PRE_T2','OPEN_D1','OPEN_D2','max_up_from_open','max_up_from_pre','max_down_from_open','spy']:
        print(f"  {f:18s}", s([r.get(f) for r in rr]))
print()
for r in sorted(ok,key=lambda r:-r['OPEN_close'])[:12]+sorted(ok,key=lambda r:r['OPEN_close'])[:8]:
    print(r['day'],r['ticker'],r['kind'],f"open→close {r['OPEN_close']:+.1f} maxup {r['max_up_from_open']:+.1f} pre→close {r['PRE_close']:+.1f} D2 {r['OPEN_D2'] if r['OPEN_D2'] is None else round(r['OPEN_D2'],1)}",r['headline'][:50])
