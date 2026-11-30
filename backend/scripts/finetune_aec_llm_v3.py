"""Numeric-balanced LoRA training, with new source-disjoint independent IFC tests.
Only synthetic numeric evidence and the existing approved reference training split
enter optimization. No final test prompts, counts or sources are used in training.
"""
import argparse,hashlib,json,random,sys,tempfile
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from finetune_aec_llm import examples,BASE,REVISION
from model_quality_sources import SOURCES,fetch,manifest

SEED=731
CLASSES=["IfcWall","IfcColumn","IfcDoor","IfcWindow","IfcBeam","IfcSlab","IfcBuilding","IfcBuildingStorey","IfcSpace","IfcOpeningElement","IfcSite","IfcGrid","IfcShadingDevice","IfcFurniture","IfcFlowTerminal","IfcDistributionElement","IfcRoof","IfcStair","IfcRailing","IfcCurtainWall","IfcFooting","IfcMember","IfcPlate","IfcCovering","IfcBuildingElementProxy","IfcSanitaryTerminal"]
SCHEMAS=["IFC2X3","IFC4","IFC4X3_ADD2"]
def row(schema,counts,key,style=0,unknown=False):
    evidence={"schema":schema,"product_counts":counts}
    if key=="schema":question=["What IFC schema does this reference model declare?","Report the declared IFC schema.","Which schema is specified in the evidence?"][style%3];answer=schema
    else:
        question=[f"How many {key} product instances are in this reference model?",f"Report the exact count of {key} instances.",f"What is the number of {key} products in the supplied evidence?"][style%3]
        answer=str(counts[key]) if key in counts else "UNKNOWN"
    prompt="Read the supplied reference-model evidence. Return only the exact answer. If the requested field is absent, return UNKNOWN. Do not infer unknown values.\nEvidence: "+json.dumps(evidence,sort_keys=True)+"\nQuestion: "+question
    return {"prompt":prompt,"answer":answer,"question":question,"key":key,"kind":"schema" if key=="schema" else "missing" if unknown else "count"}
def synthetic(rng,n):
    result=[]
    for i in range(n):
        keys=rng.sample(CLASSES,rng.randint(4,22))
        counts={k:rng.randint(1,9999) if rng.random()<.75 else rng.randint(0,9) for k in keys}
        key="schema" if i%10==0 else rng.choice([k for k in CLASSES if k not in keys]) if i%10==1 else rng.choice(keys)
        result.append(row(rng.choice(SCHEMAS),counts,key,i%3,key not in counts and key!="schema"))
    return result

def evaluate_cases(model,tok,cases):
    import torch
    model.eval();out=[]
    for r in cases:
        prompt=tok.apply_chat_template([{"role":"user","content":r["prompt"]}],tokenize=False,add_generation_prompt=True)
        encoded=tok(prompt,return_tensors="pt")
        if encoded.input_ids.shape[1]>1024:raise ValueError("Unexpected evaluation truncation")
        with torch.no_grad():g=model.generate(**encoded,max_new_tokens=12,do_sample=False,pad_token_id=tok.eos_token_id)
        pred=tok.decode(g[0][encoded.input_ids.shape[1]:],skip_special_tokens=True).strip()
        out.append({"source":r.get("source","synthetic"),"kind":r["kind"],"question":r["question"],"expected":r["answer"],"prediction":pred,"correct":pred.casefold()==r["answer"].casefold()})
    by={}
    for r in out:
        for key in ("kind:"+r["kind"],"source:"+r["source"]):
            a=by.setdefault(key,{"correct":0,"total":0});a["total"]+=1;a["correct"]+=r["correct"]
    return {"correct":sum(r["correct"] for r in out),"total":len(out),"groups":by,"results":out}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True,type=Path);p.add_argument("--steps",type=int,default=512);a=p.parse_args()
    if not 128<=a.steps<=1024:raise ValueError("Bounded experiment")
    import torch,ifcopenshell
    from transformers import AutoModelForCausalLM,AutoTokenizer
    from peft import LoraConfig,get_peft_model
    from huggingface_hub import snapshot_download
    torch.set_num_threads(2);torch.manual_seed(SEED);random.seed(SEED)
    rng=random.Random(SEED)
    old=examples();real=[r for r in old if r["split"]=="train"]
    generated=synthetic(rng,a.steps*2)
    # Numeric balance and varied decoy counts; no examples from external files.
    training=generated+real*2
    rng.shuffle(training)
    dev=synthetic(random.Random(22091),64)
    train_hashes={hashlib.sha256(r["prompt"].encode()).hexdigest() for r in training}
    assert not train_hashes&{hashlib.sha256(r["prompt"].encode()).hexdigest() for r in dev}
    source=Path(snapshot_download(repo_id=BASE,revision=REVISION,allow_patterns=["config.json","generation_config.json","tokenizer.json","tokenizer_config.json","special_tokens_map.json","vocab.json","merges.txt","*.safetensors","model.safetensors.index.json"],max_workers=2))
    assert json.loads((source/"config.json").read_text()).get("model_type")=="llama"
    tok=AutoTokenizer.from_pretrained(source,local_files_only=True,trust_remote_code=False)
    base=AutoModelForCausalLM.from_pretrained(source,local_files_only=True,trust_remote_code=False,use_safetensors=True,torch_dtype=torch.float32)
    model=get_peft_model(base,LoraConfig(r=16,lora_alpha=32,target_modules=["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj"],lora_dropout=.05,task_type="CAUSAL_LM"))
    opt=torch.optim.AdamW((v for v in model.parameters() if v.requires_grad),lr=3e-4)
    a.output_dir.mkdir(parents=True,exist_ok=True)
    best=-1;history=[];losses=[]
    for i in range(a.steps):
        model.train();r=training[i%len(training)]
        prefix=tok(tok.apply_chat_template([{"role":"user","content":r["prompt"]}],tokenize=False,add_generation_prompt=True),add_special_tokens=False).input_ids
        target=tok(r["answer"]+tok.eos_token,add_special_tokens=False).input_ids
        if len(prefix)+len(target)>1024:raise ValueError("Unexpected training truncation")
        ids=torch.tensor([prefix+target]);labels=torch.tensor([[-100]*len(prefix)+target])
        opt.zero_grad();loss=model(input_ids=ids,attention_mask=torch.ones_like(ids),labels=labels).loss
        if not torch.isfinite(loss):raise ValueError("Nonfinite loss")
        loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.0);opt.step();losses.append(float(loss.detach()))
        if (i+1)%128==0 or i+1==a.steps:
            report=evaluate_cases(model,tok,dev);history.append({"steps":i+1,"correct":report["correct"],"total":report["total"]})
            print("DEV",history[-1],flush=True)
            if report["correct"]>best:
                best=report["correct"];model.save_pretrained(a.output_dir/"adapter",safe_serialization=True)
    # Select checkpoint solely on synthetic development data before opening fresh files.
    from peft import PeftModel
    del model,base,opt
    import gc;gc.collect()
    base=AutoModelForCausalLM.from_pretrained(source,local_files_only=True,trust_remote_code=False,use_safetensors=True,torch_dtype=torch.float32)
    model=PeftModel.from_pretrained(base,a.output_dir/"adapter",is_trainable=False)
    cases=[];sources=[]
    with tempfile.TemporaryDirectory() as folder:
        for s in SOURCES:
            if s["group"]=="revit":continue # previously examined; not a new independent test
            m=ifcopenshell.open(str(fetch(s,folder)))
            counts=dict(sorted(Counter(x.is_a() for x in m.by_type("IfcProduct")).items()))
            # Bound context length and sample across count magnitude, never by outcome.
            keys=sorted(counts,key=lambda k:(counts[k],k))
            chosen=keys if len(keys)<=24 else [keys[round(i*(len(keys)-1)/23)] for i in range(24)]
            evidence={k:counts[k] for k in chosen}
            queries=["schema"]+chosen+["IfcFictionalUnknownProduct"]
            for i,k in enumerate(queries):cases.append({**row(m.schema,evidence,k,i%3,k=="IfcFictionalUnknownProduct"),"source":s["group"]})
            sources.append(manifest(s))
    result=evaluate_cases(model,tok,cases)
    accuracy=result["correct"]/result["total"]
    groups=result["groups"]
    gate={"independent_exact_match_at_least_95_percent":accuracy>=.95,"every_source_at_least_90_percent":all(v["correct"]/v["total"]>=.90 for k,v in groups.items() if k.startswith("source:")),"missing_fields_all_abstain":groups["kind:missing"]["correct"]==groups["kind:missing"]["total"],"independent_cases_at_least_50":result["total"]>=50,"development_at_least_90_percent":best/len(dev)>=.90}
    report={"base_model":BASE,"revision":REVISION,"training_examples_pool":len(training),"synthetic_pool":len(generated),"approved_reference_pool":len(real),"optimization_steps":len(losses),"development_history":history,"selected_development_correct":best,"selected_development_total":len(dev),"independent":result,"sources":sources,"gates":gate,"passed":all(gate.values()),"production_approved":False,"scope":"Raw exact-answer extraction from supplied bounded IFC count evidence, not design, safety or engineering reasoning. Fresh public source groups only; no customer data."}
    tok.save_pretrained(a.output_dir/"tokenizer")
    (a.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2))
    print("LANGUAGE V3",json.dumps({k:report[k] for k in ("optimization_steps","development_history","gates","passed")}|{"independent_correct":result["correct"],"independent_total":result["total"],"groups":groups}),flush=True)
    if not report["passed"]:raise SystemExit(2)
if __name__=="__main__":main()
