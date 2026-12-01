"""Acquire expert-curated EngiWorld benchmark inputs and independently verify
publisher mechanical reference solids. No upstream evaluator execution.
Reference STEP files are NOT predictions; checking source gold quality is
separate from testing Krafzen reconstruction accuracy.
"""
import argparse,collections,csv,hashlib,io,json,math,re
from pathlib import Path
import requests
from huggingface_hub import HfApi,hf_hub_download
from PIL import Image
REPO="HongchengGao/EngiWorld-Tasks"
GIT="Hongcheng-Gao/EngiWorld"
GREV="e10788b0d6e90adb3e4aa9d26cca1989df77b4a6"
RAW=f"https://raw.githubusercontent.com/{GIT}/{GREV}/"
CAP=120*1024*1024
STEP_BLOBS=["a076b2f0fb7a009a93749455123b75f6725a5b8d","5b7e6c5b3083bd79344b2e1cd01e467d50194693","e56489df9ef5171baa71a95e962997a899cd8e8e","354a46c6e98f1d0405919733c32179e11c7954de","d7a4757b0121f2f373844defc4d735ea6dee7d5b","6fef435e0e0ee93a44a4f083e159f830c60c76dc","230d679d1ccb5eb797e65edb03c41d0150e9b630","daa8db10bae9753a8c727db3fd745641d73da9ce","f435c7663c741eddb64d4b1d686b47ddf2110355","67c7cdbee022cfb46ddf472349fe71ea4da7f7a9"]
METRIC_BLOBS=["d52215d46b55c8100f85f4d648d0c2df37fc1535","91eec6f74aa66d1ab82cc424fc9954eea942b97a","07002568b40a52df7dd882170af87313f9d163b4","e504287e9e3b3f4ce724d783741a8012b09aeace","39c0a59536b3b31ef707e5fcfd4d8a92e224d8cc","75bb98e9c192f23d0dfefd563212db3561faa922","c94d16d432214d87fdbccc86dccaff1d4f12bfdf","51d5dbc2a41b734d3b9c5df3b3de91eaa8002f9e","a80401f8fcd3e72fa1b5c458376d202d03f28e7e","045d48406ceafac43ea211e269d5f87a146a426a"]
def git_verified(path,cap,digest):
    data=raw(path,cap)
    # Git object identity from the pinned source tree, including small files
    # not present in the large-asset manifest.
    if hashlib.sha1(("blob "+str(len(data))+"\0").encode()+data).hexdigest()!=digest:raise ValueError("Pinned Git blob mismatch")
    return data

def raw(path,cap):
    r=requests.get(RAW+path,timeout=(20,60));r.raise_for_status()
    if len(r.content)>cap:raise ValueError("Source byte cap")
    return r.content
def read_asset(asset,rev):
    path="task/"+asset["path"]
    f=Path(hf_hub_download(REPO,path,repo_type="dataset",revision=rev))
    b=f.read_bytes()
    if len(b)!=asset["size"] or hashlib.sha256(b).hexdigest()!=asset["sha256"]:raise ValueError("Publisher asset hash mismatch "+path)
    return b

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();out=a.output_dir;out.mkdir(parents=True,exist_ok=True)
    lic=raw("LICENSE",4096)
    if b"MIT License" not in lic or b"Permission is hereby granted" not in lic:raise ValueError("Upstream license not verified")
    (out/"UPSTREAM_LICENSE.txt").write_bytes(lic)
    api=HfApi();info=api.dataset_info(REPO);rev=info.sha
    if not rev or "license:mit" not in info.tags:raise ValueError("Dataset license not verified")
    manifest_raw=raw("task/assets-manifest.json",2*1024*1024)
    assets=json.loads(manifest_raw)["assets"]
    by={x["path"]:x for x in assets}
    candidates=[x for x in assets if re.fullmatch(r"vision-guided-modeling/(?:cli|gui)/[^/]+/task-\d+/init_file/[^/]+\.(?:png|jpg|jpeg)",x["path"],re.I)]
    acquired=[];errors={};seen=set();used=0
    for x in sorted(candidates,key=lambda x:x["path"]):
        if x["size"]>8*1024*1024 or used+x["size"]>CAP:continue
        try:
            b=read_asset(x,rev);im=Image.open(io.BytesIO(b));im.verify()
            with Image.open(io.BytesIO(b)) as im:w,h=im.size
            if min(w,h)<256 or x["sha256"] in seen:continue
            seen.add(x["sha256"]);used+=len(b)
            path=x["path"];root=path.split("/init_file/")[0]
            task=root.rsplit("/",1)[-1];instruction=raw("task/"+root+"/"+task+".json",128*1024)
            spec=json.loads(instruction)
            dest=out/"drawing_intake"/root;dest.mkdir(parents=True,exist_ok=True)
            (dest/Path(path).name).write_bytes(b)
            (dest/"task_spec.json").write_bytes(instruction)
            acquired.append({"path":path,"sha256":x["sha256"],"bytes":len(b),"width":w,"height":h,
                             "task_id":spec.get("id"),"source":spec.get("source"),"instruction_sha256":hashlib.sha256(instruction).hexdigest(),
                             "license":"MIT release, retain individual notices; source image rights separately reviewed before commercial training",
                             "annotation":"publisher task instruction and native reference assets, not independently labeled room/door masks"})
        except Exception as exc:errors[x["path"]]=str(exc)[:200]
    print("ENGIWORLD DRAWINGS "+json.dumps({"downloaded":len(acquired),"bytes":used,"excluded":errors}),flush=True)
    (out/"drawing_manifest.json").write_text(json.dumps({"dataset_revision":rev,"source_revision":GREV,"manifest_sha256":hashlib.sha256(manifest_raw).hexdigest(),"drawings":acquired,"excluded":errors},indent=2))
    # Dataset-level MIT is not sufficient evidence for third-party source drawings.
    # The intake artifact is deliberately NOT a training corpus. A qualified
    # rights reviewer must verify the original source/license per exact image hash.
    rights=[{"asset_path":x["path"],"sha256":x["sha256"],"publisher_task_id":x["task_id"],
             "reported_source":x["source"],"publisher_dataset_revision":rev,
             "publisher_release_license":"MIT","original_source_url":None,
             "original_asset_license":None,"permission_evidence_url":None,
             "commercial_training_approved":False,"training_eligible":False,
             "review_status":"pending_independent_rights_review"} for x in acquired]
    (out/"asset_rights_register.json").write_text(json.dumps({"training_eligible_count":0,
        "policy":"No source drawing is eligible until original asset rights are independently verified; preserve existing notices and benchmark isolation.",
        "publisher_dataset":"https://huggingface.co/datasets/HongchengGao/EngiWorld-Tasks",
        "assets":rights},indent=2))
    # Independent STEP inspection using OpenCASCADE, not FreeCAD benchmark evaluator.
    import cadquery as cq
    results=[]
    for n in range(1,11):
        root=f"vision-guided-modeling/cli/freecad/task-{n:02d}"
        paths=[root+"/ground_truth/result.step",root+"/ground_truth/metrics.json"]
        try:
            step=git_verified("task/"+paths[0],512*1024,STEP_BLOBS[n-1])
            meta=git_verified("task/"+paths[1],512*1024,METRIC_BLOBS[n-1])
            gold=json.loads(meta)
            if gold["units"]!="mm" or len(gold["bbox_span"])!=3:raise ValueError("Unexpected gold units")
            tmp=out/"reference"/f"task-{n:02d}";tmp.mkdir(parents=True,exist_ok=True)
            (tmp/"reference.step").write_bytes(step);(tmp/"reference_metrics.json").write_bytes(meta)
            shape=cq.importers.importStep(str(tmp/"reference.step")).val()
            solids=shape.Solids()
            if len(solids)!=1 or not shape.isValid():raise ValueError("Invalid reference solid")
            bb=shape.BoundingBox()
            actual=[bb.xlen,bb.ylen,bb.zlen,shape.Volume(),shape.Area()]
            expected=list(gold["bbox_span"])+[gold["volume"],gold["surface_area"]]
            checks=[{"name":k,"actual":v,"expected":e,"passed":math.isclose(v,e,rel_tol=2e-5,abs_tol=1e-3)}
                    for k,v,e in zip(["bbox_x","bbox_y","bbox_z","volume","surface_area"],actual,expected)]
            # Independent point classification from native B-rep, bounded original gold probes.
            for name,want in [("solid_probes",True),("empty_probes",False)]:
                for i,p in enumerate(gold[name][:100]):
                    got=bool(solids[0].isInside(cq.Vector(*p),1e-6))
                    checks.append({"name":name+"_"+str(i),"actual":got,"expected":want,"passed":got==want})
            results.append({"task":n,"step_sha256":hashlib.sha256(step).hexdigest(),"metrics_sha256":hashlib.sha256(meta).hexdigest(),"checks":checks,
                            "all_passed":all(c["passed"] for c in checks)})
        except Exception as exc:results.append({"task":n,"error":str(exc)[:300],"all_passed":False,"checks":[]})
    checks=[c for r in results for c in r["checks"]]
    report={"source":REPO,"revision":rev,"source_license":"MIT","acquired_drawings":len(acquired),"drawing_bytes":used,
            "reference_solids_checked":sum(bool(r["checks"]) for r in results),"reference_solids_all_passed":sum(r["all_passed"] for r in results),
            "numeric_and_occupancy_checks":len(checks),"checks_passed":sum(c["passed"] for c in checks),"reference_results":results,
            "scope":"Independent OpenCASCADE check of published native reference gold assets. Does not test Krafzen generated reconstruction or certify engineering design. Human review not performed.",
            "training_eligible_drawings":0,"asset_rights_review_complete":False,"production_approved":False}
    (out/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("ENGIWORLD VALIDATION "+json.dumps({k:v for k,v in report.items() if k!="reference_results"}),flush=True)
    print("ENGIWORLD ERRORS "+json.dumps([r for r in results if not r["all_passed"]]),flush=True)
    if len(acquired)<30 or report["reference_solids_checked"]!=10:raise ValueError("Insufficient acquired reference evidence")
    if report["reference_solids_all_passed"]!=10 or not checks or report["checks_passed"]!=len(checks):
        raise ValueError("Reference geometry validation failed")
if __name__=="__main__":main()
