"""Acquire official CC BY 4.0 measured UCI energy data; chronological forecast.
Not HVAC sizing, other-building generalization or engineering certification.
"""
import argparse,hashlib,io,json,zipfile
from pathlib import Path
import requests,numpy as np,pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_absolute_error,mean_squared_error,r2_score
SOURCE="https://archive.ics.uci.edu/static/public/374/appliances+energy+prediction.zip"
ATTRIBUTION="Candanedo, L. (2017). Appliances Energy Prediction [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5VC8G. CC BY 4.0."

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    with requests.get(SOURCE,stream=True,timeout=(20,90)) as r:
        r.raise_for_status();data=bytearray()
        for part in r.iter_content(65536):
            data.extend(part)
            if len(data)>20*1024*1024:raise ValueError("Source archive exceeds cap")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files=[i for i in z.infolist() if i.filename.rsplit("/",1)[-1]=="energydata_complete.csv"]
        if len(files)!=1 or files[0].file_size>20*1024*1024:raise ValueError("Unexpected source archive")
        raw=z.read(files[0])
    df=pd.read_csv(io.BytesIO(raw));expected={"date","Appliances","lights","T_out","RH_out","T1","RH_1"}
    if len(df)!=19735 or not expected<=set(df.columns):raise ValueError("Unexpected dataset schema")
    t=pd.to_datetime(df.pop("date"),errors="raise")
    if not t.is_monotonic_increasing or not (t.diff().dropna()==pd.Timedelta(minutes=10)).all():raise ValueError("Non-contiguous ten minute timestamps")
    df.index=t;df=df.drop(columns=["rv1","rv2"],errors="ignore").apply(pd.to_numeric,errors="raise")
    y=df["Appliances"];x=pd.DataFrame(index=t)
    for col in df.columns:
        for lag in ((1,2,3,6,12,144) if col=="Appliances" else (1,6)):
            x[str(col)+"_lag_"+str(lag)]=df[col].shift(lag)
    x["sin_hour"]=np.sin(2*np.pi*(t.dt.hour*60+t.dt.minute).to_numpy()/1440)
    x["cos_hour"]=np.cos(2*np.pi*(t.dt.hour*60+t.dt.minute).to_numpy()/1440)
    x["weekday"]=t.dt.dayofweek.to_numpy()
    ok=x.notna().all(axis=1)&y.notna();x=x.loc[ok];y=y.loc[ok]
    a1=int(len(x)*.6);a2=int(len(x)*.8)
    tr=x.iloc[:a1];yr=y.iloc[:a1];dv=x.iloc[a1:a2];dy=y.iloc[a1:a2];te=x.iloc[a2:];ty=y.iloc[a2:]
    models={"ridge":make_pipeline(StandardScaler(),Ridge(alpha=10)),
        "hist_gradient_boosting":HistGradientBoostingRegressor(max_iter=180,max_leaf_nodes=31,l2_regularization=5,random_state=42)}
    def metrics(y,p):
        return {"mae_Wh":float(mean_absolute_error(y,p)),"rmse_Wh":float(mean_squared_error(y,p)**.5),"r2":float(r2_score(y,p))}
    dev={}
    for name,m in models.items():m.fit(tr,yr);dev[name]=metrics(dy,m.predict(dv))
    winner=min(dev,key=lambda k:dev[k]["mae_Wh"]);pred=np.maximum(0,models[winner].predict(te))
    report={"source":SOURCE,"source_doi":"10.24432/C5VC8G","license":"CC BY 4.0","attribution":ATTRIBUTION,
        "archive_sha256":hashlib.sha256(data).hexdigest(),"csv_sha256":hashlib.sha256(raw).hexdigest(),"csv_bytes":len(raw),
        "acquired_records":len(df),"train_rows":len(tr),"development_rows":len(dv),"test_rows":len(te),
        "selected":winner,"development":dev,"test":metrics(ty,pred),"persistence":metrics(ty,te["Appliances_lag_1"]),
        "previous_day":metrics(ty,te["Appliances_lag_144"]),
        "scope":"Next 10-minute measured appliance energy (Wh) in one low-energy house; chronological holdout, prior observations only. No broader engineering or cross-building claim.",
        "production_approved":False}
    (a.output_dir/"energydata_complete.csv").write_bytes(raw)
    pd.DataFrame({"actual_Wh":ty,"prediction_Wh":pred,"persistence_Wh":te["Appliances_lag_1"]}).to_csv(a.output_dir/"heldout_predictions.csv")
    (a.output_dir/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print("UCI MEASURED EVALUATION "+json.dumps(report),flush=True)
if __name__=="__main__":main()
