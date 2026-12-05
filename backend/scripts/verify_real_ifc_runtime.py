"""Evaluate the real IFC query engine using license-gated IFC-Bench source models.

Generated oracle questions are not independently annotated professional labels.
Never fit or tune a model using this report. Keep original benchmark QA separate.
"""
from pathlib import Path
import argparse, collections, hashlib, json, math, random, sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from train_ifc_bench import acquire, source_evaluation
from app.services.ifc_source_query import query_file, query_model, CLASSES

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--output-dir",type=Path,required=True)
    out=ap.parse_args().output_dir;rows,manifest=acquire(out)
    import ifcopenshell
    import ifcopenshell.util.element as util
    cases=[];rng=random.Random(17391)
    def record(rec,task,request,actual,expected):
        cases.append({"project":rec["project"],"model":rec["model"],"split":rec["split"],"source_sha256":rec["sha256"],"task":task,"request":request,"actual":actual,"expected":expected,"correct":actual==expected})
    for rec in manifest["models"]:
        path=out/"models"/rec["filename"]
        assert hashlib.sha256(path.read_bytes()).hexdigest()==rec["sha256"]
        model=ifcopenshell.open(str(path))
        products=model.by_type("IfcProduct")
        if len(products)>100000:continue
        # Forward relationship traversal, not the runtime's inverse traversal.
        # Count via explicit is_a predicate rather than runtime by_type lookup.
        for cls in sorted(CLASSES):
            req={"mode":"count","entity_class":cls}
            # Schema availability is independently checked from the IFC schema
            # declaration. An absent class must abstain, not be scored as zero.
            schema=ifcopenshell.ifcopenshell_wrapper.schema_by_name(model.schema)
            try:schema.declaration_by_name(cls)
            except RuntimeError:
                res=query_model(model,req)
                record(rec,"unsupported_schema_abstention",req,[res.get("status"),res.get("match_count")],["unsupported_schema_class",None])
                continue
            expected=sum(bool(e.is_a(cls)) for e in products)
            try:actual=query_model(model,req)["match_count"]
            except (ValueError,RuntimeError):actual=None
            record(rec,"class_count",req,actual,expected)
        # Cross-check the public file entry point against parsed-memory path.
        req={"mode":"storeys"}
        record(rec,"storey_file_entry",req,query_file(str(path),req)["match_count"],sum(e.is_a("IfcBuildingStorey") for e in products))
        # Forward relation records provide independent declared-property oracle.
        # Keep all sets and values, including null, duplicate labels and missing properties.
        props=collections.defaultdict(list)
        for rel in model.by_type("IfcRelDefinesByProperties"):
            d=rel.RelatingPropertyDefinition
            if not hasattr(d,"is_a") or not d.is_a("IfcPropertySet"):continue
            for obj in rel.RelatedObjects:
                for p in d.HasProperties:
                    if p.is_a("IfcPropertySingleValue"):props[obj.id()].append((d.id(),p.id(),str(d.Name or "")[:120],str(p.Name or "")[:120],getattr(p.NominalValue,"wrappedValue",p.NominalValue)))
        candidates=[e for e in products if getattr(e,"GlobalId",None) and props[e.id()]]
        gids=collections.Counter(str(e.GlobalId) for e in products if getattr(e,"GlobalId",None))
        rng.shuffle(candidates)
        for e in candidates[:100]:
            if gids[str(e.GlobalId)]!=1:continue
            # Runtime deduplicates property set IDs and truncates at 100.
            unique={(d,p):(s,n,v) for d,p,s,n,v in props[e.id()]}
            if len(unique)>100:continue
            def value(v):
                if isinstance(v,float):return v if math.isfinite(v) else None
                if isinstance(v,(bool,int)) or v is None:return v
                return str(v)[:250]
            expected=sorted([json.dumps([p,s,n,value(v)],sort_keys=True) for (d,p),(s,n,v) in unique.items()])
            req={"mode":"properties","element_guid":str(e.GlobalId)}
            try:
                res=query_model(model,req)
                actual=sorted(json.dumps([p["step_id"],p["set"],p["name"],p["value"]],sort_keys=True) for p in res["properties"]) if res["status"]=="answered" else None
            except (ValueError,RuntimeError,KeyError):actual=None
            record(rec,"declared_properties",req,actual,expected)
        # Independent library helper on directly contained elements only.
        # Exclude ambiguity and indirect aggregation from this narrow oracle.
        contained=collections.defaultdict(set);floor_by_id={}
        for rel in model.by_type("IfcRelContainedInSpatialStructure"):
            floor=rel.RelatingStructure
            if not floor.is_a("IfcBuildingStorey"):continue
            floor_by_id[floor.id()]=floor
            for e in rel.RelatedElements:contained[e.id()].add(floor.id())
        for floor in list(floor_by_id.values())[:10]:
            for cls in ("IfcWall","IfcDoor","IfcWindow","IfcColumn","IfcBeam","IfcSlab"):
                els=[e for e in products if e.is_a(cls)]
                # Only compare where every potentially relevant element is directly assigned and unambiguous.
                if not els or any(len(contained[e.id()])!=1 or getattr(e,"Decomposes",()) for e in els):continue
                req={"mode":"count","entity_class":cls,"storey_guid":str(floor.GlobalId)}
                expected=sum(floor.id() in contained[e.id()] for e in els)
                try:actual=query_model(model,req)["match_count"]
                except (ValueError,RuntimeError):actual=None
                record(rec,"direct_storey_count",req,actual,expected)
    if not cases:raise RuntimeError("No real model evaluation cases")
    summaries={}
    for task in sorted({c["task"] for c in cases}):
        subset=[c for c in cases if c["task"]==task]
        held=[c for c in subset if c["split"]=="test"]
        summaries[task]={"cases":len(subset),"correct":sum(c["correct"] for c in subset),"heldout_cases":len(held),"heldout_correct":sum(c["correct"] for c in held)}
    report={"scope":"Actual source IFC files with generated deterministic oracle questions; not human-labeled visual or professional evaluation","models":len(manifest["models"]),"projects":len({r["project"] for r in manifest["models"]}),"cases":len(cases),"correct":sum(c["correct"] for c in cases),"by_task":summaries,"production_approved":False}
    (out/"runtime_cases.json").write_text(json.dumps(cases,indent=2,allow_nan=False))
    (out/"runtime_evaluation.json").write_text(json.dumps(report,indent=2))
    print("REAL IFC RUNTIME "+json.dumps(report),flush=True)
    for case in cases:
        if not case["correct"]:print("RUNTIME MISMATCH "+json.dumps({k:case[k] for k in ("project","model","task","request","actual","expected")})[:1500],flush=True)
    source_evaluation(rows,manifest,out)
    # The report records failures without suppressing them. A nonzero exit
    # prevents an inaccurate implementation from receiving a green gate.
    if not all(c["correct"] for c in cases):raise SystemExit(1)
if __name__=="__main__":main()
