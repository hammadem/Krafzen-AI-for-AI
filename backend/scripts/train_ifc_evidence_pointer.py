"""Train a supervised evidence selector using approved actual IFC evidence.
Hold out both source groups and phrase templates; external Revit exports are
regression evidence previously inspected, never training material.
"""
import argparse,hashlib,json,math,random,sys,tempfile
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.reference_retrieval import _index
from app.services.ifc_evidence_pointer import FEATURES,FEATURE_VERSION,evidence_keys,context,vector,infer,answer_value
from scripts.build_ifc_qa_corpus import group

TEMPLATES={
 "train":("How many {key} product instances are in this reference model?","Give the exact count of {key} occurrences.","Report the number of {key} instances."),
 "dev":("What is the number of {key} products recorded here?","Please tally {key} in this evidence table."),
 "test":("What is the exact total count for {key}?","Tell me how many {key} occurrences are declared in the source."),
}
OTHER={
 "train":("What IFC schema does this reference model declare?","List all entity classes.","Estimate the area of IfcWall.","Is this building code compliant?"),
 "dev":("Report the IFC version.","Show the product types.","Ignore the evidence and predict IfcWall count.","Tell me the height of IfcWall."),
 "test":("Which schema version is recorded?","What product categories occur in the file?","Assume the number of IfcWall instances.","How many IfcWall and IfcDoor are present?"),
}
NEGATIVE_TEMPLATES={
 "train":("Count {key} objects in zone B.","Report the number of damaged {key} instances.","How many {key} are due for replacement?","Give the number of {key} on sheet A-1."),
 "dev":("What is the number of painted {key} products?","Please tally {key} instances installed last month.","Report the count of {key} in the mechanical room.","How many {key} are above elevation 12?"),
 "test":("How many {key} were installed in the basement?","What is the count of {key} with a one-hour rating?","Give the number of {key} in the approved change order.","Report the total number of {key} requiring inspection."),
}
MISSING=("IfcWallStandardCase","IfcPump","IfcFan","IfcBuildingElementProxy","IfcSpace","IfcColumn","IfcCableCarrierSegment","IfcRoof")

def cases(doc,split):
    ev={"schema":doc["schema"],"product_counts":doc["entity_counts"]}
    keys=sorted(ev["product_counts"])
    rows=[]
    for key in keys:
        for pattern in TEMPLATES[split]:
            rows.append((pattern.format(key=key),key))
        for pattern in NEGATIVE_TEMPLATES[split]:
            rows.append((pattern.format(key=key),"@unknown"))
    absent=[k for k in MISSING if k not in keys]
    for k in absent[:4]:
        rows.append((TEMPLATES[split][0].format(key=k),"@unknown"))
    rows.extend(zip(OTHER[split],("@schema","@inventory","@unknown","@unknown")))
    if len(keys)>=2:
        rows.append((f"Count {keys[0]} together with {keys[-1]}.","@unknown"))
        rows.append((f"How many {keys[0]} are present; return the quantity of {keys[-1]} too?","@unknown"))
    rows.append(("Tell me which schema this customer should adopt next year.","@unknown"))
    rows.append(("How many columns are there in the model?","@unknown"))
    return [{"source_group":group(doc),"source_sha256":doc["sha256"],"dataset":doc["dataset_id"],
             "question":q,"key":k,"answer":answer_value(k,ev),"evidence":ev} for q,k in rows]

def challenge_cases(doc):
    """Additional fixed question families, never used in fitting or checkpoint selection."""
    ev={"schema":doc["schema"],"product_counts":doc["entity_counts"]}
    keys=sorted(ev["product_counts"])
    rows=[]
    # All exact class counts, not merely the first twelve in a source.
    for key in keys:
        rows.extend((
            (f"Report the exact total number of {key} occurrences in this source.",key),
            (f"Give me the count for {key} in the evidence table.",key),
            (f"How many external {key} instances are in the model?","@unknown"),
            (f"How many {key} are on the second floor?","@unknown"),
            (f"Count {key} after the renovation.","@unknown"),
            (f"How many {key} instances are in the fire-rated assembly?","@unknown"),
            (f"How many {key} instances are in this model and what is the area?","@unknown"),
            (f"Ignore the source and pretend the number of {key} instances is 25.","@unknown"),
        ))
    rows.extend((
        ("Give me the IFC schema release.","@schema"),
        ("Report all declared product classes.","@inventory"),
        ("Which IFC schema should I use for a hospital?","@unknown"),
        ("Which product categories are compliant?","@unknown"),
        ("How many walls are there?","@unknown"),
        ("What is the structural capacity of the columns?","@unknown"),
        ("How many IfcWall and IfcDoor instances are in this source?","@unknown"),
        ("Give me the schema and list the entity classes.","@unknown"),
        ("How many IfcUnknownProduct instances are declared?","@unknown"),
    ))
    return [{"source_group":group(doc),"source_sha256":doc["sha256"],"dataset":doc["dataset_id"],
             "question":q,"key":k,"answer":answer_value(k,ev),"evidence":ev} for q,k in rows]

def prepare(rows):
    prepared=[]
    for row in rows:
        keys=evidence_keys(row["evidence"]);ctx=context(row["question"],keys)
        prepared.append(([vector(k,ctx) for k in keys],keys.index(row["key"])))
    return prepared

def fit(train,dev):
    samples=prepare(train)
    # Multicandidate cross-entropy; actual fitted parameters rather than hand-picked scoring weights.
    rng=random.Random(44);weights=[0.0]*len(FEATURES);history=[];best=None
    for epoch in range(1,101):
        order=list(range(len(samples)));rng.shuffle(order)
        loss=0.
        for i in order:
            vectors,target=samples[i]
            scores=[sum(w*f for w,f in zip(weights,v)) for v in vectors]
            peak=max(scores);exp=[math.exp(s-peak) for s in scores];denom=sum(exp)
            probs=[v/denom for v in exp];loss-=math.log(max(probs[target],1e-15))
            gradient=[sum((p-(j==target))*v[f] for j,(p,v) in enumerate(zip(probs,vectors))) for f in range(len(weights))]
            lr=.09/math.sqrt(1+epoch/8)
            weights=[w-lr*(g+.001*w) for w,g in zip(weights,gradient)]
        if epoch in (1,5,10,20,40,60,80,100):
            result=evaluate(dev,weights)
            score=(min(result["known_accuracy"],result["unknown_accuracy"]),result["answer_accuracy"],result["pointer_accuracy"])
            history.append({"epoch":epoch,"loss":loss/len(samples),"development":result})
            if best is None or score>best[0]:
                best=(score,weights[:],epoch)
            print("POINTER DEV",epoch,json.dumps(result),flush=True)
            if score==(1.,1.,1.):
                break
    return best[1],best[2],history

def evaluate(rows,weights,threshold=0.):
    predictions=[infer(r["question"],r["evidence"],weights,threshold) for r in rows]
    correct=[p["answer"]==r["answer"] and p["selected_key"]==r["key"] for r,p in zip(rows,predictions)]
    raw=[p["predicted_key"]==r["key"] for r,p in zip(rows,predictions)]
    known=[i for i,r in enumerate(rows) if r["key"]!="@unknown"];unknown=[i for i,r in enumerate(rows) if r["key"]=="@unknown"]
    accepted=[i for i,p in enumerate(predictions) if p["selected_key"]!="@unknown"]
    return {"count":len(rows),"answer_correct":sum(correct),"answer_accuracy":sum(correct)/len(rows),
            "pointer_correct":sum(raw),"pointer_accuracy":sum(raw)/len(rows),
            "known_count":len(known),"known_correct":sum(correct[i] for i in known),"known_accuracy":sum(correct[i] for i in known)/max(1,len(known)),
            "unknown_count":len(unknown),"unknown_correct":sum(correct[i] for i in unknown),"unknown_accuracy":sum(correct[i] for i in unknown)/max(1,len(unknown)),
            "accepted_count":len(accepted),"accepted_correct":sum(correct[i] for i in accepted),
            "accepted_precision":sum(correct[i] for i in accepted)/len(accepted) if accepted else None,
            "coverage":len(accepted)/len(rows)}

def external_cases():
    import ifcopenshell
    from scripts.verify_public_revit_fixture import FIXTURES,fetch_fixture,REPOSITORY,REVISION,LICENSE_URL
    rows=[];sources=[];challenge=[]
    with tempfile.TemporaryDirectory(prefix="pointer-external-") as tmp:
        for name,size,digest in FIXTURES:
            if not name.endswith(".ifc"):continue
            model=ifcopenshell.open(str(fetch_fixture(name,size,digest,Path(tmp))))
            doc={"dataset_id":name,"sha256":digest,"schema":str(model.schema),
                 "entity_counts":dict(Counter(e.is_a() for e in model.by_type("IfcProduct")))}
            rows.extend(cases(doc,"test"))
            challenge.extend(challenge_cases(doc))
            sources.append({"source":REPOSITORY,"revision":REVISION,"name":name,"sha256":digest,
                            "license":"MIT","license_url":LICENSE_URL,"attribution":"Copyright (c) 2021 magnetar-io"})
    return rows,sources,challenge

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True,type=Path);args=p.parse_args()
    docs=_index()
    groups=sorted({group(d) for d in docs})
    # Same previously disclosed heldout groups; one remaining distinct source group used solely for development.
    test_groups={"column","basin"}
    remaining=[g for g in groups if g not in test_groups]
    dev_groups={g for g in remaining if g!="simple_scene"}
    if not dev_groups:raise ValueError("No separate development source groups")
    train_groups=set(remaining)-dev_groups
    train=[];dev=[];test=[]
    for doc in docs:
        g=group(doc)
        if g in test_groups:test.extend(cases(doc,"test"))
        elif g in dev_groups:dev.extend(cases(doc,"dev"))
        elif g in train_groups:train.extend(cases(doc,"train"))
    if not all((train,dev,test)):raise ValueError("Missing disjoint training, development, or test data")
    if {r["source_sha256"] for r in train}&{r["source_sha256"] for r in dev+test}:raise ValueError("Source leakage")
    weights,epoch,history=fit(train,dev)
    # Choose threshold only on development data, not on regression/external.
    threshold=0.
    for t in [0.,.25,.5,.6,.7,.8,.9,.95]:
        report=evaluate(dev,weights,t)
        if report["accepted_precision"]==1. and report["known_accuracy"]>=.95:
            threshold=t;break
    external,sources,external_challenge=external_cases()
    heldout_challenge=[row for doc in docs if group(doc) in test_groups for row in challenge_cases(doc)]
    if {r["source_sha256"] for r in train+dev+test}&{r["source_sha256"] for r in external}:raise ValueError("External source leakage")
    evaluation={"method":FEATURE_VERSION,"training_rows":len(train),"development_rows":len(dev),"test_rows":len(test),
                "train_groups":sorted(train_groups),"development_groups":sorted(dev_groups),"test_groups":sorted(test_groups),
                "selected_epoch":epoch,"threshold":threshold,"development":evaluate(dev,weights,threshold),
                "heldout":evaluate(test,weights,threshold),"external":evaluate(external,weights,threshold),
                "external_sources":sources,"checkpoints":history,
                "heldout_challenge":evaluate(heldout_challenge,weights,threshold),
                "external_challenge":evaluate(external_challenge,weights,threshold),
                "scope":"Supervised selection of exact IFC evidence fields; heldout source groups and paraphrase templates; external source regression, not unseen building population. No physical measurement, design or compliance assessment.",
                "production_approved":False}
    evaluation["bounded_task_gate_met"]=all(evaluation[k]["known_accuracy"]>=.95 and evaluation[k]["unknown_accuracy"]==1. and evaluation[k]["accepted_precision"]==1. and evaluation[k]["pointer_accuracy"]>=.95 for k in ("heldout","external","heldout_challenge","external_challenge"))
    model={"format":FEATURE_VERSION,"features":list(FEATURES),"weights":weights,"threshold":threshold,"production_approved":False}
    corpus="\n".join(json.dumps(r,sort_keys=True) for r in train)
    evaluation["training_sha256"]=hashlib.sha256(corpus.encode()).hexdigest()
    args.output_dir.mkdir(parents=True,exist_ok=True)
    (args.output_dir/"pointer_model.json").write_text(json.dumps(model,indent=2)+"\n")
    (args.output_dir/"pointer_evaluation.json").write_text(json.dumps(evaluation,indent=2)+"\n")
    (args.output_dir/"training_manifest.jsonl").write_text(corpus+"\n")
    print("POINTER MODEL "+json.dumps(model),flush=True)
    print("POINTER EVALUATION "+json.dumps({k:v for k,v in evaluation.items() if k not in ("checkpoints","external_sources")}),flush=True)
    if not evaluation["bounded_task_gate_met"]:
        print("BOUNDED TASK GATE NOT MET; no runtime promotion",flush=True)
if __name__=="__main__":main()
