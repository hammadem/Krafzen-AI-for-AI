"""Train 500M vision-language model on independently published CC BY 4.0
synthetic floor drawings and exact graph-derived labels. No benchmark leakage.
Image-ablation evaluation distinguishes visual improvement from option priors.
"""
import argparse,collections,hashlib,io,json,random,re,time,os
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
DATA_REV="0750a54867bd8b20ea2944653e93d7cfaa67ce76"
MODEL_REV="753c1752602b5e739af7a7fa6947a635051897a3"
CAPS={"train":96,"validation":24,"test":48}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);p.add_argument("--budget-minutes",type=float,default=43);p.add_argument("--resume-dir",type=Path);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    started=time.monotonic();deadline=started+a.budget_minutes*60
    if not 1<=a.budget_minutes<=45:raise ValueError("Invalid CPU budget")
    torch.set_num_threads(2);torch.manual_seed(2026);random.seed(2026)
    api=HfApi();di=api.dataset_info(DATA,revision=DATA_REV);mi=api.model_info(MODEL,revision=MODEL_REV)
    d_rev=di.sha;m_rev=mi.sha
    if not (d_rev==DATA_REV and m_rev==MODEL_REV and "license:cc-by-4.0" in di.tags and "license:apache-2.0" in mi.tags):raise ValueError("Source or model license mismatch")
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
            rng=random.Random(sha)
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
            seen.update((sha,graph))
            out.append({"im":im,"q":text,"label":options.index(correct),"kind":cls,"sha":sha})
            manifest.append({"split":split,"id":item["id"],"image_sha256":sha,"graph_sha256":graph,"kind":cls,"question":text,"answer":LETTERS[options.index(correct)]})
        if len(out)!=cap:raise ValueError("Insufficient valid "+split)
        rows[split]=out
    (a.output_dir/"annotated_qa_manifest.jsonl").write_text("".join(json.dumps(x)+"\n" for x in manifest))
    (a.output_dir/"source_README.md").write_text(card)
    print("VLM ACQUISITION "+json.dumps({"counts":{k:len(v) for k,v in rows.items()},"unique_images":len(seen)//2,"data_license":"CC BY 4.0"}),flush=True)
    manifest_hash=hashlib.sha256((a.output_dir/"annotated_qa_manifest.jsonl").read_bytes()).hexdigest()
    if len(seen)!=2*sum(CAPS.values()):raise ValueError("Dataset deduplication invariant")
    processor=AutoProcessor.from_pretrained(MODEL,revision=m_rev)
    # A single global image view instead of multiple crop tokens. Explicit
    # CPU profile: smaller visible detail is a limitation of this experiment.
    processor.do_image_splitting=False
    processor.image_processor.do_image_splitting=False
    model=AutoModelForImageTextToText.from_pretrained(MODEL,revision=m_rev,torch_dtype=torch.float32,attn_implementation="sdpa")
    model.config.use_cache=False
    model=get_peft_model(model,LoraConfig(r=8,lora_alpha=16,lora_dropout=.0,target_modules=r".*text_model.*\.(q_proj|v_proj)$",bias="none"))
    model.print_trainable_parameters()
    base=model.get_base_model()
    vision=base.model.vision_model
    connector=base.model.connector
    if any(p.requires_grad for p in list(vision.parameters())+list(connector.parameters())):raise ValueError("Frozen visual cache requires frozen vision/connector")
    ids=[processor.tokenizer.encode(l,add_special_tokens=False) for l in LETTERS]
    if not all(len(v)==1 for v in ids):raise ValueError("Choice letters not single tokens")
    ids=torch.tensor([v[0] for v in ids])
    cache={}
    def inputs(row,blank=False):
        key=(row["sha"],blank)
        if key in cache:return cache[key]
        prompt=processor.apply_chat_template([{"role":"user","content":[{"type":"image"},{"type":"text","text":row["q"]}]}],add_generation_prompt=True,tokenize=False)
        image=Image.new("RGB",(512,512),"white") if blank else row["im"]
        inp=dict(processor(text=prompt,images=[image],return_tensors="pt"))
        pv=inp.pop("pixel_values");pm=inp.pop("pixel_attention_mask",None)
        if pv.shape[1]!=1:raise ValueError("Single-view processor invariant")
        vision.eval();connector.eval()
        # no_grad rather than inference_mode: later LoRA backward may need
        # to save the frozen image tensor for gradient computation.
        with torch.no_grad():
            inp["image_hidden_states"]=base.model.get_image_features(pv,pm).detach().contiguous()
        num=int((inp["input_ids"]==base.config.image_token_id).sum())
        if num!=inp["image_hidden_states"].shape[0]*inp["image_hidden_states"].shape[1]:raise ValueError("Image token/embedding mismatch")
        cache[key]=inp
        return inp
    def logits(row,blank=False):
        result=model(**inputs(row,blank),use_cache=False,logits_to_keep=1)
        if result.logits.shape[1]!=1:raise ValueError("Expected last-token logits only")
        return result.logits[0,-1].index_select(0,ids)
    class BudgetExpired(Exception):pass
    def check_budget():
        if time.monotonic()>=deadline:raise BudgetExpired("CPU budget reached")
    def evaluate(data,blank=False):
        model.eval();counts=collections.defaultdict(lambda:{"correct":0,"total":0});n=0
        with torch.no_grad():
            for row in data:
                check_budget()
                pred=int(logits(row,blank).argmax());ok=pred==row["label"];n+=ok
                counts[row["kind"]]["total"]+=1;counts[row["kind"]]["correct"]+=int(ok)
        return {"correct":n,"total":len(data),"accuracy":n/len(data),"by_task":dict(counts)}
    opt=torch.optim.AdamW((x for x in model.parameters() if x.requires_grad),lr=1e-4)
    params={k:p for k,p in model.named_parameters() if p.requires_grad}
    def snapshot():return {k:p.detach().cpu().clone() for k,p in params.items()}
    def restore(state):
        if set(state)!=set(params):raise ValueError("Checkpoint adapter parameter mismatch")
        with torch.no_grad():
            for k,p in params.items():p.copy_(state[k])
    # This profile is intentionally incompatible with the timed-out original
    # run: different image preprocessing and no recoverable old adapter.
    identity={"data_revision":d_rev,"model_revision":m_rev,"manifest_sha256":manifest_hash,"profile":"single-view-cached-frozen-vision-last-logit-sdpa-v1","target_steps":192}
    hist=[];best=None;best_score=-1;steps=0;initial=None;finished_eval={}
    def save_checkpoint():
        state={"identity":identity,"steps":steps,"adapter":snapshot(),"optimizer":opt.state_dict(),"history":hist,"best":best,"best_score":best_score,"initial":initial,"evaluation_progress":finished_eval}
        tmp=a.output_dir/"checkpoint.tmp";torch.save(state,tmp);os.replace(tmp,a.output_dir/"checkpoint.pt")
        # Standard PEFT adapter for inspection; checkpoint.pt also has optimizer.
        model.save_pretrained(a.output_dir/"latest_adapter",safe_serialization=True)
        progress={"identity":identity,"optimizer_steps_completed":steps,"target_steps":192,"development":hist,"baseline_dev":initial,"evaluation_progress":finished_eval,"training_complete":False,"production_approved":False}
        (a.output_dir/"progress.json").write_text(json.dumps(progress,indent=2)+"\n")
        print("VLM CHECKPOINT "+json.dumps({"steps":steps,"evaluated_epochs":len(hist)}),flush=True)
    if a.resume_dir:
        path=a.resume_dir/"checkpoint.pt"
        if not path.is_file():raise ValueError("Resume artifact has no checkpoint.pt")
        state=torch.load(path,map_location="cpu",weights_only=True)
        if state["identity"]!=identity:raise ValueError("Checkpoint provenance mismatch")
        steps=state["steps"];hist=state["history"];best=state["best"];best_score=state["best_score"];initial=state["initial"];finished_eval=state["evaluation_progress"]
        if type(steps) is not int or not 0<=steps<=192 or len(hist)>steps//96:raise ValueError("Invalid checkpoint progress")
        restore(state["adapter"]);opt.load_state_dict(state["optimizer"])
        print("VLM RESUME "+json.dumps({"steps":steps,"epochs":len(hist)}),flush=True)
    # Evaluate only whole partitions. Every saved training checkpoint is
    # restartable. No held-out metrics are used for checkpoint selection.
    try:
        if initial is None:
            initial=evaluate(rows["validation"]);print("VLM BASE DEV "+json.dumps(initial),flush=True)
            save_checkpoint()
        for epoch in range(2):
            order=list(range(len(rows["train"])));random.Random(44+epoch).shuffle(order)
            model.train();vision.eval();connector.eval()
            for i,idx in enumerate(order):
                if epoch*96+i<steps:continue
                check_budget()
                row=rows["train"][idx];opt.zero_grad(set_to_none=True)
                loss=torch.nn.functional.cross_entropy(logits(row).unsqueeze(0),torch.tensor([row["label"]]))
                if not torch.isfinite(loss):raise ValueError("Nonfinite VLM loss")
                loss.backward();torch.nn.utils.clip_grad_norm_(list(params.values()),1.0);opt.step()
                steps+=1
                if steps%12==0:
                    print("VLM STEP "+json.dumps({"epoch":epoch+1,"step":steps,"loss":float(loss.detach())}),flush=True)
                    save_checkpoint()
            if len(hist)<=epoch:
                ev=evaluate(rows["validation"]);hist.append(ev);print("VLM DEV "+json.dumps(ev),flush=True)
                if ev["correct"]>best_score:best_score=ev["correct"];best=snapshot()
                save_checkpoint()
        if steps!=192 or len(hist)!=2 or best is None:raise ValueError("Incomplete training")
        # Persist the final optimizer state before restoring the dev-selected
        # adapter for held-out evaluation. Resume will select the same adapter.
        last=snapshot();restore(best)
        try:
            if "trained_test" not in finished_eval:
                finished_eval["trained_test"]=evaluate(rows["test"])
            if "blank_image_test" not in finished_eval:
                finished_eval["blank_image_test"]=evaluate(rows["test"],blank=True)
            if "baseline_test" not in finished_eval:
                with model.disable_adapter():finished_eval["baseline_test"]=evaluate(rows["test"])
        finally:
            restore(last);save_checkpoint()
        restore(best)
        model.save_pretrained(a.output_dir/"adapter",safe_serialization=True)
        report={"dataset":DATA,"data_revision":d_rev,"data_license":"CC BY 4.0","model":MODEL,"model_revision":m_rev,"model_license":"Apache 2.0",
                "train":len(rows["train"]),"dev":len(rows["validation"]),"test":len(rows["test"]),"optimizer_steps":steps,"manifest_sha256":manifest_hash,
                "profile":identity["profile"],"baseline_dev":initial,"development":hist,**finished_eval,
                "training_complete":True,"scope":"Publisher synthetic 512px drawings resized to a single model-native global view; exact graph-derived labels. Frozen visual embeddings cached, language attention LoRA trained. Choice ranking, not free-form or independent real construction sheet interpretation. No professional verification.","production_approved":False}
        (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
        (a.output_dir/"progress.json").write_text(json.dumps({"identity":identity,"optimizer_steps_completed":steps,"target_steps":192,"training_complete":True,"production_approved":False},indent=2)+"\n")
        print("VLM EVALUATION "+json.dumps(report),flush=True)
    except BudgetExpired:
        # Leave a valid artifact and a non-success status, never label an
        # incomplete run as passing. Save even if interrupted during dev/test.
        save_checkpoint()
        raise SystemExit("CPU budget reached; resume using the checkpoint artifact")
if __name__=="__main__":main()
