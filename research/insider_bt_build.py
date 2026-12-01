import zipfile, pandas as pd, glob
rows=[]
for f in sorted(glob.glob("*_form345.zip")):
    try: z=zipfile.ZipFile(f)
    except Exception: continue
    s=pd.read_csv(z.open("SUBMISSION.tsv"),sep="\t",dtype=str,quoting=3,on_bad_lines="skip"); s["AFF10B5ONE"]=s.get("AFF10B5ONE")
    s=s[s.DOCUMENT_TYPE.isin(["4","4/A"])]
    t=pd.read_csv(z.open("NONDERIV_TRANS.tsv"),sep="\t",dtype=str,quoting=3,on_bad_lines="skip",usecols=["ACCESSION_NUMBER","TRANS_CODE","TRANS_SHARES","TRANS_PRICEPERSHARE"])
    t=t[t.TRANS_CODE.isin(["P","S"])]
    o=pd.read_csv(z.open("REPORTINGOWNER.tsv"),sep="\t",dtype=str,quoting=3,on_bad_lines="skip",usecols=["ACCESSION_NUMBER","RPTOWNER_RELATIONSHIP","RPTOWNER_TITLE"]).drop_duplicates("ACCESSION_NUMBER")
    m=t.merge(s,on="ACCESSION_NUMBER").merge(o,on="ACCESSION_NUMBER",how="left")
    rows.append(m); print(f,len(m))
d=pd.concat(rows)
d["val"]=pd.to_numeric(d.TRANS_SHARES,errors="coerce")*pd.to_numeric(d.TRANS_PRICEPERSHARE,errors="coerce")
d["date"]=pd.to_datetime(d.FILING_DATE,format="%d-%b-%Y",errors="coerce")
d["tk"]=d.ISSUERTRADINGSYMBOL.str.upper().str.strip()
d["plan"]=d.AFF10B5ONE.fillna("0").isin(["1","true","TRUE"])
d=d.dropna(subset=["val","date","tk"]); d=d[d.val>0]
d[["tk","date","TRANS_CODE","val","plan","RPTOWNER_RELATIONSHIP","RPTOWNER_TITLE","ACCESSION_NUMBER"]].to_pickle("tx.pkl")
print(len(d), d.TRANS_CODE.value_counts().to_dict(), d.date.min(), d.date.max(), "plan share of S", d[d.TRANS_CODE=="S"].plan.mean())
