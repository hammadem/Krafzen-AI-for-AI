"""Supervised IFC mesh classifier, deliberately separate from the 2D Swiss model.
Train on Revit + Duplex, choose on Esplanades, lock checkpoint, then test Clinic.
No names, IDs, IFC types, colors, materials, file names or semantic inputs to model.
"""
import argparse,json,math,tempfile
from collections import Counter
from pathlib import Path
from model_quality_sources import SOURCES,fetch,manifest
import numpy as np
from shapely.geometry import MultiPoint
from sklearn.ensemble import RandomForestClassifier,ExtraTreesClassifier,HistGradientBoostingClassifier
from sklearn.metrics import classification_report,confusion_matrix,f1_score,accuracy_score

LABELS=["COLUMN","DOOR","WALL","WINDOW"]
TYPES={"COLUMN":"IfcColumn","DOOR":"IfcDoor","WALL":"IfcWall","WINDOW":"IfcWindow"}
FEATURES=["xy_hull_area","xy_hull_perimeter","xy_min_extent","xy_max_extent","z_height","xy_aspect","hull_rectangularity","xy_compactness","height_to_width","height_to_length","mesh_surface_area","mesh_abs_signed_volume","box_fill","surface_to_box","vertex_count_log","triangle_count_log","z_layers_log"]
def extract(geom):
    v=np.asarray(geom.verts,dtype=float).reshape(-1,3)
    faces=np.asarray(geom.faces,dtype=int).reshape(-1,3)
    if len(v)<4 or len(faces)<4 or not np.isfinite(v).all() or faces.min()<0 or faces.max()>=len(v):raise ValueError("Invalid mesh")
    v=v-v.min(axis=0)
    z=float(np.ptp(v[:,2]))
    poly=MultiPoint(v[:,:2]).convex_hull
    if poly.geom_type!="Polygon" or not poly.is_valid:raise ValueError("Invalid hull")
    rect=poly.minimum_rotated_rectangle;co=list(rect.exterior.coords)
    sides=sorted(math.dist(co[i][:2],co[i+1][:2]) for i in range(4))
    a,b=sides[0],sides[-1];area=poly.area;perimeter=poly.length
    if min(a,b,z,area,perimeter)<=1e-6 or max(a,b,z)>1000:raise ValueError("Invalid extent")
    p,q,r=v[faces[:,0]],v[faces[:,1]],v[faces[:,2]]
    surface=np.linalg.norm(np.cross(q-p,r-p),axis=1).sum()/2
    volume=abs(np.einsum("ij,ij->i",p,np.cross(q,r)).sum()/6)
    box=a*b*z
    feats=[area,perimeter,a,b,z,a/b,area/(a*b),4*math.pi*area/perimeter**2,z/a,z/b,surface,volume,volume/box,surface/(2*(a*b+a*z+b*z)),math.log1p(len(v)),math.log1p(len(faces)),math.log1p(len(np.unique(np.round(v[:,2],4))))]
    if not np.isfinite(feats).all():raise ValueError("Nonfinite feature")
    return [round(float(x),5) for x in feats]

def read_source(source,folder,prior):
    import ifcopenshell,ifcopenshell.geom
    model=ifcopenshell.open(str(fetch(source,folder)))
    settings=ifcopenshell.geom.settings();settings.set("use-world-coords",False)
    rows=[];counts={};rejects={};duplicates={}
    own=set()
    for label in LABELS:
        entities=sorted(model.by_type(TYPES[label]),key=lambda e:e.id())
        counts[label]=len(entities);rejects[label]=duplicates[label]=0
        # Uniformly distributed deterministic selection, fixed cap.
        if len(entities)>500:entities=[entities[round(i*(len(entities)-1)/499)] for i in range(500)]
        for e in entities:
            try:
                shape=ifcopenshell.geom.create_shape(settings,e)
                x=extract(shape.geometry)
            except Exception:
                rejects[label]+=1;continue
            key=tuple(x)
            if key in prior or key in own:duplicates[label]+=1;continue
            own.add(key);rows.append({"x":x,"y":label})
    prior.update(own)
    details={**manifest(source),"declared_counts":counts,"rejected_geometry":rejects,"duplicates_removed":duplicates,"eligible_unique":dict(Counter(r["y"] for r in rows))}
    print("SOURCE",source["group"],json.dumps(details["eligible_unique"]),flush=True)
    return rows,details

def xy(rows):return np.asarray([r["x"] for r in rows]),np.asarray([r["y"] for r in rows])
def evaluate(model,rows):
    x,y=xy(rows);pred=model.predict(x);p=model.predict_proba(x).max(axis=1)
    summary={"count":len(y),"correct":int((pred==y).sum()),"accuracy":float(accuracy_score(y,pred)),"macro_f1":float(f1_score(y,pred,labels=LABELS,average="macro",zero_division=0)),"per_class":classification_report(y,pred,labels=LABELS,output_dict=True,zero_division=0),"confusion":confusion_matrix(y,pred,labels=LABELS).tolist()}
    return summary,p,pred,y
def select_gate(p,pred,y,threshold):
    accepted=p>=threshold;correct=accepted&(pred==y)
    n=int(accepted.sum())
    cls={k:{"count":int((y==k).sum()),"accepted":int((accepted&(y==k)).sum()),"correct":int((correct&(y==k)).sum()),"predicted_accepted":int((accepted&(pred==k)).sum()),"predicted_correct":int((correct&(pred==k)).sum())} for k in LABELS}
    return {"threshold":threshold,"accepted":n,"correct":int(correct.sum()),"total":len(y),"accepted_accuracy":float(correct.sum()/n) if n else 0,"coverage":float(n/len(y)), "per_class":cls}

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output-dir",type=Path,required=True);a=parser.parse_args()
    src={s["group"]:s for s in SOURCES};manifest_rows=[];prior=set()
    with tempfile.TemporaryDirectory() as tmp:
        train=[]
        for name in ("revit","duplex"):
            rows,m=read_source(src[name],tmp,prior);train+=rows;manifest_rows.append({**m,"split":"train"})
        dev,m=read_source(src["esplanades"],tmp,prior);manifest_rows.append({**m,"split":"development"})
        if min(len(train),len(dev))<30 or set(r["y"] for r in train)!=set(LABELS):raise ValueError("Insufficient class coverage")
        models={
         "rf":RandomForestClassifier(n_estimators=240,max_depth=14,min_samples_leaf=2,random_state=731,class_weight="balanced",n_jobs=2),
         "extra":ExtraTreesClassifier(n_estimators=240,max_depth=18,min_samples_leaf=2,random_state=731,class_weight="balanced",n_jobs=2),
         "hist":HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=15,min_samples_leaf=5,learning_rate=.08,l2_regularization=1,random_state=731,class_weight="balanced")}
        scores={}
        for name,model in models.items():
            model.fit(*xy(train));report,p,pred,y=evaluate(model,dev)
            scores[name]=report
            print("DEVELOPMENT",name,report["macro_f1"],flush=True)
        winner=max(scores,key=lambda k:scores[k]["macro_f1"])
        final=models[winner];_,p,pred,y=evaluate(final,dev)
        # Fix confidence threshold using development only, no final selection.
        choices=[select_gate(p,pred,y,t) for t in (.5,.6,.7,.8,.85,.9,.95)]
        eligible=[r for r in choices if r["accepted_accuracy"]>=.95 and r["coverage"]>=.5 and all(v["accepted"]>=max(1,.25*v["count"]) for v in r["per_class"].values() if v["count"])]
        selected=max(eligible,key=lambda r:r["coverage"]) if eligible else max(choices,key=lambda r:(r["accepted_accuracy"],r["coverage"]))
        test,m=read_source(src["clinic"],tmp,prior);manifest_rows.append({**m,"split":"independent_test"})
        if not test:raise ValueError("Empty independent test")
        report,p,pred,y=evaluate(final,test)
        gated=select_gate(p,pred,y,selected["threshold"])
    gates={"test_macro_f1_at_least_85_percent":report["macro_f1"]>=.85,"test_accuracy_at_least_90_percent":report["accuracy"]>=.90,"every_test_class_at_least_10_unique":all(v["count"]>=10 for v in gated["per_class"].values()),"each_class_recall_at_least_75_percent":all(report["per_class"][k]["recall"]>=.75 for k in LABELS),"test_selective_accuracy_at_least_95_percent":gated["accepted_accuracy"]>=.95,"test_coverage_at_least_60_percent":gated["coverage"]>=.60,"each_class_coverage_at_least_40_percent":all(v["accepted"]>=max(1,.4*v["count"]) for v in gated["per_class"].values()),"development_selective_gate":bool(eligible)}
    result={"scope":"Four-class mesh geometry recognition on independent IFC source groups, not 2D polygons or professional engineering approval. Ground truth is declared IFC type, not independently surveyed.","features":FEATURES,"sources":manifest_rows,"train_rows":len(train),"development_rows":len(dev),"test_rows":len(test),"selected":winner,"development_candidates":scores,"development_thresholds":choices,"selected_development_threshold":selected,"independent":report,"independent_selective":gated,"gates":gates,"passed":all(gates.values()),"production_approved":False}
    a.output_dir.mkdir(parents=True,exist_ok=True)
    (a.output_dir/"evaluation.json").write_text(json.dumps(result,indent=2))
    # Serialize tree models only (not executable pickle); hist is comparison only.
    if hasattr(final,"estimators_"):
        trees=[]
        for e in final.estimators_:
            t=e.tree_;trees.append({"left":t.children_left.tolist(),"right":t.children_right.tolist(),"feature":t.feature.tolist(),"threshold":t.threshold.tolist(),"values":t.value[:,0,:].tolist()})
        (a.output_dir/"geometry_model.json").write_text(json.dumps({"format":"ifc_mesh_ensemble_v3","features":FEATURES,"classes":final.classes_.tolist(),"trees":trees,"confidence_threshold":selected["threshold"]}))
    print("GEOMETRY V3",json.dumps({"selected":winner,"train":len(train),"dev":len(dev),"test":len(test),"accuracy":report["accuracy"],"macro_f1":report["macro_f1"],"selective":gated,"gates":gates,"passed":result["passed"]}),flush=True)
    if not result["passed"]:raise SystemExit(2)

if __name__=="__main__":main()
