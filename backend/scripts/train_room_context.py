"""Train room-type recognition from real Swiss Dwellings geometry and context.

Building groups are disjoint. No geolocation, room label of neighboring areas,
raw identifiers, raw polygons, addresses or location/simulation files enter
the artifact. Fixture subtype evidence must already be annotated in the input;
this is not a raw raster-image recognition system or independent IFC transfer.
"""
import argparse,csv,hashlib,io,json,math,statistics,zipfile
from collections import Counter,defaultdict
from pathlib import Path
from train_swiss_geometry import digest,shape_features,SOURCE,ATTRIBUTION

LABELS=("BATHROOM","BEDROOM","KITCHEN","LIVING_ROOM")
CAP=1800
MAX_ROWS=4_000_000
TARGET_SCAN=700_000

def row_keys(row):
    base=tuple(row.get(k,"").strip() for k in ("site_id","building_id","floor_id"))
    unit=row.get("unit_id","").strip();area=row.get("area_id","").strip()
    if not all(base) or not unit:return None,None,None
    group=hashlib.sha256(("swiss-context-building:"+base[0]+":"+base[1]).encode()).hexdigest()
    unit_key=(*base,unit)
    return group,unit_key,(*unit_key,area) if area else None

def split_for(group):
    return "test" if int(group[:8],16)%5==0 else "development" if int(group[8:16],16)%5==0 else "train"

def read_rows(archive,member):
    with archive.open(member) as raw:
        reader=csv.DictReader(io.TextIOWrapper(raw,encoding="utf-8-sig",newline=""))
        required={"site_id","building_id","floor_id","unit_id","area_id","entity_type","entity_subtype","geometry"}
        if not required<=set(reader.fieldnames or []):raise ValueError("Source geometry schema mismatch")
        for i,row in enumerate(reader):
            if i>=MAX_ROWS:raise ValueError("Source exceeded full context scan budget")
            yield row

def geometry(row):
    from shapely import wkt
    text=row.get("geometry","")
    if not text or len(text)>100000:return None
    try:
        geom=wkt.loads(text)
        if geom.geom_type not in ("Polygon","MultiPolygon") or geom.is_empty or not geom.is_valid:return None
        if not 0<geom.area<=100000 or not math.isfinite(geom.area):return None
        return geom
    except Exception:return None

def collect(path):
    source_sha=digest(path);targets={};cap=Counter();invalid=0
    with zipfile.ZipFile(path) as archive:
        members=[m for m in archive.infolist() if Path(m.filename).name=="geometries.csv" and not m.is_dir()]
        if len(members)!=1 or not 0<members[0].file_size<=3_000_000_000:raise ValueError("Unexpected geometry archive")
        member=members[0]
        # Select a bounded sample based only on labels and group assignment.
        for i,row in enumerate(read_rows(archive,member)):
            if i>=TARGET_SCAN:break
            if row["entity_type"].strip().casefold()!="area":continue
            label=row["entity_subtype"].strip().upper()
            if label not in LABELS:continue
            group,unit,area=row_keys(row)
            if not area or area in targets:continue
            split=split_for(group)
            if cap[(split,label)]>=CAP:continue
            geom=geometry(row)
            if geom is None:invalid+=1;continue
            try:features=shape_features(geom)
            except ValueError:invalid+=1;continue
            targets[area]={"group":group,"split":split,"label":label,"unit":unit,
                           "shape":features,"area":geom.area,"center":(geom.centroid.x,geom.centroid.y)}
            cap[(split,label)]+=1
        units={r["unit"] for r in targets.values()}
        unit_geometry=defaultdict(dict);unit_fixtures=defaultdict(Counter);area_fixtures=defaultdict(Counter)
        # Full second pass: no assumption that fixtures occur adjacent to room rows.
        for row in read_rows(archive,member):
            _,unit,area=row_keys(row)
            if unit not in units:continue
            typ=row["entity_type"].strip().casefold()
            if typ=="area" and area and area not in unit_geometry[unit]:
                geom=geometry(row)
                if geom is not None:unit_geometry[unit][area]=(float(geom.area),float(geom.centroid.x),float(geom.centroid.y))
            elif typ=="feature":
                subtype=row["entity_subtype"].strip().upper()
                if not subtype or len(subtype)>80:continue
                # Known feature annotations are input context, not target room labels.
                unit_fixtures[unit][subtype]+=1
                if area in targets:area_fixtures[area][subtype]+=1
    # Fixture vocabulary selected solely from training groups, no test label influence.
    vocab_count=Counter()
    for key,row in targets.items():
        if row["split"]=="train":vocab_count.update(area_fixtures[key])
    vocab=[k for k,_ in vocab_count.most_common(24)]
    if not vocab:raise ValueError("No actual training fixture context")
    rows=[];seen=set();with_context=Counter()
    for key,row in targets.items():
        unit=row["unit"];areas=list(unit_geometry[unit].values())
        if key not in unit_geometry[unit] or not areas:continue
        size=row["area"];total=sum(a for a,_,_ in areas)
        if total<=0:continue
        vals=[a for a,_,_ in areas];cx=sum(a*x for a,x,_ in areas)/total;cy=sum(a*y for a,_,y in areas)/total
        unit_count=sum(unit_fixtures[unit].values());area_count=sum(area_fixtures[key].values())
        # No coordinates persisted, only invariant relative distance, rank and area shares.
        ctx=[len(vals),total,size/total,sum(a<=size for a in vals)/len(vals),
             size/max(vals),size/statistics.median(vals),math.hypot(row["center"][0]-cx,row["center"][1]-cy)/math.sqrt(total),
             unit_count,area_count,float(unit_count>0)]
        ctx.extend(area_fixtures[key][v] for v in vocab)
        ctx.extend(unit_fixtures[unit][v] for v in vocab)
        x=[round(float(v),6) for v in row["shape"]+ctx]
        identity=hashlib.sha256(json.dumps(x).encode()).hexdigest()
        if identity in seen:continue
        seen.add(identity)
        rows.append({"split":row["split"],"group":row["group"],"label":row["label"],"features":x,"has_fixture_context":unit_count>0})
        if unit_count:with_context[row["split"]]+=1
    return rows,vocab,source_sha,invalid,dict(with_context)

def main():
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier,ExtraTreesClassifier
    from sklearn.metrics import classification_report,confusion_matrix,f1_score
    p=argparse.ArgumentParser();p.add_argument("--archive",required=True,type=Path);p.add_argument("--output-dir",required=True,type=Path);a=p.parse_args()
    rows,vocab,sha,invalid,with_context=collect(a.archive)
    splits={s:[r for r in rows if r["split"]==s] for s in ("train","development","test")}
    groups={s:{r["group"] for r in v} for s,v in splits.items()}
    if any(len(v)<200 for v in splits.values()) or any(groups[a]&groups[b] for a,b in (("train","development"),("train","test"),("development","test"))):
        raise ValueError("Insufficient or leaking room source splits")
    def xy(split,width=None):
        rs=splits[split];x=np.asarray([r["features"] for r in rs],dtype=float);y=np.asarray([r["label"] for r in rs])
        return (x[:,:width] if width else x),y
    candidates={
      "shape_only":(RandomForestClassifier(n_estimators=160,max_depth=18,min_samples_leaf=3,random_state=44,n_jobs=2,class_weight="balanced"),18),
      "context_rf":(RandomForestClassifier(n_estimators=240,max_depth=22,min_samples_leaf=2,random_state=44,n_jobs=2,class_weight="balanced"),None),
      "context_extra":(ExtraTreesClassifier(n_estimators=260,max_depth=24,min_samples_leaf=2,random_state=44,n_jobs=2,class_weight="balanced"),None),
    }
    scores={};history={}
    for name,(model,width) in candidates.items():
        model.fit(*xy("train",width));x,y=xy("development",width);pred=model.predict(x)
        scores[name]=float(f1_score(y,pred,average="macro",zero_division=0))
        history[name]={"accuracy":float((pred==y).mean()),"macro_f1":scores[name]}
        print("ROOM CONTEXT DEV "+name+" "+json.dumps(history[name]),flush=True)
    winner=max(scores,key=scores.get);model,width=candidates[winner]
    def evaluate(net,w,split,thresholds=None):
        x,y=xy(split,w);probs=net.predict_proba(x);pred=net.classes_[probs.argmax(1)];confidence=probs.max(1)
        if thresholds is None:accept=np.ones(len(y),dtype=bool)
        else:accept=np.asarray([p>=thresholds.get(str(c),1.1) for p,c in zip(confidence,pred)])
        accepted=int(accept.sum());correct=int((pred==y).sum())
        return {"count":len(y),"correct":correct,"accuracy":correct/len(y),"macro_f1":float(f1_score(y,pred,average="macro",zero_division=0)),
          "confusion":confusion_matrix(y,pred,labels=LABELS).tolist(),"per_class":classification_report(y,pred,labels=LABELS,output_dict=True,zero_division=0),
          "accepted":accepted,"accepted_correct":int(((pred==y)&accept).sum()),"accepted_precision":float((pred[accept]==y[accept]).mean()) if accepted else None,
          "coverage":accepted/len(y),"accepted_by_class":{str(k):{"accepted":int((accept&(pred==k)).sum()),"correct":int((accept&(pred==k)&(y==k)).sum())} for k in net.classes_}}
    # Class-specific calibrated abstention; no test scores select thresholds.
    x,y=xy("development",width);prob=model.predict_proba(x);pred=model.classes_[prob.argmax(1)];conf=prob.max(1)
    thresholds={}
    for label in model.classes_:
        threshold=1.1
        for t in np.arange(.50,.996,.005):
            mask=(pred==label)&(conf>=t);n=int(mask.sum())
            if n>=30 and float((pred[mask]==y[mask]).mean())>=.95:
                threshold=float(t);break
        thresholds[str(label)]=threshold
    holdout=evaluate(model,width,"test",thresholds);dev=evaluate(model,width,"development",thresholds)
    baseline,w=candidates["shape_only"];baseline_test=evaluate(baseline,w,"test")
    report={"source_url":SOURCE,"source_archive_sha256":sha,"license":"CC BY 4.0","attribution":ATTRIBUTION,
      "training_count":len(splits["train"]),"development_count":len(splits["development"]),"test_count":len(splits["test"]),
      "building_groups":{s:len(g) for s,g in groups.items()},"invalid_targets":invalid,"rows_with_fixture_context":with_context,
      "fixture_vocabulary":vocab,"development_candidates":history,"selected_candidate":winner,"thresholds":thresholds,
      "development":dev,"holdout":holdout,"shape_only_holdout":baseline_test,
      "scope":"Room type classification on real Swiss Dwellings polygons and declared fixture/area relationships. No neighboring room labels or location inputs. Building-disjoint within one public source, not independent real-world drawings, raw raster inference or building approval. Inference requires comparable annotated fixture context.",
      "production_approved":False}
    a.output_dir.mkdir(parents=True,exist_ok=True)
    trees=[]
    for estimator in model.estimators_:
        t=estimator.tree_;trees.append({"left":t.children_left.tolist(),"right":t.children_right.tolist(),"feature":t.feature.tolist(),"threshold":t.threshold.tolist(),"values":t.value[:,0,:].tolist()})
    (a.output_dir/"room_context_model.json").write_text(json.dumps({"format":"room_context_forest_v1","classes":model.classes_.tolist(),"trees":trees,"feature_count":int(model.n_features_in_),"fixture_vocabulary":vocab,"thresholds":thresholds,"production_approved":False}))
    (a.output_dir/"room_context_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("ROOM CONTEXT EVALUATION "+json.dumps({**{k:v for k,v in report.items() if k not in ("holdout","development","shape_only_holdout")},"holdout":{k:v for k,v in holdout.items() if k not in ("per_class","confusion")},"development":{k:v for k,v in dev.items() if k not in ("per_class","confusion")},"shape_only_holdout":{k:v for k,v in baseline_test.items() if k not in ("per_class","confusion")}}),flush=True)
if __name__=="__main__":main()
