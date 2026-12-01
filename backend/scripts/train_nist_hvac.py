"""Measured HVAC forecasting experiment using public NIST NZERTF hourly data.
Same building, different operating years: temporal generalization only.
No controller commands, design loads, equipment sizing or production approval.
"""
import argparse,hashlib,io,json,re
from pathlib import Path
import numpy as np
import pandas as pd

ROOT="https://s3.amazonaws.com/nist-netzero/"
MANIFEST="https://pages.nist.gov/netzero/data/hashes.csv"
SOURCE="https://pages.nist.gov/netzero/data.html"

def fetch(url,cap):
    import requests
    with requests.get(url,stream=True,timeout=(15,60)) as r:
        r.raise_for_status()
        data=bytearray()
        for block in r.iter_content(65536):
            data.extend(block)
            if len(data)>cap:raise ValueError("Public file exceeds byte cap")
    return bytes(data)

def timestamp(df):
    for c in df.columns:
        if not re.search(r"date|time|stamp",str(c),re.I):continue
        if pd.api.types.is_numeric_dtype(df[c]):continue
        t=pd.to_datetime(df[c],format="mixed",errors="coerce",utc=True)
        if t.notna().mean()>.97 and t.dt.year.between(2013,2016).mean()>.97 and t.nunique()>7500:
            return c,t
    # Separate date/time fields.
    for d in [c for c in df if re.search("date",str(c),re.I)]:
        for h in [c for c in df if re.search("time",str(c),re.I) and c!=d]:
            t=pd.to_datetime(df[d].astype(str)+" "+df[h].astype(str),format="mixed",errors="coerce",utc=True)
            if t.notna().mean()>.97 and t.dt.year.between(2013,2016).mean()>.97:return (d,h),t
    raise ValueError("No verified hourly timestamp field")

def read_hourly(raw):
    df=pd.read_csv(io.BytesIO(raw),low_memory=False)
    c,t=timestamp(df)
    if isinstance(c,tuple):df=df.drop(columns=list(c))
    else:df=df.drop(columns=[c])
    df.index=t
    df=df.loc[~df.index.isna()].sort_index()
    # No interpolation across missing data or duplicate timestamps.
    df=df.loc[~df.index.duplicated(keep=False)]
    df=df.apply(pd.to_numeric,errors="coerce")
    df=df.replace([np.inf,-np.inf],np.nan)
    if len(df)<7500:raise ValueError("Insufficient hourly records")
    return df

def main():
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import mean_absolute_error,mean_squared_error,r2_score
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    hashes=fetch(MANIFEST,4*1024*1024);(a.output_dir/"publisher_hashes.csv").write_bytes(hashes)
    hashes_text=hashes.decode("utf-8-sig",errors="strict")
    files=[];years={};metas={}
    for year in (2014,2015):
        frames={}
        for name in ("HVAC-hour.csv","OutEnv-hour.csv","Metadata-hour.csv"):
            url=f"{ROOT}{year}-data-files/{name}"
            raw=fetch(url,12*1024*1024)
            (a.output_dir/f"{year}-{name}").write_bytes(raw)
            digest=hashlib.sha256(raw).hexdigest()
            candidates=[line for line in hashes_text.splitlines() if str(year) in line and name.lower() in line.lower()]
            published=set(x.lower() for line in candidates for x in re.findall(r"\b[0-9a-fA-F]{64}\b",line))
            if published and digest not in published:raise ValueError("Publisher SHA256 mismatch for "+url)
            files.append({"url":url,"bytes":len(raw),"sha256":digest,"publisher_sha256_verified":digest in published})
            if name=="Metadata-hour.csv":
                metas[year]=pd.read_csv(io.BytesIO(raw),dtype=str).fillna("")
            else:frames[name]=read_hourly(raw)
        years[year]=frames
        print("NIST SCHEMA",year,json.dumps({n:list(d.columns) for n,d in frames.items()}),flush=True)
    # Resolve power/energy target only from metadata descriptions and units;
    # choose using year-1 completeness, never test outcomes.
    common=set(years[2014]["HVAC-hour.csv"].columns)&set(years[2015]["HVAC-hour.csv"].columns)
    targets=[]
    for c in sorted(common):
        matches={}
        for year in (2014,2015):
            m=metas[year]
            rows=m.loc[m.apply(lambda row:any(str(v).strip()==str(c).strip() for v in row),axis=1)]
            if len(rows)!=1:break
            description=" ".join(str(v) for v in rows.iloc[0])
            matches[year]=description
        if len(matches)!=2:continue
        text=matches[2014].lower()
        if not re.search(r"power|energy|watt",text):continue
        if not re.search(r"heat pump|hvac|compressor|air handler|heating|cooling",text):continue
        if not re.search(r"\b(kw|w|kwh|wh|watts?|kilowatts?)\b",text):continue
        train=years[2014]["HVAC-hour.csv"][c]
        if train.notna().mean()<.8 or train.nunique()<25:continue
        rank=0 if re.search(r"total|whole",text) else 1
        targets.append((rank,-train.notna().sum(),c,matches))
    if not targets:
        # Use one genuinely measured, continuously varying HVAC channel with
        # explicit metadata rather than inventing a power channel name.
        for c in sorted(common):
            matches={}
            for year in (2014,2015):
                m=metas[year];rows=m.loc[m.apply(lambda row:any(str(v).strip()==str(c).strip() for v in row),axis=1)]
                if len(rows)==1:matches[year]=" ".join(str(v) for v in rows.iloc[0])
            train=years[2014]["HVAC-hour.csv"][c]
            if len(matches)==2 and train.notna().mean()>.8 and train.nunique()>100:
                targets.append((2,-train.notna().sum(),c,matches))
    if not targets:raise ValueError("No metadata-documented common measured HVAC channel")
    _,_,target,metadata=sorted(targets,key=lambda x:x[:3])[0]
    print("NIST TARGET",json.dumps({"channel":target,"metadata":metadata}),flush=True)
    weather_common=set(years[2014]["OutEnv-hour.csv"].columns)&set(years[2015]["OutEnv-hour.csv"].columns)
    weather=[c for c in sorted(weather_common) if years[2014]["OutEnv-hour.csv"][c].notna().mean()>.85 and years[2014]["OutEnv-hour.csv"][c].nunique()>50][:8]
    def features(year):
        hv=years[year]["HVAC-hour.csv"][[target]].rename(columns={target:"target"})
        weather_df=years[year]["OutEnv-hour.csv"][weather].rename(columns={c:"weather_"+str(c) for c in weather})
        f=hv.join(weather_df,how="left")
        f=f.reindex(pd.date_range(f.index.min(),f.index.max(),freq="h"))
        y=f["target"];x=pd.DataFrame(index=f.index)
        for lag in (1,2,3,24,48,168):x[f"target_lag_{lag}"]=y.shift(lag)
        for c in weather_df.columns:
            for lag in (1,24):x[c+"_lag_"+str(lag)]=f[c].shift(lag)
        x["hour_sin"]=np.sin(2*np.pi*x.index.hour/24);x["hour_cos"]=np.cos(2*np.pi*x.index.hour/24)
        x["year_sin"]=np.sin(2*np.pi*x.index.dayofyear/365.25);x["year_cos"]=np.cos(2*np.pi*x.index.dayofyear/365.25)
        # Target timestamp t uses measurements no later than t-1h. No missing
        # target imputation and no future readings used as features.
        ok=y.notna()&x.notna().all(axis=1)
        return x.loc[ok],y.loc[ok],len(y)
    x,y,raw1=features(2014);tx,ty,raw2=features(2015)
    cut=int(len(x)*.8);tr=x.iloc[:cut];yr=y.iloc[:cut];dv=x.iloc[cut:];dy=y.iloc[cut:]
    if min(len(tr),len(dv),len(tx))<500:raise ValueError("Too few complete lagged rows")
    models={"ridge":make_pipeline(StandardScaler(),Ridge(alpha=10)),
            "hist_gradient_boosting":HistGradientBoostingRegressor(max_iter=160,max_leaf_nodes=31,l2_regularization=5,random_state=44)}
    def metrics(a,b):
        return {"mae":float(mean_absolute_error(a,b)),"rmse":float(mean_squared_error(a,b)**.5),"r2":float(r2_score(a,b))}
    dev={}
    for name,m in models.items():
        m.fit(tr,yr);dev[name]=metrics(dy,m.predict(dv))
    winner=min(dev,key=lambda name:dev[name]["mae"]);model=models[winner];pred=model.predict(tx)
    report={"source":SOURCE,"attribution":"NIST Net-Zero Energy Residential Test Facility (NZERTF), 2013–2014 and 2015–2016 measured hourly data. Open and free per NIST.","files":files,
            "target_channel":target,"metadata":metadata,"weather_channels":weather,"train_rows":len(tr),"development_rows":len(dv),"test_rows":len(tx),
            "raw_hour_slots":{"year1":raw1,"year2":raw2},"development":dev,"selected":winner,
            "test":metrics(ty,pred),"persistence_baseline":metrics(ty,tx["target_lag_1"]),
            "seasonal_baseline":metrics(ty,tx["target_lag_24"]),
            "scope":"One-hour-ahead forecasting of a measured channel in the same NIST test house, held-out operating year. Sensor anomalies may remain; complete-case evaluation. Metrics in native channel units, not whole-building engineering accuracy. No sizing or safety decisions.",
            "production_approved":False}
    pd.DataFrame({"observed":ty,"prediction":pred,"persistence":tx["target_lag_1"]}).to_csv(a.output_dir/"heldout_predictions.csv",index_label="timestamp")
    (a.output_dir/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print("NIST MEASURED EVALUATION "+json.dumps(report),flush=True)
if __name__=="__main__":main()
