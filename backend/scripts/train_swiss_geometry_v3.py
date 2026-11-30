"""Extend 2D Swiss Dwellings training with richer rotation-invariant descriptors.
No building IDs or raw geometries are emitted. Old test partition is retained
as a regression diagnostic; a new public clinic model is a transfer check.
"""
import argparse,csv,hashlib,io,json,math,tempfile,zipfile
from collections import Counter
from pathlib import Path
import numpy as np
from shapely import wkt
from shapely.geometry import MultiPoint
from sklearn.ensemble import RandomForestClassifier,ExtraTreesClassifier,HistGradientBoostingClassifier
from sklearn.metrics import classification_report,accuracy_score,f1_score,confusion_matrix
from train_swiss_geometry import digest,SOURCE,ATTRIBUTION,CLASSES
from model_quality_sources import SOURCES,fetch,manifest

FEATURES=["area","perimeter","min_extent","max_extent","aspect","rectangularity","compactness","hull_fill","hull_perimeter_ratio","boundary_vertex_log","hole_count","polygon_count","short_edge_ratio","edge_cv","turn_angle_mean","turn_angle_std","hull_compactness"]
def features(g):
    if g.geom_type not in ("Polygon","MultiPolygon") or g.is_empty or not g.is_valid:raise ValueError("Invalid polygon")
    area=g.area;perim=g.length;hull=g.convex_hull;rect=g.minimum_rotated_rectangle
    if rect.geom_type!="Polygon":raise ValueError("Invalid rectangle")
    c=list(rect.exterior.coords);s=sorted(math.dist(c[i][:2],c[i+1][:2]) for i in range(4));a,b=s[0],s[-1]
    if min(a,b,area,perim,hull.area,hull.length)<=1e-8 or max(a,b)>1000:raise ValueError("Invalid extents")
    polys=list(g.geoms) if g.geom_type=="MultiPolygon" else [g]
    edges=[];angles=[];holes=0
    # Simplify tiny vertices for a consistent descriptor at 1 mm resolution.
    for p in polys:
        p=p.simplify(.001,preserve_topology=True)
        if p.geom_type!="Polygon":continue
        holes+=len(p.interiors)
        for ring in [p.exterior,*p.interiors]:
            v=np.asarray(ring.coords,dtype=float)[:,:2]
            e=np.diff(v,axis=0);n=np.linalg.norm(e,axis=1);e=e[n>1e-8];n=n[n>1e-8]
            if not len(n):continue
            edges.extend(n.tolist())
            u=e/n[:,None];angles.extend(np.arccos(np.clip(np.sum(u*np.roll(u,1,axis=0),axis=1),-1,1)).tolist())
    if not edges:raise ValueError("No boundary edges")
    f=[area,perim,a,b,a/b,area/(a*b),4*math.pi*area/perim**2,area/hull.area,hull.length/perim,math.log1p(len(edges)),holes,len(polys),float(np.mean(np.asarray(edges)<.1*b)),float(np.std(edges)/np.mean(edges)),float(np.mean(angles)),float(np.std(angles)),4*math.pi*hull.area/hull.length**2]
    if not np.isfinite(f).all():raise ValueError("Nonfinite")
    return [round(float(x),5) for x in f]
def collect(path):
    sha=digest(path);rows=[];seen=set();counts=Counter();invalid=0
    with zipfile.ZipFile(path) as z:
        members=[m for m in z.infolist() if Path(m.filename).name=="geometries.csv" and not m.is_dir()]
        assert len(members)==1 and members[0].file_size<=3_000_000_000
        with z.open(members[0]) as raw:
            for i,r in enumerate(csv.DictReader(io.TextIOWrapper(raw,encoding="utf-8-sig",newline=""))):
                if i>=600000:break
                label=r["entity_subtype"].strip().upper();building=r["building_id"].strip()
                if label not in CLASSES or not building or len(r["geometry"])>100000:continue
                group=hashlib.sha256(("swiss-v3-building:"+building).encode()).hexdigest()
                split="test" if int(group[:8],16)%5==0 else "dev" if int(hashlib.sha256(("v3-dev:"+group).encode()).hexdigest()[:8],16)%5==0 else "train"
                if counts[(split,label)]>=(3000 if split=="train" else 1500):continue
                try:f=features(wkt.loads(r["geometry"]))
                except Exception:invalid+=1;continue
                # Deduplicate old descriptor and new descriptor, across splits.
                key=tuple(round(v,3) for v in f[:7])
                if key in seen:continue
                seen.add(key);counts[(split,label)]+=1;rows.append({"x":f,"y":label,"group":group,"split":split})
    return rows,sha,invalid
def evaluate(model,rows):
    x=np.array([r["x"] for r in rows]);y=np.array([r["y"] for r in rows]);pred=model.predict(x);p=model.predict_proba(x).max(axis=1)
    labels=sorted(set(y)|set(pred))
    return {"count":len(y),"correct":int((y==pred).sum()),"accuracy":float(accuracy_score(y,pred)),"macro_f1":float(f1_score(y,pred,labels=labels,average="macro",zero_division=0)),"per_class":classification_report(y,pred,labels=labels,output_dict=True,zero_division=0),"confusion":confusion_matrix(y,pred,labels=labels).tolist(),"labels":labels},p,pred,y
def selective(p,pred,y,t):
    accept=p>=t;correct=accept&(pred==y);n=int(accept.sum())
    return {"threshold":t,"accepted":n,"correct":int(correct.sum()),"count":len(y),"precision":float(correct.sum()/n) if n else 0,"coverage":float(n/len(y)),"class_coverage":{k:float(accept[y==k].mean()) for k in sorted(set(y))}}
def clinic():
    import ifcopenshell,ifcopenshell.geom
    source=next(s for s in SOURCES if s["group"]=="clinic");rows=[];seen=set();invalid=Counter();counts=Counter()
    with tempfile.TemporaryDirectory() as tmp:
        m=ifcopenshell.open(str(fetch(source,tmp)));settings=ifcopenshell.geom.settings();settings.set("use-world-coords",False)
        for label,typ in [("WALL","IfcWall"),("COLUMN","IfcColumn"),("DOOR","IfcDoor"),("WINDOW","IfcWindow")]:
            es=sorted(m.by_type(typ),key=lambda e:e.id());counts[label]=len(es)
            if len(es)>500:es=[es[round(i*(len(es)-1)/499)] for i in range(500)]
            for e in es:
                try:
                    shape=ifcopenshell.geom.create_shape(settings,e);v=np.asarray(shape.geometry.verts).reshape(-1,3);f=features(MultiPoint(v[:,:2]).convex_hull)
                except Exception:invalid[label]+=1;continue
                key=tuple(f)
                if key in seen:continue
                seen.add(key);rows.append({"x":f,"y":label})
    return rows,{**manifest(source),"source_counts":dict(counts),"invalid":dict(invalid),"unique":dict(Counter(r["y"] for r in rows))}
def main():
    p=argparse.ArgumentParser();p.add_argument("--archive",type=Path,required=True);p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args()
    rows,sha,invalid=collect(a.archive);splits={k:[r for r in rows if r["split"]==k] for k in ("train","dev","test")}
    for key,rs in splits.items():assert len(rs)>100 and set(r["y"] for r in rs)==CLASSES,(key,len(rs))
    groups={k:{r["group"] for r in rs} for k,rs in splits.items()}
    assert not(groups["train"]&groups["dev"] or groups["train"]&groups["test"] or groups["dev"]&groups["test"])
    models={"rf":RandomForestClassifier(n_estimators=240,max_depth=18,min_samples_leaf=2,class_weight="balanced",random_state=731,n_jobs=2),"extra":ExtraTreesClassifier(n_estimators=240,max_depth=22,min_samples_leaf=2,class_weight="balanced",random_state=731,n_jobs=2),"hist":HistGradientBoostingClassifier(max_iter=200,max_leaf_nodes=31,min_samples_leaf=12,l2_regularization=1,learning_rate=.07,class_weight="balanced",random_state=731)}
    reports={}
    for name,m in models.items():
        m.fit([r["x"] for r in splits["train"]],[r["y"] for r in splits["train"]]);r,*_=evaluate(m,splits["dev"]);reports[name]=r;print("DEV",name,r["macro_f1"],flush=True)
    winner=max(reports,key=lambda k:reports[k]["macro_f1"]);m=models[winner];_,p0,pred,y=evaluate(m,splits["dev"])
    options=[selective(p0,pred,y,t) for t in (.5,.6,.7,.8,.85,.9,.95)]
    eligible=[q for q in options if q["precision"]>=.95 and q["coverage"]>=.50 and min(q["class_coverage"].values())>=.25]
    threshold=(max(eligible,key=lambda q:q["coverage"]) if eligible else max(options,key=lambda q:(q["precision"],q["coverage"])))["threshold"]
    holdout,p1,pred1,y1=evaluate(m,splits["test"]);holdsel=selective(p1,pred1,y1,threshold)
    external,source=clinic()
    if not external:raise ValueError("Empty independent test")
    ext,p2,pred2,y2=evaluate(m,external);extsel=selective(p2,pred2,y2,threshold)
    gates={"development_selective":bool(eligible),"old_source_holdout_macro_f1_at_least_80_percent":holdout["macro_f1"]>=.8,"holdout_accuracy_at_least_80_percent":holdout["accuracy"]>=.8,"holdout_selective_precision_at_least_95_percent":holdsel["precision"]>=.95,"holdout_coverage_at_least_50_percent":holdsel["coverage"]>=.5,"holdout_per_class_coverage_at_least_25_percent":min(holdsel["class_coverage"].values())>=.25,"independent_macro_f1_at_least_80_percent":ext["macro_f1"]>=.8,"independent_minimum_10_unique_each_class":all(source["unique"].get(k,0)>=10 for k in ("WALL","COLUMN","DOOR","WINDOW")),"independent_selective_precision_at_least_95_percent":extsel["precision"]>=.95,"independent_coverage_at_least_50_percent":extsel["coverage"]>=.5,"independent_per_class_coverage_at_least_25_percent":min(extsel["class_coverage"].values())>=.25}
    report={"scope":"2D polygon feature model; old Swiss holdout is a regression diagnostic, new clinic hulls test transfer for four classes only. No independent room-type claim.","source":SOURCE,"source_sha256":sha,"attribution":ATTRIBUTION,"features":FEATURES,"counts":{k:len(v) for k,v in splits.items()},"building_counts":{k:len(v) for k,v in groups.items()},"invalid":invalid,"selected":winner,"development":reports,"development_thresholds":options,"old_holdout":holdout,"holdout_selective":holdsel,"independent_source":source,"independent":ext,"independent_selective":extsel,"gates":gates,"passed":all(gates.values()),"production_approved":False}
    a.output_dir.mkdir(parents=True,exist_ok=True);(a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2))
    print("SWISS V3",json.dumps({"selected":winner,"counts":report["counts"],"holdout_accuracy":holdout["accuracy"],"holdout_macro_f1":holdout["macro_f1"],"holdout_selective":holdsel,"independent_accuracy":ext["accuracy"],"independent_macro_f1":ext["macro_f1"],"independent_count":ext["count"],"independent_selective":extsel,"gates":gates,"passed":report["passed"]}),flush=True)
    if not report["passed"]:raise SystemExit(2)
if __name__=="__main__":main()
