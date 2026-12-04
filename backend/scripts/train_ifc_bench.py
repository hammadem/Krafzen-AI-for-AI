"""Acquire license-gated IFC-Bench v2 and train a project-disjoint question router.

The published ground truth is retained for evaluation, not used as input at
inference. The router predicts retrieval complexity, not the answer. IFC
reasoning is evaluated separately against actual source bytes. No customer
data, arbitrary URLs or unlicensed models.
"""
from pathlib import Path
import argparse,collections,csv,hashlib,io,json,math,random,re,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.ifc_source_query import declared_storeys,definitions,QUANTITY_VALUES
REPO="sylvainHellin/ifc-bench"
REV="372af21b536a2e1e6557431a7aca1e203a17337c"
BASE=f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/"
CSV_SHA="8f08f5d04834a79310eb7de81f2d6812e74d53a01363affdb815bf86dfc4dbf4"
ATTRIBUTION="Sylvain Hellin, Technical University of Munich, IFC-Bench v2. CC BY 4.0. https://huggingface.co/datasets/sylvainHellin/ifc-bench"
ALLOWED={"ac20","city_house_munich","dental_clinic","digital_hub","duplex","fantasy_hotel_1","fantasy_hotel_2","fantasy_office_building_1","fantasy_office_building_2","fantasy_office_building_3","fantasy_residential_building_1","fzk_house","molio","schependomlaan","sixty5","smiley_west"}
MODEL_BUDGET=180*1024*1024
FILE_BUDGET=36*1024*1024

def fetch(path,cap):
    import requests
    if not re.fullmatch(r"[A-Za-z0-9_./-]+",path) or ".." in path.split("/"):
        raise ValueError("Unsafe pinned source path")
    with requests.get(BASE+path,stream=True,timeout=(20,90)) as response:
        response.raise_for_status()
        result=bytearray()
        for chunk in response.iter_content(65536):
            result.extend(chunk)
            if len(result)>cap:raise ValueError("Public dataset byte budget exceeded")
    return bytes(result)

def license_kind(raw):
    s=raw.decode("utf-8-sig").lower()
    if any(t in s for t in ("noncommercial","non-commercial","all rights reserved","general public license","cc by-nc","cc-by-nc","no derivatives","no-derivatives")):
        return None
    if ("creative commons attribution 4.0 international" in s or "creativecommons.org/licenses/by/4.0" in s or "cc by 4.0" in s or "cc-by-4.0" in s):
        return "CC BY 4.0"
    if "mit license" in s or ("permission is hereby granted" in s and "without restriction" in s):
        return "MIT"
    return None

def group(project):
    # Keep all student-project archetypes in one split, preventing shared family leakage.
    if project.startswith("fantasy_"):return "tum_student_family"
    return project

def split_for(project):
    g=group(project)
    # Fixed project split selected before model fitting.
    if g in {"duplex","dental_clinic","sixty5","smiley_west"}:return "test"
    if g in {"digital_hub","fzk_house","molio"}:return "development"
    return "train"

def acquire(out):
    import requests
    raw=fetch("questions/ifc-bench-v2.csv",4*1024*1024)
    if hashlib.sha256(raw).hexdigest()!=CSV_SHA:raise ValueError("Published IFC-Bench checksum mismatch")
    dataset_license=fetch("LICENSE",64*1024)
    # Dataset-level rights cover QA text only, not each underlying IFC.
    if "creative commons attribution 4.0 international" not in dataset_license.decode("utf-8-sig").lower():raise ValueError("QA license not approved")
    rows=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    if len(rows)!=1027 or not {"question","ground_truth","ifc_model","project","category"}<=set(rows[0]):
        raise ValueError("Unexpected benchmark schema/row count")
    licenses={}
    excluded={}
    for project in sorted({r["project"] for r in rows}):
        if project not in ALLOWED:
            excluded[project]="not on permissive project allowlist"
            continue
        try:
            lic=fetch(f"projects/{project}/license.txt",64*1024)
            kind=license_kind(lic)
            if not kind:
                excluded[project]="individual license not approved"
                continue
            licenses[project]={"license":kind,"text":lic.decode("utf-8-sig"),"sha256":hashlib.sha256(lic).hexdigest(),
                               "url":BASE+f"projects/{project}/license.txt"}
        except (requests.RequestException,ValueError,UnicodeError):
            excluded[project]="individual license unavailable or invalid"
    approved=[]
    for i,r in enumerate(rows):
        if r["project"] not in licenses:continue
        if int(r["category"]) not in (1,2,3,4) or not r["question"].strip() or not r["ground_truth"].strip():raise ValueError("Invalid QA record")
        approved.append({"id":str(r.get("id") or i+1),"question":r["question"],"ground_truth":r["ground_truth"],
                         "project":r["project"],"group":group(r["project"]),"model":r["ifc_model"],"category":int(r["category"]),
                         "split":split_for(r["project"]),"question_license":"CC BY 4.0","source_model_license":licenses[r["project"]]["license"]})
    if len(approved)<200:raise ValueError("Insufficient license-approved questions")
    out.mkdir(parents=True,exist_ok=True)
    (out/"upstream_qa_license.txt").write_bytes(dataset_license)
    (out/"approved_qa.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in approved),encoding="utf-8")
    # Model paths and sizes originate in the pinned repository tree, not user strings.
    from huggingface_hub import HfApi
    api=HfApi()
    candidates=[]
    for project in sorted(licenses):
        wanted={r["model"]+".ifc" for r in approved if r["project"]==project}
        for item in api.list_repo_tree(REPO,path_in_repo=f"projects/{project}",repo_type="dataset",revision=REV,recursive=False):
            path=getattr(item,"path","");size=getattr(item,"size",None)
            if path.rsplit("/",1)[-1] not in wanted or not path.endswith(".ifc") or not isinstance(size,int) or not 0<size<=FILE_BUDGET:continue
            candidates.append((project,path,size))
    # First acquire one architecture model per project, then discipline models.
    candidates.sort(key=lambda t:(t[1].rsplit("/",1)[-1]!="arc.ifc",t[2],t[0],t[1]))
    models=[];used=0
    root=out/"models";root.mkdir(exist_ok=True)
    for project,path,size in candidates:
        if len(models)>=14 or used+size>MODEL_BUDGET:continue
        try:
            data=fetch(path,size)
            if len(data)!=size or not data.lstrip().startswith(b"ISO-10303-21;"):raise ValueError("Invalid IFC bytes")
            name=project+"--"+path.rsplit("/",1)[-1];dest=root/name;dest.write_bytes(data)
            digest=hashlib.sha256(data).hexdigest()
            models.append({"project":project,"model":Path(path).stem,"group":group(project),"split":split_for(project),
                           "source_url":BASE+path,"bytes":size,"sha256":digest,"filename":name,"license":licenses[project]["license"]})
            used+=size
        except (requests.RequestException,ValueError) as exc:
            print("MODEL ACQUISITION SKIP",path,type(exc).__name__,flush=True)
    if len(models)<4 or len({m["project"] for m in models})<3:raise ValueError("Insufficient actual IFC model acquisitions")
    manifest={"repo":REPO,"revision":REV,"qa_sha256":CSV_SHA,"qa_count":len(rows),"approved_qa_count":len(approved),
              "attribution":ATTRIBUTION,"project_licenses":licenses,"excluded_projects":excluded,"models":models,"model_bytes":used,
              "scope":"QA text is licensed separately. All model bytes fetched at pinned revision, size and SHA recorded. Published QA reference answers may contain errors. No commercial approval for other project files."}
    (out/"source_manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print("IFCBENCH ACQUIRED "+json.dumps({"qa_count":len(rows),"approved_qa_count":len(approved),"projects":len(licenses),"models":len(models),"model_bytes":used,"excluded":excluded}),flush=True)
    return approved,manifest

def train_router(rows,out):
    import numpy as np
    from sklearn.pipeline import FeatureUnion
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.svm import LinearSVC
    from sklearn.metrics import classification_report,confusion_matrix,f1_score
    splits={s:[r for r in rows if r["split"]==s] for s in ("train","development","test")}
    groups={s:{r["group"] for r in v} for s,v in splits.items()}
    if any(not r for r in splits.values()) or any(groups[a]&groups[b] for a,b in (("train","development"),("train","test"),("development","test"))):raise ValueError("Source leakage or missing split")
    def xy(s):
        return [r["question"] for r in splits[s]],[r["category"] for r in splits[s]]
    x,y=xy("train")
    vec=FeatureUnion([("word",TfidfVectorizer(ngram_range=(1,2),min_df=1,sublinear_tf=True)),
                      ("char",TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,sublinear_tf=True))])
    tx=vec.fit_transform(x);dx,dy=xy("development");dv=vec.transform(dx)
    candidates={"logistic_balanced":LogisticRegression(C=3,max_iter=1000,class_weight="balanced",random_state=44),
                "linear_svc":LinearSVC(C=.8,class_weight="balanced",random_state=44)}
    scores={}
    for name,model in candidates.items():
        model.fit(tx,y);p=model.predict(dv);scores[name]=float(f1_score(dy,p,average="macro",zero_division=0))
    winner=max(scores,key=scores.get);model=candidates[winner]
    q,truth=xy("test");pred=model.predict(vec.transform(q))
    report={"training_rows":len(x),"development_rows":len(dx),"test_rows":len(q),"groups":{k:sorted(v) for k,v in groups.items()},
             "development_macro_f1":scores,"selected":winner,"test_correct":int((pred==truth).sum()),"test_accuracy":float((pred==truth).mean()),
             "test_macro_f1":float(f1_score(truth,pred,average="macro",zero_division=0)),
             "confusion":confusion_matrix(truth,pred,labels=[1,2,3,4]).tolist(),
             "per_class":classification_report(truth,pred,labels=[1,2,3,4],output_dict=True,zero_division=0),
             "scope":"Supervised classification of question complexity from published question text, NOT answer correctness or proof of missing source evidence.",
             "production_approved":False}
    # Save executable-free fitted linear model and vocabulary/IDF arrays.
    vectorizers=[]
    for name,v in vec.transformer_list:
        vectorizers.append({"name":name,"analyzer":v.analyzer,"ngram_range":list(v.ngram_range),
                            "vocabulary":v.vocabulary_,"idf":v.idf_.tolist(),"sublinear_tf":True})
    (out/"router_model.json").write_text(json.dumps({"model":winner,"classes":model.classes_.tolist(),"coef":model.coef_.tolist(),
                                                    "intercept":model.intercept_.tolist(),"vectorizers":vectorizers,"production_approved":False}))
    (out/"router_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("IFCBENCH ROUTER "+json.dumps({k:v for k,v in report.items() if k!="per_class"}),flush=True)

CLASS_NAMES={"walls":"IfcWall","doors":"IfcDoor","windows":"IfcWindow","slabs":"IfcSlab","columns":"IfcColumn","beams":"IfcBeam",
             "spaces":"IfcSpace","rooms":"IfcSpace","stairs":"IfcStair","building storeys":"IfcBuildingStorey","storeys":"IfcBuildingStorey",
             "pipes":"IfcPipeSegment","ducts":"IfcDuctSegment","pumps":"IfcPump","fans":"IfcFan"}
def answer_simple(question,model):
    # Restrict to unqualified questions; never treat whole-model count as filtered.
    q=question.strip().casefold().rstrip("?.")
    m=re.fullmatch(r"how many ("+"|".join(sorted(CLASS_NAMES,key=len,reverse=True))+r")(?: are there| are present| are)?(?: in (?:this|the) (?:building|model|ifc model))?",q)
    if m:
        try:return {"kind":"count","value":len(model.by_type(CLASS_NAMES[m[1]]))}
        except RuntimeError:return None
    return None

def source_evaluation(rows,manifest,out):
    import ifcopenshell
    all_results=[];inventories=[]
    for rec in manifest["models"]:
        file=out/"models"/rec["filename"]
        if hashlib.sha256(file.read_bytes()).hexdigest()!=rec["sha256"]:raise ValueError("Model hash mismatch")
        model=ifcopenshell.open(str(file));products=model.by_type("IfcProduct")
        if len(products)>200000:continue
        counts=collections.Counter(x.is_a() for x in products)
        floors=model.by_type("IfcBuildingStorey")
        # Real source relationships, not guesses from question or answer text.
        relations=collections.Counter(x.is_a() for x in model.by_type("IfcRelationship"))
        inventories.append({"project":rec["project"],"model":rec["model"],"sha256":rec["sha256"],"schema":model.schema,
                            "products":len(products),"exact_classes":dict(counts),"relationship_counts":dict(relations),"storeys":len(floors)})
        for row in rows:
            if (row["project"],row["model"])!=(rec["project"],rec["model"]):continue
            ans=answer_simple(row["question"],model)
            result={"id":row["id"],"project":row["project"],"model":row["model"],"split":row["split"],"category":row["category"],
                    "question":row["question"],"prediction":ans,"source_sha256":rec["sha256"],"status":"unsupported"}
            if ans is not None:
                # Strict score only if benchmark answer contains exactly one integer.
                # Avoid giving credit when it merely mentions the same number.
                ref=row["ground_truth"]
                nums=re.findall(r"(?<![\w.,-])\d+(?![\w.,])",ref)
                if len(nums)==1 and not re.search(r"\b(not available|cannot|uncertain|estimate|approximately|could not|not possible)\b",ref,re.I):
                    result.update(status="scored",correct=int(nums[0])==ans["value"],expected_integer=int(nums[0]))
                else:result["status"]="requires_manual_adjudication"
            all_results.append(result)
    if not inventories:raise ValueError("No parsed actual IFC models")
    scored=[r for r in all_results if r["status"]=="scored"]
    report={"acquired_models":len(inventories),"questions_with_acquired_source":len(all_results),
             "supported_predictions":sum(r["prediction"] is not None for r in all_results),"automatically_scored":len(scored),
             "correct":sum(r["correct"] for r in scored),"requires_manual_adjudication":sum(r["status"]=="requires_manual_adjudication" for r in all_results),
             "unsupported":sum(r["status"]=="unsupported" for r in all_results),
             "scope":"Strict whole-model count subset only. Unanswered questions remain in denominator; no full benchmark accuracy claimed. Question-router scores are distinct."}
    (out/"source_inventory.json").write_text(json.dumps(inventories,indent=2)+"\n")
    (out/"source_question_results.json").write_text(json.dumps(all_results,indent=2)+"\n")
    print("IFCBENCH SOURCE "+json.dumps(report),flush=True)
    (out/"source_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args()
    rows,manifest=acquire(a.output_dir)
    train_router(rows,a.output_dir)
    source_evaluation(rows,manifest,a.output_dir)
if __name__=="__main__":main()
