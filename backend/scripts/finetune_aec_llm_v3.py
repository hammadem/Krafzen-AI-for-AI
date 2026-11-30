"""Improve exact numeric copying, with development-only checkpoint selection.
Fresh external GNI project models are read only after the checkpoint freezes.
No customer data, no deterministic answer substitution, no inference activation.
"""
import argparse,hashlib,json,random,sys,copy
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from finetune_aec_llm import BASE,REVISION,examples
from gni_bim_corpus import load_models,count_cases,ATTRIBUTION,SOURCE

TYPES=["IfcWall","IfcDoor","IfcWindow","IfcColumn","IfcBeam","IfcSlab","IfcSpace","IfcBuildingStorey","IfcMember","IfcPlate","IfcStair","IfcOpeningElement","IfcRoof","IfcFurnishingElement"]
def make_prompt(evidence,question):
    return "Read the supplied reference-model evidence. Return only the exact answer. Do not infer unknown values.\nEvidence: "+json.dumps(evidence,sort_keys=True)+"\nQuestion: "+question
def synthetic(seed,count):
    r=random.Random(seed);rows=[]
    for i in range(count):
        keys=r.sample(TYPES,r.randint(5,12))
        values={k:r.choice([0,r.randint(1,9),r.randint(10,99),r.randint(100,999),r.randint(1000,9999)]) for k in keys}
        schema=r.choice(["IFC2X3","IFC4","IFC4X3"])
        ev={"schema":schema,"product_counts":values}
        if i%9==0:question="What IFC schema does this reference model declare?";answer=schema
        elif i%11==0:
            k=next(k for k in TYPES if k not in values);question=f"How many {k} product instances are in this reference model?";answer="unknown"
        else:
            k=r.choice(keys);question=r.choice([f"How many {k} product instances are in this reference model?",f"Return the exact count of {k}.",f"Which number is listed for {k}?"]);answer=str(values[k])
        rows.append({"dataset_id":f"synthetic-{seed}-{i}","question":question,"answer":answer,"prompt":make_prompt(ev,question)})
    return rows
def external_cases(archive):
    rows=[];sources=[]
    for digest,model in load_models(archive,"external",16):
        ev0=count_cases(model,digest);ev={"schema":ev0["schema"],"product_counts":ev0["counts"]}
        cases=[("What IFC schema does this reference model declare?",model.schema)]
        cases.extend((f"How many {k} product instances are in this reference model?",str(v)) for k,v in sorted(ev0["counts"].items()))
        for q,a in cases:rows.append({"dataset_id":digest,"question":q,"answer":a,"prompt":make_prompt(ev,q)})
        sources.append(digest)
    return rows,sources
def main():
    p=argparse.ArgumentParser();p.add_argument("--external",required=True);p.add_argument("--output-dir",type=Path,required=True);p.add_argument("--steps",type=int,default=384);a=p.parse_args()
    if a.steps not in (384,768):raise ValueError("Use declared bounded training schedule")
    import torch
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from huggingface_hub import snapshot_download
    torch.manual_seed(44);torch.set_num_threads(2);random.seed(44)
    source=Path(snapshot_download(repo_id=BASE,revision=REVISION,allow_patterns=["config.json","generation_config.json","tokenizer.json","tokenizer_config.json","special_tokens_map.json","vocab.json","merges.txt","model.safetensors","model.safetensors.index.json","model-*.safetensors"],max_workers=2))
    tokenizer=AutoTokenizer.from_pretrained(source,local_files_only=True,trust_remote_code=False)
    base=AutoModelForCausalLM.from_pretrained(source,local_files_only=True,trust_remote_code=False,use_safetensors=True,torch_dtype=torch.float32)
    old=examples();original_train=[r for r in old if r["split"]=="train"];original_dev=[r for r in old if r["split"]=="test"]
    # Original holdout already examined; now explicitly development only.
    train=original_train+synthetic(48103,640)
    dev=original_dev+synthetic(90221,64)
    assert not {r["prompt"] for r in train}&{r["prompt"] for r in dev}
    def text(row):return tokenizer.apply_chat_template([{"role":"user","content":row["prompt"]}],tokenize=False,add_generation_prompt=True)
    def evaluate(net,rows):
        net.eval();results=[]
        for row in rows:
            inputs=tokenizer(text(row),return_tensors="pt",truncation=True,max_length=768)
            with torch.inference_mode():
                generated=net.generate(**inputs,max_new_tokens=12,do_sample=False,pad_token_id=tokenizer.eos_token_id,return_dict_in_generate=True,output_scores=True)
            tokens=generated.sequences[0,inputs["input_ids"].shape[1]:]
            pred=tokenizer.decode(tokens,skip_special_tokens=True).strip()
            probs=[float(torch.softmax(scores[0].float(),dim=-1)[token]) for scores,token in zip(generated.scores,tokens)]
            confidence=min(probs) if probs else 0.
            results.append({"source":row["dataset_id"],"question":row["question"],"expected":row["answer"],"prediction":pred,
              "correct":pred.casefold()==row["answer"].casefold(),"confidence":confidence})
        n=len(results);correct=sum(r["correct"] for r in results)
        return {"total":n,"correct":correct,"accuracy":correct/n,"results":results}
    model=get_peft_model(base,LoraConfig(r=16,lora_alpha=32,target_modules=["q_proj","k_proj","v_proj","o_proj"],lora_dropout=.05,task_type="CAUSAL_LM"))
    optimizer=torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),lr=3e-4)
    schedule=list(range(128,a.steps+1,128))
    rng=random.Random(44);order=train[:];rng.shuffle(order);best=None;checkpoints=[];losses=[]
    model.train()
    for step in range(a.steps):
        if step and step%len(order)==0:rng.shuffle(order)
        row=order[step%len(order)];prefix=tokenizer(text(row),add_special_tokens=False).input_ids
        target=tokenizer(row["answer"]+tokenizer.eos_token,add_special_tokens=False).input_ids
        if len(prefix)+len(target)>768:raise ValueError("Training case exceeds bound")
        ids=torch.tensor([prefix+target],dtype=torch.long);labels=torch.tensor([[-100]*len(prefix)+target],dtype=torch.long)
        optimizer.zero_grad();loss=model(input_ids=ids,attention_mask=torch.ones_like(ids),labels=labels).loss
        if not torch.isfinite(loss):raise ValueError("Nonfinite loss")
        loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.0);optimizer.step();losses.append(float(loss.detach()))
        if (step+1)%32==0:print("STEP",step+1,"LOSS",sum(losses[-32:])/32,flush=True)
        if step+1 in schedule:
            score=evaluate(model,dev);checkpoints.append({"step":step+1,"total":score["total"],"correct":score["correct"]})
            print("DEVELOPMENT",step+1,score["correct"],"/",score["total"],flush=True)
            if best is None or score["correct"]>best[0]:
                best=(score["correct"],step+1,{k:v.detach().cpu().clone() for k,v in get_peft_model_state_dict(model).items()},score)
            model.train()
    assert best is not None
    set_peft_model_state_dict(model,best[2])
    # Confidence threshold is chosen on dev only; minimum useful coverage.
    choices=[]
    for threshold in (.5,.7,.8,.9,.95,.98,.99):
        accepted=[r for r in best[3]["results"] if r["confidence"]>=threshold]
        if accepted and len(accepted)/len(dev)>=.5 and sum(r["correct"] for r in accepted)/len(accepted)>=.98:choices.append(threshold)
    threshold=min(choices) if choices else .99
    # External archive parsed only after selection and threshold freeze.
    external,sources=external_cases(a.external)
    assert len(set(sources))==len(sources) and len(sources)>=5
    assert not set(sources)&{r["source_sha256"] for r in old}
    assert not {r["prompt"] for r in external}&{r["prompt"] for r in train}
    result=evaluate(model,external)
    accepted=[r for r in result["results"] if r["confidence"]>=threshold];n=len(accepted);ok=sum(r["correct"] for r in accepted)
    acc=ok/n if n else 0;coverage=n/len(external)
    gates={"exact_answer":result["accuracy"]>=.95,"accepted_accuracy":acc>=.98,"coverage":coverage>=.5,"source_support":len(sources)>=5,"case_support":len(external)>=80,"development_threshold":bool(choices)}
    a.output_dir.mkdir(parents=True,exist_ok=True);model.save_pretrained(a.output_dir/"adapter",safe_serialization=True);tokenizer.save_pretrained(a.output_dir/"tokenizer")
    report={"base":BASE,"revision":REVISION,"training_rows":len(train),"synthetic_training_rows":640,"steps":a.steps,"selected_step":best[1],
      "development":checkpoints,"selected_development":best[3],"external":result,"external_source_hashes":sources,
      "confidence_threshold":threshold,"eligible_development_thresholds":choices,"accepted":n,"accepted_correct":ok,"accepted_accuracy":acc,"coverage":coverage,
      "source":SOURCE,"attribution":ATTRIBUTION,"gates":gates,"eligible_for_review":all(gates.values()),"production_approved":False,
      "scope":"Exact schema and count extraction from supplied evidence, synthetic numeric-copy augmentation; fresh GNI coursework sources. No general reasoning or design certification."}
    (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2))
    (a.output_dir/"training_manifest.json").write_text(json.dumps({"synthetic_seed":48103,"synthetic_rows":640,"development_seed":90221,"development_rows":64,"training_prompt_sha256":hashlib.sha256("\n".join(r["prompt"] for r in train).encode()).hexdigest()},indent=2))
    print("AEC V3",json.dumps({k:v for k,v in report.items() if k not in ("external","selected_development","external_source_hashes")}|{"external_accuracy":result["accuracy"],"external_correct":result["correct"],"external_total":result["total"]}),flush=True)
if __name__=="__main__":main()
