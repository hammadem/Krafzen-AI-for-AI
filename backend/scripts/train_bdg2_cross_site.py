"""Independent measured building electricity and chilled-water forecast.
License: upstream CC BY-SA; keep source-derived evidence under same license.
No runtime promotion, sizing, equipment recommendations, or physical safety claims.
"""
import argparse,hashlib,json,re
from pathlib import Path
import requests,numpy as np,pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_absolute_error,mean_squared_error,r2_score

REPO="buds-lab/building-data-genome-project-2"
REV="9b97ccbe90096aff42ed4fd6493bf7ae692d7118"
SOURCES={
"electricity":("b6ffc9b4dfcefe5c753594730a08ae822b0d50fec6815abb8f185591e6c630a3",174977911),
"chilledwater":("8211aaf210379af50cbf7af87579d12414c3500d3e3f4dea725761c93a172bcd",77005463)}
ATTRIBUTION="Miller et al. Building Data Genome Project 2 (2020), DOI 10.1038/s41597-020-00712-x; upstream data CC BY-SA 4.0."

def download(name,out):
    sha,size=SOURCES[name];path=out/(name+"_cleaned.csv")
    url=f"https://media.githubusercontent.com/media/{REPO}/{REV}/data/meters/cleaned/{path.name}"
    h=hashlib.sha256();n=0
    with requests.get(url,stream=True,timeout=(20,120)) as r:
        r.raise_for_status()
        with path.open("wb") as f:
            for b in r.iter_content(1024*1024):
                n+=len(b)
                if n>size:raise ValueError("Oversize upstream LFS object")
                h.update(b);f.write(b)
    if n!=size or h.hexdigest()!=sha:raise ValueError("LFS source integrity mismatch")
    return path,{"url":url,"sha256":sha,"bytes":n,"license":"CC BY-SA 4.0"}

def groups(columns):
    # Publisher identifiers use site prefixes; hold out complete sites.
    by={}
    for c in columns:
        site=c.split("_")[0]
        if not re.fullmatch(r"[A-Za-z0-9-]{2,40}",site):continue
        by.setdefault(site,[]).append(c)
    if len(by)<5:raise ValueError("Not enough independent source sites")
    order=sorted(by,key=lambda x:hashlib.sha256(("bdg2-site-v1:"+x).encode()).hexdigest())
    n=max(1,len(order)//5)
    return {"test":order[:n],"development":order[n:2*n],"train":order[2*n:]},by

def dataset(path):
    headers=pd.read_csv(path,nrows=0).columns.tolist()
    timestamp=headers[0]
    splits,by=groups(headers[1:])
    selected={split:[c for site in sites for c in sorted(by[site],key=lambda x:hashlib.sha256(x.encode()).hexdigest())[:12]] for split,sites in splits.items()}
    df=pd.read_csv(path,usecols=[timestamp]+sum(selected.values(),[]))
    idx=pd.to_datetime(df.pop(timestamp),errors="raise")
    if not idx.is_monotonic_increasing or idx.duplicated().any():raise ValueError("Invalid chronological source")
    df.index=idx
    df=df.apply(pd.to_numeric,errors="coerce").replace([np.inf,-np.inf],np.nan)
    df=df.reindex(pd.date_range(df.index.min(),df.index.max(),freq="h"))
    data={};summary={}
    for split,cols in selected.items():
        xs=[];ys=[];ids=[];records=[]
        for c in cols:
            y=df[c].where(df[c]>=0)
            # Scale from past first 14 days of each meter, never future target data.
            history=y.iloc[:336] if split!="test" else y.loc[y.index.year==2016]
            # Positive historical scale handles seasonal cooling meters without using future labels.
            positive=history[history>0]
            scale=positive.median() if len(positive)>=48 else np.nan
            if not np.isfinite(scale) or scale<=0:continue
            x=pd.DataFrame(index=df.index)
            for lag in (1,2,3,24,48,168):x["lag"+str(lag)]=y.shift(lag)/scale
            x["sin_hour"]=np.sin(2*np.pi*x.index.hour/24)
            x["cos_hour"]=np.cos(2*np.pi*x.index.hour/24)
            x["weekday"]=x.index.dayofweek
            x["sin_year"]=np.sin(2*np.pi*x.index.dayofyear/365.25)
            x["cos_year"]=np.cos(2*np.pi*x.index.dayofyear/365.25)
            keep=(y.notna()&x.notna().all(axis=1))
            keep.iloc[:336]=False
            # Simultaneously hold out sites and time: 2016 only train/dev, 2017 only test.
            keep&=(x.index.year== (2017 if split=="test" else 2016))
            valid=np.flatnonzero(keep.to_numpy())
            if len(valid)<500:continue
            # Deterministic evenly spread sample cap per meter; preserves seasonal coverage.
            if len(valid)>1200:valid=valid[np.linspace(0,len(valid)-1,1200,dtype=int)]
            xx=x.iloc[valid];yy=y.iloc[valid]/scale
            xs.append(xx.to_numpy());ys.append(yy.to_numpy());ids.extend([c]*len(valid))
            records.append({"meter":c,"rows":len(valid),"normalization":"median positive past readings; test uses 2016 only"})
        if len(records)<3:raise ValueError("Insufficient complete meters in "+split)
        data[split]=(np.concatenate(xs),np.concatenate(ys),np.asarray(ids))
        summary[split]={"sites":splits[split],"meters":len(records),"rows":sum(r["rows"] for r in records),"records":records}
    return data,summary

def metrics(y,p,ids):
    by=[]
    for i in sorted(set(ids)):
        m=ids==i
        by.append(float(mean_absolute_error(y[m],p[m])))
    return {"normalized_mae":float(mean_absolute_error(y,p)),"normalized_rmse":float(mean_squared_error(y,p)**.5),
            "r2":float(r2_score(y,p)),"mean_meter_mae":float(np.mean(by)),"median_meter_mae":float(np.median(by))}

def run(name,out):
    path,source=download(name,out);data,summary=dataset(path)
    x,y,ids=data["train"];dx,dy,di=data["development"];tx,ty,ti=data["test"]
    models={"ridge":make_pipeline(StandardScaler(),Ridge(alpha=10)),
            "hist_gradient_boosting":HistGradientBoostingRegressor(max_iter=180,max_leaf_nodes=31,l2_regularization=5,random_state=42)}
    dev={}
    for k,m in models.items():
        m.fit(x,y);dev[k]=metrics(dy,np.maximum(0,m.predict(dx)),di)
    dev["persistence"]=metrics(dy,dx[:,0],di)
    dev["previous_day"]=metrics(dy,dx[:,3],di)
    winner=min(dev,key=lambda k:dev[k]["mean_meter_mae"])
    pred=tx[:,0] if winner=="persistence" else tx[:,3] if winner=="previous_day" else np.maximum(0,models[winner].predict(tx))
    result={"source":source,"splits":summary,"selected":winner,"development":dev,"test":metrics(ty,pred,ti),
            "persistence":metrics(ty,tx[:,0],ti),"previous_day":metrics(ty,tx[:,3],ti),
            "scope":"One-hour-ahead metered load forecast on entirely unseen sites and later year; prior observed meter values supplied. Scale-normalized errors, not design or physical verification."}
    # Retain results/manifest rather than duplicating hundreds of MB of source.
    path.unlink()
    print("BDG2 "+name+" "+json.dumps({**result,"splits":{s:{k:v for k,v in r.items() if k!="records"} for s,r in summary.items()}}),flush=True)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True,type=Path);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    license_url=f"https://raw.githubusercontent.com/{REPO}/{REV}/LICENSE"
    r=requests.get(license_url,timeout=30);r.raise_for_status()
    if "Attribution-ShareAlike 4.0" not in r.text:raise ValueError("Unexpected source license")
    (a.output_dir/"UPSTREAM_LICENSE.txt").write_text(r.text)
    report={"revision":REV,"attribution":ATTRIBUTION,"license":"CC BY-SA 4.0","production_approved":False,"datasets":{}}
    for name in SOURCES:
        report["datasets"][name]=run(name,a.output_dir)
        (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
if __name__=="__main__":main()
