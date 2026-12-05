"""Independent real-document AEC-Bench acquisition and source-page retrieval evaluation.
All benchmark questions and annotations are evaluation-only. External document
rights are separate from the Apache-licensed task scaffold; raw documents are
not redistributed, trained on, or placed into production. Never run upstream scripts.
"""
import argparse,collections,hashlib,json,math,re,tempfile
from pathlib import Path
from urllib.parse import urlparse
import requests
import fitz
from huggingface_hub import HfApi,hf_hub_download
REPO="nomic-ai/aec-bench"
REV="7c0943ea69356127bc37b4584289a96bf8b2a057"
SOURCE="https://huggingface.co/datasets/nomic-ai/aec-bench"
BUDGET=280*1024*1024
FILE_CAP=65*1024*1024
SHEET=re.compile(r"[A-Z]{1,3}[-.]?\d{1,4}(?:\.\d{1,3})?[A-Z]?",re.I)

def read(repo_path,cap):
    if not repo_path.startswith("tasks/") and repo_path not in {"README.md","LICENSE"}:raise ValueError("Unexpected dataset path")
    p=Path(hf_hub_download(REPO,repo_path,repo_type="dataset",revision=REV))
    if p.stat().st_size>cap:raise ValueError("Metadata byte cap")
    return p.read_bytes()

def fetch(url,dest,cap):
    u=urlparse(url)
    if u.scheme!="https" or u.hostname!="nomic-public-data.com" or not u.path.startswith("/data/aec-bench-v1/"):raise ValueError("Unapproved source URL")
    h=hashlib.sha256();n=0
    with requests.get(url,stream=True,timeout=(20,90)) as r:
        r.raise_for_status()
        if urlparse(r.url).scheme!="https":raise ValueError("Non HTTPS redirect")
        if int(r.headers.get("Content-Length","0") or "0")>cap:raise ValueError("Document exceeds budget")
        with dest.open("wb") as f:
            for b in r.iter_content(65536):
                n+=len(b)
                if n>cap:raise ValueError("Document exceeds budget")
                h.update(b);f.write(b)
    with dest.open("rb") as f:
        if not f.read(8).startswith(b"%PDF-"):raise ValueError("Not a PDF")
    return n,h.hexdigest()

def sheet_norm(s):
    return re.sub(r"\s+","",s.upper())

def target(prompt):
    # Prompt only. No GT field supplies a missing query input.
    patterns=[
        r"\bdetail\s+[\"']?([A-Z0-9]{1,5})[\"']?\s*(?:on\s+(?:the\s+)?sheet\s+|/)\s*[\"']?([A-Z]{1,3}[-.]?\d{1,4}(?:\.\d{1,3})?[A-Z]?)",
        r"\b([A-Z0-9]{1,5})\s*/\s*([A-Z]{1,3}[-.]?\d{1,4}(?:\.\d{1,3})?[A-Z]?)\b",
    ]
    for p in patterns:
        m=re.search(p,prompt,re.I)
        if m:return tuple(sheet_norm(x) for x in m.groups())
    return None

def analyze(path):
    pages=[]
    with fitz.open(path) as doc:
        if doc.is_encrypted or not 1<=len(doc)<=220:raise ValueError("Unsupported PDF page count")
        for i,page in enumerate(doc,1):
            if not (0<page.rect.width<20000 and 0<page.rect.height<20000):raise ValueError("Unsupported page bounds")
            words=page.get_text("words",sort=True)
            if len(words)>50000:raise ValueError("Page text budget")
            # Embedded PDF words only, no OCR guesses. Candidate title-block
            # sheet codes extracted from the bottom/right edge with size evidence.
            codes=[]
            for x0,y0,x1,y1,s,*_ in words:
                code=sheet_norm(s.strip("()[],:;"))
                if not SHEET.fullmatch(code):continue
                if x0>=.72*page.rect.width and y0>=.60*page.rect.height:
                    score=(x1-x0)+(y1-y0)*2
                    codes.append((score,code))
            codes.sort(reverse=True)
            title_codes=list(dict.fromkeys(v for _,v in codes))[:3]
            pages.append({"page":i,"words":words,"title_codes":title_codes,"has_text":bool(words)})
    return pages

def trace(pages,detail,sheet):
    candidates=[]
    pair=re.compile(r"(?<![A-Z0-9])"+re.escape(detail)+r"\s*[/\-]\s*"+re.escape(sheet)+r"(?![A-Z0-9.])",re.I)
    for p in pages:
        # Exclude only unambiguously identified own sheet. Any ambiguous result
        # remains an evidence candidate, not a verified construction callout.
        if p["title_codes"] and p["title_codes"][0]==sheet:continue
        w=p["words"];hits=[]
        for i,row in enumerate(w):
            x0,y0,x1,y1,text,*_=row
            norm=sheet_norm(text.strip("()[],:;"))
            if pair.search(text):
                hits.append({"method":"explicit_pair","bbox":[x0,y0,x1,y1]});continue
            if norm!=sheet:continue
            cx=(x0+x1)/2;cy=(y0+y1)/2;h=max(3,y1-y0)
            # Nearby distinct detail token, aligned above or directly left of sheet.
            for k in range(max(0,i-12),min(len(w),i+13)):
                if k==i:continue
                a,b,c,d,t,*_=w[k]
                if sheet_norm(t.strip("()[],:;/"))!=detail:continue
                xx=(a+c)/2;yy=(b+d)/2
                if (abs(xx-cx)<3*h and 0<cy-yy<5*h) or (0<cx-xx<7*h and abs(cy-yy)<1.6*h):
                    hits.append({"method":"nearby_detail_sheet_tokens","bbox":[min(a,x0),min(b,y0),max(c,x1),max(d,y1)]})
        if hits:
            candidates.append({"page":p["page"],"sheet_candidates":p["title_codes"],"evidence":hits[:30]})
    return candidates

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    card=read("README.md",100000)
    if b"apache-2.0" not in card.lower() or b"Apache License" not in card:raise ValueError("Benchmark license evidence not found")
    paths=HfApi().list_repo_files(REPO,repo_type="dataset",revision=REV)
    manifests=sorted(x for x in paths if re.fullmatch(r"tasks/[^/]+/[^/]+/[^/]+/environment/manifest.jsonl",x))
    inventory=[];errors={}
    for path in manifests:
        root=path.rsplit("/environment/",1)[0]
        try:
            raw=read(path,100000);entries=[json.loads(x) for x in raw.decode().splitlines() if x.strip()]
            if not entries or not all(isinstance(x,dict) and "key" in x and "dest" in x for x in entries):raise ValueError("Unexpected manifest")
            inventory.append({"task":root,"family":root.split("/")[2],"manifest_sha256":hashlib.sha256(raw).hexdigest(),
                              "files":[{"key":x["key"],"dest":x["dest"]} for x in entries],"gt_available":root+"/gt.json" in paths})
        except Exception as exc:errors[root]=type(exc).__name__
    if len(inventory)<100:raise ValueError("Insufficient benchmark task manifests")
    (a.output_dir/"task_inventory.json").write_text(json.dumps({"revision":REV,"source":SOURCE,"scaffold_license":"Apache-2.0","document_rights":"Separate; evaluation-only pending project rights review","tasks":inventory,"errors":errors},indent=2))
    # Prefer the externally annotated tracing task for page-level scoring.
    # Use one per source project first; no source answers inform selection.
    traces=[r for r in inventory if r["family"]=="cross-reference-tracing" and r["gt_available"]]
    rest=[r for r in inventory if r["family"]!="cross-reference-tracing"]
    selected=[];seen_family=set();seen_project=set()
    for r in traces:
        project=r["task"].split("/")[-1].split("-")[0]
        if project in seen_project:continue
        seen_project.add(project);selected.append(r)
    selected=selected[:7]
    for r in rest:
        if r["family"] in seen_family:continue
        seen_family.add(r["family"]);selected.append(r)
    used=0;docs=[];scores=[];excluded={};cache={}
    with tempfile.TemporaryDirectory(prefix="aec-bench-source-") as tmp:
        for r in selected:
            # Avoid accessing source URLs outside the explicit publisher host.
            pdfs=[x for x in r["files"] if str(x["dest"]).lower().endswith(".pdf")]
            if len(pdfs)!=1:
                excluded[r["task"]]="multi-file task deferred or no PDF"
                continue
            file=pdfs[0];url=file["key"]
            try:
                if url not in cache:
                    if used>=BUDGET:raise ValueError("Aggregate byte budget")
                    dest=Path(tmp)/(hashlib.sha256(url.encode()).hexdigest()+".pdf")
                    n,digest=fetch(url,dest,min(FILE_CAP,BUDGET-used));used+=n
                    pages=analyze(dest)
                    cache[url]=(n,digest,pages)
                    docs.append({"url":url,"sha256":digest,"bytes":n,"pages":len(pages),"embedded_text_pages":sum(x["has_text"] for x in pages),
                                 "rights":"benchmark input only, not redistributed or trained on"})
                n,digest,pages=cache[url]
                if r["family"]!="cross-reference-tracing":continue
                prompt=read(r["task"]+"/instruction.md",100000).decode()
                q=target(prompt)
                # Inference finishes before opening the publisher ground truth.
                prediction=trace(pages,*q) if q else []
                gt=json.loads(read(r["task"]+"/gt.json",500000))
                if not q or q!=(sheet_norm(str(gt.get("target_detail",""))),sheet_norm(str(gt.get("target_sheet","")))):
                    scores.append({"task":r["task"],"status":"unsupported_prompt","source_sha256":digest})
                    continue
                expected={x["source_page"] for x in gt.get("references",[]) if type(x.get("source_page")) is int and 1<=x["source_page"]<=len(pages)}
                predicted={x["page"] for x in prediction}
                scores.append({"task":r["task"],"status":"scored_page_retrieval","source_sha256":digest,
                               "expected_pages":sorted(expected),"predicted_pages":sorted(predicted),"tp":len(expected&predicted),
                               "fp":len(predicted-expected),"fn":len(expected-predicted),
                               "exact_page_set":expected==predicted,
                               "scope":"Page-level evidence retrieval, NOT reference localization, semantic review, or official full-task score."})
            except Exception as exc:
                excluded[r["task"]]=type(exc).__name__+": "+str(exc)[:200]
    scored=[r for r in scores if r["status"]=="scored_page_retrieval"]
    tp=sum(r["tp"] for r in scored);fp=sum(r["fp"] for r in scored);fn=sum(r["fn"] for r in scored)
    report={"source":SOURCE,"revision":REV,"task_manifests":len(inventory),"task_families":dict(collections.Counter(r["family"] for r in inventory)),
            "downloaded_documents":len(docs),"bytes":used,"pages":sum(r["pages"] for r in docs),"embedded_text_pages":sum(r["embedded_text_pages"] for r in docs),
            "documents":docs,"selected_tasks":len(selected),"excluded":excluded,
            "tracing_tasks_scored":len(scored),"exact_page_sets":sum(r["exact_page_set"] for r in scored),
            "micro_page_precision":tp/(tp+fp) if tp+fp else None,"micro_page_recall":tp/(tp+fn) if tp+fn else None,
            "tracing_results":scores,"scope":"Independent real-document benchmark intake and bounded text-layer candidate page retrieval. No raw document redistributions, benchmark training or claims of overall AEC-Bench accuracy.","production_approved":False}
    (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("AECBENCH INDEPENDENT "+json.dumps({k:v for k,v in report.items() if k not in ("documents","tracing_results")}),flush=True)
    if len(docs)<2:raise ValueError("Insufficient actual external documents")
if __name__=="__main__":main()
