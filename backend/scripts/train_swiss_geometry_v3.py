"""Train a stronger geometry classifier using building-disjoint development,
then evaluate on the original holdout and an independent IFC-source transfer set.
No customer data; no runtime promotion or native Revit execution."""
import argparse,hashlib,json,math,tempfile
from pathlib import Path
from collections import Counter
import numpy as np
from sklearn.ensemble import RandomForestClassifier,ExtraTreesClassifier,HistGradientBoostingClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import classification_report,confusion_matrix,f1_score,accuracy_score
from train_swiss_geometry import collect, shape_features, SOURCE, ATTRIBUTION
from verify_public_revit_fixture import FIXTURES,fetch_fixture,REPOSITORY,REVISION,LICENSE_URL

def base_features(x):
    return np.asarray(x)[:,:7]

def model_candidates():
    # Previous baseline remains an honest comparison; all candidates fit only training groups.
    return {
      "baseline_rf":Pipeline([("base",FunctionTransformer(base_features)),("forest",RandomForestClassifier(n_estimators=64,max_depth=12,min_samples_leaf=4,random_state=44,n_jobs=2,class_weight="balanced"))]),
      "shape_rf":RandomForestClassifier(n_estimators=220,max_depth=22,min_samples_leaf=3,random_state=44,n_jobs=2,class_weight="balanced"),
      "shape_extra":ExtraTreesClassifier(n_estimators=240,max_depth=24,min_samples_leaf=3,random_state=44,n_jobs=2,class_weight="balanced"),
      "shape_hgb":HistGradientBoostingClassifier(max_iter=180,learning_rate=.075,max_leaf_nodes=31,min_samples_leaf=18,l2_regularization=1.0,random_state=44,class_weight="balanced"),
    }

def xy(rows):
    return [r["features"] for r in rows],[r["label"] for r in rows]

def evaluate(model,rows):
    x,y=xy(rows);pred=model.predict(x);p=model.predict_proba(x).max(axis=1)
    labels=sorted(set(y)|set(pred))
    acceptance={}
    for threshold in (.7,.8,.9):
        selected=p>=threshold
        count=int(selected.sum())
        acceptance[str(threshold)]={"accepted":count,"correct":int(((pred==y)&selected).sum()),
          "accuracy_among_accepted":float((pred[selected]==np.asarray(y)[selected]).mean()) if count else None}
    return {"count":len(y),"correct":int((pred==y).sum()),"accuracy":float(accuracy_score(y,pred)),
      "macro_f1":float(f1_score(y,pred,average="macro",zero_division=0)),
      "labels":labels,"confusion":confusion_matrix(y,pred,labels=labels).tolist(),
      "per_class":classification_report(y,pred,labels=labels,output_dict=True,zero_division=0),"thresholds":acceptance}

def external_rows():
    import ifcopenshell,ifcopenshell.geom
    from shapely.geometry import MultiPoint
    source=next(x for x in FIXTURES if "slim.ifc" in x[0])
    name,size,digest=source
    rows=[];counts={};invalid={}
    with tempfile.TemporaryDirectory(prefix="independent-ifc-geometry-") as tmp:
        model=ifcopenshell.open(str(fetch_fixture(name,size,digest,Path(tmp))))
        settings=ifcopenshell.geom.settings()
        settings.set("use-world-coords",False)
        for label,typ in (("WALL","IfcWall"),("COLUMN","IfcColumn"),("DOOR","IfcDoor"),("WINDOW","IfcWindow")):
            seen=set(); counts[label]=len(model.by_type(typ)); invalid[label]=0; eligible=0
            # Fixed cap and deterministic entity order, without reading identifiers into artifacts.
            for entity in sorted(model.by_type(typ),key=lambda e:e.id())[:120]:
                if eligible>=60:break
                try:
                    shape=ifcopenshell.geom.create_shape(settings,entity)
                    mesh=shape.geometry
                    vertices=np.asarray(mesh.verts,dtype=float).reshape(-1,3)
                    if len(vertices)<3 or not np.isfinite(vertices).all():raise ValueError("Invalid mesh")
                    footprint=MultiPoint(vertices[:,:2]).convex_hull
                    if footprint.geom_type!="Polygon" or not footprint.is_valid:raise ValueError("Invalid projected hull")
                    area=footprint.area;perimeter=footprint.length;rect=footprint.minimum_rotated_rectangle
                    coords=list(rect.exterior.coords)
                    sides=sorted(math.dist(coords[j][:2],coords[j+1][:2]) for j in range(4))
                    a,b=sides[0],sides[-1]
                    if min(a,b,area,perimeter)<=0 or max(a,b)>1000:raise ValueError("Out of bounds")
                    feats=shape_features(footprint)
                    key=tuple(feats[:7])
                    if key in seen:continue
                    seen.add(key);eligible+=1
                    rows.append({"features":feats,"label":label})
                except Exception:
                    invalid[label]+=1
    if len(rows)<10 or len(set(r["label"] for r in rows))<2:raise ValueError("Insufficient independent projected geometry")
    return rows,{"name":name,"source":REPOSITORY,"revision":REVISION,"sha256":digest,"license":"MIT",
       "license_url":LICENSE_URL,"attribution":"Copyright (c) 2021 magnetar-io","source_entity_counts":counts,
       "invalid_geometry_counts":invalid,"unique_projected_hulls":dict(Counter(r["label"] for r in rows)),
       "scope":"Independent repository, one public IFC reference model. Convex hulls of local XY mesh vertices, not the same annotation/shape distribution as Swiss Dwellings. Transfer stress test, not general drawing validation."}

def main():
    p=argparse.ArgumentParser();p.add_argument("--archive",required=True,type=Path);p.add_argument("--output-dir",required=True,type=Path);a=p.parse_args()
    rows,sha,invalid=collect(a.archive,enhanced=True)
    train=[r for r in rows if r["split"]=="train"];test=[r for r in rows if r["split"]=="test"]
    dev=[r for r in train if int(hashlib.sha256(("v2-dev:"+r["group"]).encode()).hexdigest()[:8],16)%5==0]
    dev_groups={d["group"] for d in dev}
    fit=[r for r in train if r["group"] not in dev_groups]
    assert min(len(fit),len(dev),len(test))>100
    assert not {r["group"] for r in fit}&{r["group"] for r in dev}
    assert not {r["group"] for r in train}&{r["group"] for r in test}
    candidates=model_candidates();scores={}
    for name,model in candidates.items():
        model.fit(*xy(fit)); scores[name]=evaluate(model,dev)
        print("DEVELOPMENT",name,scores[name]["macro_f1"],flush=True)
    winner=max(scores,key=lambda name:scores[name]["macro_f1"])
    # Keep the development split out of fitting so it can calibrate abstention.
    final=candidates[winner]
    baseline=candidates["baseline_rf"]
    dev_x,dev_y=xy(dev)
    dev_pred=final.predict(dev_x);dev_conf=final.predict_proba(dev_x).max(axis=1)
    threshold=None
    for t in np.arange(.50,.996,.005):
        accepted=dev_conf>=t
        if accepted.sum()>=max(50,.20*len(dev_y)) and float((dev_pred[accepted]==np.asarray(dev_y)[accepted]).mean())>=.95:
            threshold=float(t);break
    def selective(model,rows):
        x,y=xy(rows);pred=model.predict(x);conf=model.predict_proba(x).max(axis=1)
        mask=conf>=threshold if threshold is not None else np.zeros(len(y),dtype=bool)
        n=int(mask.sum())
        return {"total":len(y),"accepted":n,"correct":int(((pred==y)&mask).sum()),
                "precision":float((pred[mask]==np.asarray(y)[mask]).mean()) if n else None,
                "coverage":n/len(y)}
    external,manifest=external_rows()
    report={"source_url":SOURCE,"source_archive_sha256":sha,"attribution":ATTRIBUTION,"license":"CC BY 4.0","invalid_rows":invalid,
      "train_rows":len(train),"dev_rows":len(dev),"test_rows":len(test),"train_buildings":len({r["group"] for r in train}),
      "dev_buildings":len({r["group"] for r in dev}),"test_buildings":len({r["group"] for r in test}),
      "selection":"Building-disjoint development macro F1 only","selected":winner,"development":scores,
      "baseline_holdout":evaluate(baseline,test),"candidate_holdout":evaluate(final,test),
      "independent_source":manifest,"baseline_independent":evaluate(baseline,external),"candidate_independent":evaluate(final,external),
      "abstention_threshold":threshold,"selective_development":selective(final,dev),
      "selective_holdout":selective(final,test),"selective_independent":selective(final,external),
      "promotion_gate_met":False,"production_approved":False}
    # No unsafe pickle/joblib artifact. Serialize only fitted, executable-free forest data.
    a.output_dir.mkdir(parents=True,exist_ok=True)
    forest=final.named_steps["forest"] if isinstance(final,Pipeline) else final
    if hasattr(forest,"estimators_"):
        trees=[]
        for estimator in forest.estimators_:
            t=estimator.tree_;trees.append({"left":t.children_left.tolist(),"right":t.children_right.tolist(),"feature":t.feature.tolist(),"threshold":t.threshold.tolist(),"values":t.value[:,0,:].tolist()})
        (a.output_dir/"geometry_model.json").write_text(json.dumps({"format":"swiss_geometry_forest_v3","classes":forest.classes_.tolist(),"trees":trees,"feature_count":7 if isinstance(final,Pipeline) else 18,"abstention_threshold":threshold}))
    else:
        report["model_artifact"]="Selected histogram boosting model is evaluation-only; non-executable serialization not implemented."
    (a.output_dir/"geometry_evaluation.json").write_text(json.dumps(report,indent=2))
    print("GEOMETRY V2",json.dumps({"selected":winner,"train":len(train),"dev":len(dev),"test":len(test),
      "baseline_holdout":report["baseline_holdout"]["accuracy"],"candidate_holdout":report["candidate_holdout"]["accuracy"],
      "independent_count":len(external),"baseline_independent":report["baseline_independent"]["accuracy"],"candidate_independent":report["candidate_independent"]["accuracy"],"holdout_macro_f1":report["candidate_holdout"]["macro_f1"],"independent_macro_f1":report["candidate_independent"]["macro_f1"],"external_classes":manifest["unique_projected_hulls"],"selective_development":report["selective_development"],"selective_holdout":report["selective_holdout"],"selective_independent":report["selective_independent"]}),flush=True)

if __name__=="__main__":main()
