"""Train 500M vision-language model on independently published CC BY 4.0
synthetic floor drawings and exact graph-derived labels. No benchmark leakage.
Image-ablation evaluation distinguishes visual improvement from option priors.
"""
import argparse,collections,hashlib,io,json,random,re
from pathlib import Path
from PIL import Image
import torch
from huggingface_hub import HfApi,hf_hub_download
from datasets import load_dataset
from transformers import AutoProcessor,AutoModelForImageTextToText
from peft import LoraConfig,get_peft_model

DATA="jotamunz/synthetic-floorplans-captioning"
MODEL="HuggingFaceTB/SmolVLM-500M-Instruct"
CLASSES=("window","door","outside door")
LETTERS="ABCD"
CAPS={"train":96,"validation":24,"test":48}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(2);torch.manual_seed(2026);random.seed(2026)
    api=HfApi();di=api.dataset_info(DATA);mi=api.model_info(MODEL)
    d_rev=di.sha;m_rev=mi.sha
    if not (d_rev and m_rev and "license:cc-by-4.0" in di.tags and "license:apache-2.0" in mi.tags):raise ValueError("Source or model license mismatch")
    card=Path(hf_hub_download(DATA,"README.md",repo_type="dataset",revision=d_rev)).read_text()
    if "record" not in card or "synthetic" not in card.lower():raise ValueError("Dataset provenance missing")
    ds=load_dataset(DATA,revision=d_rev,streaming=True)
    print("VLM SOURCE "+json.dumps({"dataset":DATA,"revision":d_rev,"model":MODEL,"model_revision":m_rev,"splits":list(ds.keys())}),flush=True)
    rows={};seen=set();manifest=[]
    for split,cap in CAPS.items():
        if split not in ds:raise ValueError("Missing publisher split "+split)
        out=[]
        for item in ds[split]:
            if len(out)>=cap:break
            rec=item["record"]
            nodes=rec["nodes"];links=rec["relationships"]
            if not nodes or any(n["class"] not in ("outside wall","inside wall",*CLASSES) for n in nodes):continue
            for n in nodes:
                if len(n["points"])!=2 or not all(len(p)==2 and all(0<=float(v)<=512 for v in p) for p in n["points"]):raise ValueError("Bad source annotation")
            for l in links:
                if len(l["nodes"])!=2 or not all(0<=j<len(nodes) for j in l["nodes"]):raise ValueError("Bad graph link")
            im=item["image"].convert("RGB")
            if im.size!=(512,512):raise ValueError("Unexpected image geometry")
            sha=hashlib.sha256(im.tobytes()).hexdigest();graph=hashlib.sha256(json.dumps(rec,sort_keys=True).encode()).hexdigest()
            if sha in seen or graph in seen:continue
            seen.update((sha,graph));rng=random.Random(sha)
            counts=collections.Counter(n["class"] for n in nodes)
            cls=CLASSES[len(out)%len(CLASSES)]
            correct=counts[cls]
            vals={correct}
            for delta in rng.sample([-3,-2,-1,1,2,3,4,5],8):
                if correct+delta>=0:vals.add(correct+delta)
                if len(vals)==4:break
            options=sorted(vals);rng.shuffle(options)
            question={"window":"How many window openings are drawn?","door":"How many interior door openings are drawn? Do not count the exterior entrance.","outside door":"How many exterior entrance doors are drawn?"}[cls]
            # Exterior doors are usually one; replace this constant class with
            # binary spatial relations whose labels are derived from the record.
            if cls=="outside door":
                ends=[n for n in nodes if n["class"]=="outside door"]
                if len(ends)!=1:continue
                x,y=[sum(float(p[i]) for p in ends[0]["points"])/2 for i in (0,1)]
                wallpts=[p for n in nodes if n["class"]=="outside wall" for p in n["points"]]
                lo=[min(float(p[i]) for p in wallpts) for i in (0,1)];hi=[max(float(p[i]) for p in wallpts) for i in (0,1)]
                dsides=[abs(x-lo[0]),abs(x-hi[0]),abs(y-lo[1]),abs(y-hi[1])]
                if sorted(dsides)[1]-min(dsides)<2:continue
                correct=["left","right","top","bottom"][dsides.index(min(dsides))]
                options=["left","right","top","bottom"];rng.shuffle(options)
                question="Which extreme side of the outside wall bounds contains the exterior entrance door?"
            text=question+"\n"+"\n".join(f"{l}. {v}" for l,v in zip(LETTERS,options))+"\nAnswer with one letter only."
            out.append({"im":im,"q":text,"label":options.index(correct),"kind":cls,"sha":sha})
            manifest.append({"split":split,"id":item["id"],"image_sha256":sha,"graph_sha256":graph,"kind":cls,"question":text,"answer":LETTERS[options.index(correct)]})
        if len(out)!=cap:raise ValueError("Insufficient valid "+split)
        rows[split]=out
    (a.output_dir/"annotated_qa_manifest.jsonl").write_text("".join(json.dumps(x)+"\n" for x in manifest))
    (a.output_dir/"source_README.md").write_text(card)
    print("VLM ACQUISITION "+json.dumps({"counts":{k:len(v) for k,v in rows.items()},"unique_images":len(seen)//2,"data_license":"CC BY 4.0"}),flush=True)
    processor=AutoProcessor.from_pretrained(MODEL,revision=m_rev)
    model=AutoModelForImageTextToText.from_pretrained(MODEL,revision=m_rev,torch_dtype=torch.float32,attn_implementation="eager")
    model.config.use_cache=False
    # Explicitly constrain adaptation to language attention; the 500M
    # pretrained vision encoder stays frozen.
    model=get_peft_model(model,LoraConfig(r=8,lora_alpha=16,lora_dropout=.0,target_modules=r".*text_model.*\.(q_proj|v_proj)$",bias="none"))
    model.print_trainable_parameters()
    ids=[processor.tokenizer.encode(l,add_special_tokens=False) for l in LETTERS]
    if not all(len(v)==1 for v in ids):raise ValueError("Choice letters not single tokens")
    ids=torch.tensor([v[0] for v in ids])
    def inputs(row,blank=False):
        prompt=processor.apply_chat_template([{"role":"user","content":[{"type":"image"},{"type":"text","text":row["q"]}]}],add_generation_prompt=True,tokenize=False)
        image=Image.new("RGB",(512,512),"white") if blank else row["im"]
        return processor(text=prompt,images=[image],return_tensors="pt")
    def logits(row,blank=False):
        result=model(**inputs(row,blank),use_cache=False)
        return result.logits[0,-1].index_select(0,ids)
    def evaluate(data,blank=False):
        model.eval();counts=collections.defaultdict(lambda:{"correct":0,"total":0});n=0
        with torch.no_grad():
            for row in data:
                pred=int(logits(row,blank).argmax());ok=pred==row["label"];n+=ok
                counts[row["kind"]]["total"]+=1;counts[row["kind"]]["correct"]+=int(ok)
        return {"correct":n,"total":len(data),"accuracy":n/len(data),"by_task":dict(counts)}
    initial=evaluate(rows["validation"]);print("VLM BASE DEV "+json.dumps(initial),flush=True)
    opt=torch.optim.AdamW((x for x in model.parameters() if x.requires_grad),lr=1e-4)
    hist=[];best=None;best_score=-1
    # All model selection uses the dev split. Test is evaluated exactly once.
    order=list(range(len(rows["train"])))
    for epoch in range(2):
        random.Random(44+epoch).shuffle(order);model.train()
        for i,idx in enumerate(order):
            row=rows["train"][idx];opt.zero_grad()
            loss=torch.nn.functional.cross_entropy(logits(row).unsqueeze(0),torch.tensor([row["label"]]))
            if not torch.isfinite(loss):raise ValueError("Nonfinite VLM loss")
            loss.backward();torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad],1.0);opt.step()
            if (i+1)%24==0:print("VLM STEP "+json.dumps({"epoch":epoch+1,"step":i+1,"loss":float(loss)}),flush=True)
        ev=evaluate(rows["validation"]);hist.append(ev);print("VLM DEV "+json.dumps(ev),flush=True)
        if ev["correct"]>best_score:
            best_score=ev["correct"];best={k:p.detach().clone() for k,p in model.named_parameters() if p.requires_grad}
    for k,param in model.named_parameters():
        if k in best:param.data.copy_(best[k])
    test=evaluate(rows["test"]);blank=evaluate(rows["test"],blank=True)
    with model.disable_adapter():base=evaluate(rows["test"])
    model.save_pretrained(a.output_dir/"adapter",safe_serialization=True)
    report={"dataset":DATA,"data_revision":d_rev,"data_license":"CC BY 4.0","model":MODEL,"model_revision":m_rev,"model_license":"Apache 2.0",
            "train":len(rows["train"]),"dev":len(rows["validation"]),"test":len(rows["test"]),"optimizer_steps":2*len(rows["train"]),
            "baseline_dev":initial,"development":hist,"baseline_test":base,"trained_test":test,"blank_image_test":blank,
            "scope":"Publisher synthetic 512px drawings with explicit geometric annotations; trained choice ranking, not free-form answer generation or independent real construction sheets. Image and graph exact-hash split exclusion; no professional verification.","production_approved":False}
    (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("VLM EVALUATION "+json.dumps(report),flush=True)
if __name__=="__main__":main()
