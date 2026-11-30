"""Separate four-class native IFC geometry classifier; NOT a replacement
for the eight-class Swiss polygon task. No class names in features.
"""
import argparse,json,math,hashlib
from pathlib import Path
from collections import Counter
import numpy as np
import ifcopenshell.geom
from sklearn.ensemble import RandomForestClassifier,ExtraTreesClassifier,HistGradientBoostingClassifier
from sklearn.metrics import classification_report,confusion_matrix,f1_score,accuracy_score
from model_quality_metrics import selective_class_metrics,selective_class_gate
from gni_bim_corpus import load_models,CLASSES,ATTRIBUTION,SOURCE

def shape_features(v):
    # Geometry only; no IDs, IFC type, material, product names, placement or metadata.
    v=np.unique(np.round(v,5),axis=0)
    if len(v)<4 or not np.isfinite(v).all():raise ValueError("Invalid mesh")
    centered=v-v.mean(axis=0)
    cov=np.cov(centered.T);eig=np.maximum(np.linalg.eigvalsh(cov),0)
    cov2=np.cov(centered[:,:2].T);e2,axes=np.linalg.eigh(cov2)
    widths=np.sort(np.ptp(centered[:,:2]@axes,axis=0));z=float(np.ptp(v[:,2]))
    a,b=widths
    if min(a,b,z)<1e-5 or max(a,b,z)>1000:raise ValueError("Invalid bounds")
    return [float(a),float(b),z,a/b,z/b,z/a,a*b,a*b*z,
            float(eig[0]/max(eig[-1],1e-10)),float(eig[1]/max(eig[-1],1e-10)),
            math.log1p(len(v)),float(len(np.unique(v[:,2]))),
            float(np.mean((v[:,2]-v[:,2].min())/z)),
            float(np.std((v[:,2]-v[:,2].min())/z))]
def collect(archive,split,limit):
    rows=[];seen=set();skips=Counter();models=set();settings=ifcopenshell.geom.settings();settings.set("use-world-coords",False)
    for digest,model in load_models(archive,split,limit):
        before=len(rows)
        for label,kind in CLASSES.items():
            entities=sorted(model.by_type(kind),key=lambda e:hashlib.sha256((digest+":"+str(e.id())).encode()).hexdigest())
            accepted=0
            for obj in entities[:64]:
                if accepted>=24:break
                try:
                    shape=ifcopenshell.geom.create_shape(settings,obj)
                    features=shape_features(np.array(shape.geometry.verts,dtype=float).reshape(-1,3))
                    key=hashlib.sha256(json.dumps([round(v,5) for v in features]).encode()).hexdigest()
                    if key in seen:continue
                    seen.add(key);rows.append((digest,label,key,features));accepted+=1
                except Exception:skips[label]+=1
        if len(rows)>before:models.add(digest)
    print("COLLECTED",split,len(rows),"models",len(models),"classes",dict(Counter(r[1] for r in rows)),flush=True)
    return rows,dict(skips)
def fit_xy(rows):return np.array([r[3] for r in rows]),np.array([r[1] for r in rows])
def report(model,rows,threshold):
    x,y=fit_xy(rows);p=model.predict_proba(x);pred=model.classes_[p.argmax(1)]
    accepted=p.max(1)>=threshold;n=int(accepted.sum());correct=int((pred==y).sum())
    result={"total":len(y),"correct":correct,"accuracy":correct/len(y),"macro_f1":float(f1_score(y,pred,labels=sorted(CLASSES),average="macro",zero_division=0)),
       "classes":classification_report(y,pred,labels=sorted(CLASSES),output_dict=True,zero_division=0),"accepted":n,
       "accepted_correct":int(((pred==y)&accepted).sum()),"accepted_accuracy":float((pred[accepted]==y[accepted]).mean()) if n else 0,
       "coverage":n/len(y),"threshold":threshold,
       "selective_classes":selective_class_metrics(y,pred,accepted,sorted(CLASSES))}
    return result
def main():
    p=argparse.ArgumentParser();p.add_argument("--train",required=True);p.add_argument("--external",required=True);p.add_argument("--out",type=Path,required=True);args=p.parse_args()
    rows,skips=collect(args.train,"train",48)
    # Assignment files may share the same reference geometry; dev is only a
    # model-selection partition, not an independent building claim.
    dev=[r for r in rows if int(r[0][:8],16)%5==0];fit=[r for r in rows if int(r[0][:8],16)%5!=0]
    assert len(fit)>100 and len(dev)>30 and set(r[1] for r in fit)==set(CLASSES)
    candidates={"rf":RandomForestClassifier(n_estimators=200,max_depth=18,min_samples_leaf=2,random_state=44,n_jobs=2,class_weight="balanced"),
                "extra":ExtraTreesClassifier(n_estimators=240,max_depth=22,min_samples_leaf=2,random_state=44,n_jobs=2,class_weight="balanced"),
                "hist":HistGradientBoostingClassifier(max_iter=160,max_leaf_nodes=31,l2_regularization=1,random_state=44,class_weight="balanced")}
    scores={}
    for name,m in candidates.items():
        m.fit(*fit_xy(fit));scores[name]=report(m,dev,.9)
        print("DEV",name,scores[name]["macro_f1"],flush=True)
    name=max(scores,key=lambda k:scores[k]["macro_f1"]);model=candidates[name]
    # Choose threshold on development only. Require nontrivial coverage.
    choices=[report(model,dev,t) for t in (.70,.80,.90,.95,.98,.99)]
    eligible=[r for r in choices if r["accepted_accuracy"]>=.98 and r["coverage"]>=.5 and selective_class_gate(r["selective_classes"])]
    threshold=min(eligible,key=lambda r:r["threshold"])["threshold"] if eligible else .98
    # Freeze the exact fitted candidate used to calibrate the threshold.
    # Refitting on development rows would invalidate that calibration.
    external,invalid=collect(args.external,"external",16)
    training_hashes={r[0] for r in rows};training_shapes={r[2] for r in rows}
    overlap=sum(r[0] in training_hashes or r[2] in training_shapes for r in external)
    external=[r for r in external if r[0] not in training_hashes and r[2] not in training_shapes]
    assert external and set(r[1] for r in external)==set(CLASSES)
    result=report(model,external,threshold)
    # 50 examples per class and at least 5 model files: no tiny/imbalanced pass.
    support_ok=all(result["classes"][label]["support"]>=50 for label in CLASSES)
    gates={"macro_f1":result["macro_f1"]>=.90,"class_recall":all(result["classes"][k]["recall"]>=.85 for k in CLASSES),
           "accepted_accuracy":result["accepted_accuracy"]>=.98,"coverage":result["coverage"]>=.5,
           "class_support":support_ok,"source_support":len({r[0] for r in external})>=5,
           "no_retained_overlap":not ({r[0] for r in external}&training_hashes or {r[2] for r in external}&training_shapes),
           "development_threshold":bool(eligible),
           "selective_per_class":selective_class_gate(result["selective_classes"]),
           "serializable_model":hasattr(model,"estimators_") and all(hasattr(t,"tree_") for t in model.estimators_)}
    out={"scope":"Four IFC element classes, declared IFC labels; student models. 2026 coursework separate from 2025 assignments; paired models may correlate. Not Swiss eight-class polygon replacement or engineering approval.",
      "source":SOURCE,"attribution":ATTRIBUTION,"train_rows":len(fit),"development_rows":len(dev),"development_threshold_candidates":choices,"model":name,"development":scores,
      "external":result,"external_models":len({r[0] for r in external}),"excluded_duplicate_rows":overlap,"invalid_train":skips,"invalid_external":invalid,"gates":gates,
      "eligible_for_review":all(gates.values()),"production_approved":False}
    args.out.mkdir(parents=True,exist_ok=True);(args.out/"evaluation.json").write_text(json.dumps(out,indent=2))
    # Serialize only with explicit safe JSON forest format; non-forest winners
    # require a separate serialization review. No pickle or executable artifact.
    if hasattr(model,"estimators_") and all(hasattr(t,"tree_") for t in model.estimators_):
        trees=[]
        for est in model.estimators_:
            t=est.tree_;trees.append({"left":t.children_left.tolist(),"right":t.children_right.tolist(),"feature":t.feature.tolist(),"threshold":t.threshold.tolist(),"values":t.value[:,0,:].tolist()})
        (args.out/"model.json").write_text(json.dumps({"format":"gni_ifc_geometry_v3","classes":model.classes_.tolist(),"trees":trees,"threshold":threshold}))
    print("GNI GEOMETRY",json.dumps({k:v for k,v in out.items() if k!="development"}),flush=True)
if __name__=="__main__":main()
