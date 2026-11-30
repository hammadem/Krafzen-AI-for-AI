"""Context-aware eight-class polygon experiment on Swiss Dwellings.
Prior experiments inspected the first 400,000 CSV rows. Reserve later sites
not present in that prefix, and keep development sites disjoint from fit sites.
Same dataset, fresh sites, NOT an independent publisher evaluation.
No location, raw IDs, polygons, source labels of neighbors, or customer data
in the released artifact.
"""
import argparse,csv,hashlib,io,json,math,zipfile
from pathlib import Path
from collections import Counter,defaultdict
import numpy as np
from shapely import wkt,STRtree
from sklearn.ensemble import ExtraTreesClassifier,RandomForestClassifier,HistGradientBoostingClassifier
from sklearn.metrics import classification_report,f1_score
from model_quality_metrics import selective_class_metrics,selective_class_gate
from train_swiss_geometry import digest,SOURCE,ATTRIBUTION,CLASSES
PREFIX=400000

def key(*parts):return hashlib.sha256(":".join(parts).encode()).hexdigest()
def open_rows(z):
    members=[m for m in z.infolist() if Path(m.filename).name=="geometries.csv" and not m.is_dir()]
    if len(members)!=1 or not 0<members[0].file_size<=3_000_000_000:raise ValueError("Invalid archive")
    raw=io.TextIOWrapper(z.open(members[0]),encoding="utf-8-sig",newline="")
    return raw,csv.DictReader(raw)
def own_features(g):
    area,perim=g.area,g.length
    rect=g.minimum_rotated_rectangle
    c=list(rect.exterior.coords);a,b=sorted(math.dist(c[i][:2],c[i+1][:2]) for i in range(4))[::3]
    if min(area,perim,a,b)<=1e-8 or max(a,b)>1000:raise ValueError("Degenerate")
    parts=list(g.geoms) if g.geom_type=="MultiPolygon" else [g]
    lengths=[];turns=[];holes=0
    for p in parts:
        holes+=len(p.interiors)
        v=np.array(p.exterior.coords)[:,:2];delta=np.diff(v,axis=0);l=np.linalg.norm(delta,axis=1)
        delta=delta[l>1e-7];l=l[l>1e-7]
        if len(l):
            lengths.extend(l.tolist())
            angles=np.arctan2(delta[:,1],delta[:,0]);change=np.abs((np.roll(angles,-1)-angles+np.pi)%(2*np.pi)-np.pi)
            turns.extend(change.tolist())
    if not lengths:raise ValueError("No edges")
    return [area,perim,a,b,a/b,area/(a*b),4*math.pi*area/(perim*perim),area/g.convex_hull.area,
      len(parts),holes,len(lengths),float(np.min(lengths)),float(np.median(lengths)),float(np.max(lengths)),
      float(np.std(lengths)),float(np.mean(np.abs(np.array(turns)-np.pi/2)<.12)),
      float(np.mean(np.array(lengths)<.15))]
def context_features(g,idx,geoms,tree,areas):
    # No neighboring type or class is read, even though labels are available
    # separately for targets. Counts and shapes are inferred only from geometry.
    indices=tree.query(g.buffer(1.0))
    ds=[];sizes=[]
    for j in indices:
        if j==idx:continue
        other=geoms[j];distance=g.distance(other)
        if distance<=1.0:
            ds.append(distance);sizes.append(areas[j])
    d=np.array(ds);s=np.array(sizes)
    out=[]
    for radius in (.05,.25,1.0):
        mask=d<=radius
        for lo,hi in ((0,.5),(.5,3),(3,12),(12,1e6)):
            subset=mask&(s>=lo)&(s<hi);out.append(float(subset.sum()))
    for lo,hi in ((0,.5),(.5,3),(3,12),(12,1e6)):
        subset=(s>=lo)&(s<hi)
        out.append(float(d[subset].min()) if subset.any() else 1.1)
    return out
def collect(archive):
    # Choose plans by deterministic hashes before labels or scores are read.
    known_sites=set();prefix_plans={};fresh_plans={}
    with zipfile.ZipFile(archive) as z:
        raw,reader=open_rows(z)
        with raw:
            if not {"site_id","building_id","plan_id","geometry","entity_subtype"}<=set(reader.fieldnames or []):raise ValueError("Unexpected fields")
            for i,row in enumerate(reader):
                site=row["site_id"].strip();building=row["building_id"].strip();plan=row["plan_id"].strip()
                if not site or not building or not plan:continue
                g=key("site",site);p=key("plan",site,building,plan)
                if i<PREFIX:known_sites.add(g);prefix_plans[p]=g
                elif g not in known_sites:fresh_plans[p]=g
        # Fixed selection from hash-ordered plans, never select using label outcomes.
        train_plans=dict(sorted(prefix_plans.items())[:600]);test_plans=dict(sorted(fresh_plans.items())[:300])
        chosen={**train_plans,**test_plans}
        assert not set(train_plans.values())&set(test_plans.values())
        groups=defaultdict(list);bad=0
        raw,reader=open_rows(z)
        with raw:
            for row in reader:
                site=row["site_id"].strip();building=row["building_id"].strip();plan=row["plan_id"].strip()
                p=key("plan",site,building,plan)
                if p not in chosen or len(groups[p])>=1600 or len(row["geometry"])>100000:continue
                try:
                    g=wkt.loads(row["geometry"])
                    if g.geom_type not in ("Polygon","MultiPolygon") or not g.is_valid or g.is_empty:continue
                    features=own_features(g)
                    groups[p].append((g,row["entity_subtype"].strip().upper(),features))
                except Exception:bad+=1
    result=[];seen={"fit":set(),"dev":set(),"test":set()};counts=Counter()
    for p,items in sorted(groups.items()):
        site=chosen[p];split="test" if p in test_plans else ("dev" if int(site[:8],16)%5==0 else "fit")
        geoms=[r[0] for r in items];areas=[g.area for g in geoms];tree=STRtree(geoms)
        for i,(g,label,own) in enumerate(items):
            if label not in CLASSES or counts[split,label]>=3000:continue
            # Context includes all selected geometry, without any ground-truth
            # class as an input. Source geometry hashes prevent exact duplicates.
            features=own+context_features(g,i,geoms,tree,areas)
            if not np.isfinite(features).all():continue
            k=key("shape-context",json.dumps([round(float(v),5) for v in features]))
            if k in seen[split]:continue
            seen[split].add(k);counts[split,label]+=1
            result.append({"split":split,"site":site,"identity":k,"label":label,"features":features})
    # Drop cross-split exact feature signatures from evaluation, not from training.
    fit_keys=seen["fit"];dev_keys=seen["dev"]
    dropped=sum(r["split"]=="dev" and r["identity"] in fit_keys or r["split"]=="test" and r["identity"] in fit_keys|dev_keys for r in result)
    result=[r for r in result if not (r["split"]=="dev" and r["identity"] in fit_keys or r["split"]=="test" and r["identity"] in fit_keys|dev_keys)]
    return result,{"invalid_shapes":bad,"excluded_cross_split_duplicates":dropped,"prefix_sites":len(known_sites),
        "fresh_candidate_sites":len(set(fresh_plans.values())),"selected_plans":len(chosen)}
def xy(rows,n):return np.asarray([r["features"][:n] for r in rows]),np.asarray([r["label"] for r in rows])
def evaluate(model,rows,n,t):
    x,y=xy(rows,n);probs=model.predict_proba(x);pred=model.classes_[probs.argmax(1)];a=probs.max(1)>=t
    return {"total":len(y),"correct":int((pred==y).sum()),"accuracy":float((pred==y).mean()),
      "macro_f1":float(f1_score(y,pred,labels=sorted(CLASSES),average="macro",zero_division=0)),
      "classes":classification_report(y,pred,labels=sorted(CLASSES),output_dict=True,zero_division=0),
      "accepted":int(a.sum()),"accepted_accuracy":float((pred[a]==y[a]).mean()) if a.any() else 0.,"coverage":float(a.mean()),"threshold":t,
      "selective_classes":selective_class_metrics(y,pred,a,sorted(CLASSES))}
def main():
    p=argparse.ArgumentParser();p.add_argument("--archive",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    archive_hash=digest(a.archive);rows,meta=collect(a.archive)
    fit=[r for r in rows if r["split"]=="fit"];dev=[r for r in rows if r["split"]=="dev"];test=[r for r in rows if r["split"]=="test"]
    print("SPLITS",json.dumps({k:dict(Counter(r["label"] for r in group)) for k,group in (("fit",fit),("dev",dev),("test",test))}),flush=True)
    assert not {r["site"] for r in fit}&{r["site"] for r in dev}
    assert not {r["site"] for r in fit+dev}&{r["site"] for r in test}
    assert min(len(fit),len(dev),len(test))>100
    assert all(set(r["label"] for r in group)==CLASSES for group in (fit,dev,test))
    models={
      "coarse_baseline":(RandomForestClassifier(n_estimators=64,max_depth=12,min_samples_leaf=4,random_state=44,class_weight="balanced",n_jobs=2),7),
      "context_rf":(RandomForestClassifier(n_estimators=200,max_depth=24,min_samples_leaf=2,random_state=44,class_weight="balanced",n_jobs=2),33),
      "context_extra":(ExtraTreesClassifier(n_estimators=240,max_depth=26,min_samples_leaf=2,random_state=44,class_weight="balanced",n_jobs=2),33),
      "context_hist":(HistGradientBoostingClassifier(max_iter=220,max_leaf_nodes=63,learning_rate=.08,l2_regularization=1,class_weight="balanced",random_state=44),33)}
    scores={}
    for name,(m,n) in models.items():
        m.fit(*xy(fit,n));scores[name]=evaluate(m,dev,n,.9);print("DEV",name,scores[name]["macro_f1"],flush=True)
    winner=max(scores,key=lambda k:scores[k]["macro_f1"]);model,n=models[winner]
    choices=[evaluate(model,dev,n,t) for t in (.7,.8,.9,.95,.98,.99)]
    eligible=[x for x in choices if x["accepted_accuracy"]>=.98 and x["coverage"]>=.5 and selective_class_gate(x["selective_classes"])]
    threshold=min(x["threshold"] for x in eligible) if eligible else .99
    # Keep the exact fitted model whose confidence threshold was calibrated.
    # Do not refit either model using development observations.
    base,bn=models["coarse_baseline"]
    result=evaluate(model,test,n,threshold);baseline=evaluate(base,test,bn,.9)
    gates={"macro_f1":result["macro_f1"]>=.9,"class_recall":all(result["classes"][k]["recall"]>=.85 for k in CLASSES),
       "accepted_accuracy":result["accepted_accuracy"]>=.98,"coverage":result["coverage"]>=.5,
       "class_support":all(result["classes"][k]["support"]>=50 for k in CLASSES),
       "fresh_site_support":len({r["site"] for r in test})>=20,"independent_publisher":False,
       "development_threshold":bool(eligible),
       "selective_per_class":selective_class_gate(result["selective_classes"]),
       "serializable_model":hasattr(model,"estimators_") and all(hasattr(t,"tree_") for t in model.estimators_)}
    report={"scope":"Eight-class polygon context; previously unexamined Swiss Dwellings sites from beyond original CSV prefix. Same publisher; independent-source validation still required.",
      "source":SOURCE,"attribution":ATTRIBUTION,"archive_sha256":archive_hash,"fit_rows":len(fit),"dev_rows":len(dev),"test_rows":len(test),
      "test_sites":len({r["site"] for r in test}),"development_threshold_candidates":choices,"collection":meta,"winner":winner,"development":scores,"baseline_test":baseline,
      "fresh_site_test":result,"gates":gates,"eligible_for_review":all(gates.values()),"production_approved":False}
    a.out.mkdir(parents=True,exist_ok=True);(a.out/"evaluation.json").write_text(json.dumps(report,indent=2))
    if hasattr(model,"estimators_"):
        trees=[]
        for est in model.estimators_:
            t=est.tree_;trees.append({"left":t.children_left.tolist(),"right":t.children_right.tolist(),"feature":t.feature.tolist(),"threshold":t.threshold.tolist(),"values":t.value[:,0,:].tolist()})
        (a.out/"model.json").write_text(json.dumps({"format":"swiss_context_v3","classes":model.classes_.tolist(),"features_count":n,"threshold":threshold,"trees":trees}))
    print("SWISS CONTEXT",json.dumps({"winner":winner,"test_sites":report["test_sites"],"baseline":baseline,"fresh_site_test":result,"gates":gates}),flush=True)
if __name__=="__main__":main()
