"""CPU-only, bounded AEC context extraction experiment. Not a production model.

Only approved IFC fixtures are used. Never train on customer drawings or
copyrighted codebooks. This script does not modify the application model.
"""
from pathlib import Path
import argparse, hashlib, json, random, re, sys, time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.reference_retrieval import _index
from scripts.build_ifc_qa_corpus import generate

BASE="HuggingFaceTB/SmolLM2-135M-Instruct"
REVISION="ee72e5415c002e8fc0566a191a07c0b2b708875a"

def examples():
    docs={d["dataset_id"]:d for d in _index()}
    rows=generate()
    output=[]
    for row in rows:
        doc=docs[row["dataset_id"]]
        evidence={"schema":doc["schema"],"product_counts":doc["entity_counts"]}
        prompt=make_prompt(evidence,row["question"])
        output.append({**row,"prompt":prompt})
    return output

INSTRUCTION="Read the supplied reference-model evidence. Return only the exact answer. Do not infer unknown values. If a requested class is absent from the evidence, return UNKNOWN.\nEvidence: "
CLASSES=("IfcWall","IfcWallStandardCase","IfcBeam","IfcColumn","IfcSlab","IfcPipeSegment","IfcDuctSegment","IfcDoor","IfcWindow","IfcBuilding","IfcSite","IfcPump","IfcFan","IfcSpace","IfcFlowTerminal","IfcRoof")

def make_prompt(evidence,question):
    return INSTRUCTION+json.dumps(evidence,sort_keys=True)+"\nQuestion: "+question

def synthetic_examples(split,seed,count):
    """Original synthetic tables with independently seeded train/dev/test evidence."""
    rng=random.Random(seed)
    rows=[]
    for i in range(count):
        names=rng.sample(CLASSES,rng.randint(3,10))
        counts={name:rng.randint(1,9999) for name in names}
        if i%4==0:
            counts[rng.choice(names)]=0
        absent=i%3==0
        target=rng.choice(sorted(set(CLASSES)-set(names))) if absent else rng.choice(names)
        question=f"How many {target} product instances are in this reference model?"
        evidence={"schema":rng.choice(("IFC4","IFC2X3")),"product_counts":counts}
        rows.append({"dataset_id":f"synthetic_{split}_{i}","source_group":f"original_synthetic_{split}_v2","split":split,
                     "question":question,"answer":"UNKNOWN" if absent else str(counts[target]),
                     "prompt":make_prompt(evidence,question),"evidence":evidence,
                     "license":"Original synthetic evidence"})
    return rows

def abstention_examples():
    rows=[]
    for i,entity in enumerate(("IfcWall","IfcDoor","IfcBeam","IfcPump","IfcFan","IfcSpace")):
        evidence={"schema":"IFC4","product_counts":{"IfcBuilding":1,"IfcSite":1}}
        q=f"How many {entity} product instances are in this reference model?"
        rows.append({"dataset_id":f"absent_class_{i}","question":q,"answer":"UNKNOWN","prompt":make_prompt(evidence,q)})
    return rows

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--steps",type=int,default=24)
    p.add_argument("--independent-revit",action="store_true")
    p.add_argument("--numeric-augmentation",action="store_true")
    args=p.parse_args()
    if not 1<=args.steps<=512:raise ValueError("CPU experiment step limit is 512")
    import torch
    from transformers import AutoModelForCausalLM,AutoTokenizer
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    torch.set_num_threads(2);torch.manual_seed(44);random.seed(44)
    rows=examples()
    training=[r for r in rows if r["split"]=="train"]
    evaluation=[r for r in rows if r["split"]=="test"]
    if not training or not evaluation:raise ValueError("Missing source-disjoint data")
    if {r["source_group"] for r in training}&{r["source_group"] for r in evaluation}:raise ValueError("Source overlap")
    external=[]
    external_sources=[]
    if args.independent_revit:
        import tempfile
        from collections import Counter
        import ifcopenshell
        from scripts.verify_public_revit_fixture import FIXTURES,fetch_fixture,REPOSITORY,REVISION as IFC_REVISION,LICENSE_URL
        with tempfile.TemporaryDirectory(prefix="independent-ifc-") as folder:
            for name,size,digest in FIXTURES:
                if not name.endswith(".ifc"):continue
                assert digest not in {r["source_sha256"] for r in rows}
                model=ifcopenshell.open(str(fetch_fixture(name,size,digest,Path(folder))))
                counts=dict(sorted(Counter(x.is_a() for x in model.by_type("IfcProduct")).items()))
                evidence={"schema":model.schema,"product_counts":counts}
                questions=[("What IFC schema does this reference model declare?",model.schema)]
                # Choose up to twelve classes without tuning to model outcomes.
                questions.extend((f"How many {k} product instances are in this reference model?",str(v)) for k,v in list(counts.items())[:12])
                for question,answer in questions:
                    external.append({"dataset_id":name,"question":question,"answer":answer,
                       "prompt":make_prompt(evidence,question)})
                external_sources.append({"name":name,"sha256":digest,"source":REPOSITORY,"revision":IFC_REVISION,"license":"MIT","license_url":LICENSE_URL,"attribution":"Copyright (c) 2021 magnetar-io"})
        if not external:raise ValueError("No independent reference cases")
    args.output_dir.mkdir(parents=True,exist_ok=True)
    from huggingface_hub import snapshot_download
    source=Path(snapshot_download(repo_id=BASE,revision=REVISION,
        allow_patterns=["config.json","generation_config.json","tokenizer.json","tokenizer_config.json",
                        "special_tokens_map.json","vocab.json","merges.txt","model.safetensors","model.safetensors.index.json","model-*.safetensors"],
        max_workers=2))
    config=json.loads((source/"config.json").read_text())
    if not isinstance(config.get("model_type"),str) or not config["model_type"]:
        raise ValueError("Pinned upstream config lacks model_type; refusing to invent architecture")
    if not list(source.glob("*.safetensors")):raise ValueError("Pinned safetensors unavailable")
    print("PINNED BASE CONFIG",config["model_type"],"revision",REVISION,flush=True)
    tokenizer=AutoTokenizer.from_pretrained(source,local_files_only=True,trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(source,local_files_only=True,trust_remote_code=False,
        use_safetensors=True,torch_dtype=torch.float32)
    def prompt_text(row):
        return tokenizer.apply_chat_template([{"role":"user","content":row["prompt"]}],tokenize=False,add_generation_prompt=True)
    def evaluate(net, cases):
        net.eval();results=[]
        for row in cases:
            inputs=tokenizer(prompt_text(row),return_tensors="pt",truncation=True,max_length=768)
            with torch.no_grad():
                generated=net.generate(**inputs,max_new_tokens=48,do_sample=False,pad_token_id=tokenizer.eos_token_id)
            predicted=tokenizer.decode(generated[0][inputs["input_ids"].shape[1]:],skip_special_tokens=True).strip()
            norm=lambda x:" ".join(x.casefold().strip().split())
            results.append({"dataset_id":row["dataset_id"],"question":row["question"],"expected":row["answer"],
                            "prediction":predicted,"exact_match":norm(predicted)==norm(row["answer"])})
        return {"count":len(results),"correct":sum(x["exact_match"] for x in results),"results":results}
    abstention=abstention_examples() if args.numeric_augmentation else []
    development=synthetic_examples("development",851291,36) if args.numeric_augmentation else []
    synthetic_test=synthetic_examples("test",1832069,96) if args.numeric_augmentation else []
    abstention_before=evaluate(model,abstention) if abstention else None
    synthetic_before=evaluate(model,synthetic_test) if synthetic_test else None
    before=evaluate(model,evaluation)
    independent_before=evaluate(model,external) if external else None
    model=get_peft_model(model,LoraConfig(r=16,lora_alpha=32,target_modules=["q_proj","k_proj","v_proj","o_proj"],lora_dropout=0.05,task_type="CAUSAL_LM"))
    optimizer=torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),lr=3e-4)
    model.train();losses=[]
    augmented=synthetic_examples("train",7341,256) if args.numeric_augmentation else []
    shuffled=training[:];random.shuffle(shuffled)
    if augmented:
        random.shuffle(augmented)
        real_iter=iter(shuffled*6); synthetic_iter=iter(augmented*3)
        shuffled=[next(real_iter) if i%3==0 else next(synthetic_iter) for i in range(args.steps)]
    checkpoints=[]
    best_state=None
    best_score=(-1,-1)
    for step in range(args.steps):
        row=shuffled[step%len(shuffled)]
        prompt=prompt_text(row)
        prefix=tokenizer(prompt,add_special_tokens=False).input_ids
        target=tokenizer(row["answer"]+tokenizer.eos_token,add_special_tokens=False).input_ids
        if len(prefix)+len(target)>768:continue
        input_ids=torch.tensor([prefix+target],dtype=torch.long)
        labels=torch.tensor([[-100]*len(prefix)+target],dtype=torch.long)
        optimizer.zero_grad()
        loss=model(input_ids=input_ids,attention_mask=torch.ones_like(input_ids),labels=labels).loss
        if not torch.isfinite(loss):raise ValueError("Nonfinite training loss")
        loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.0);optimizer.step()
        losses.append(float(loss.detach()))
        print(f"step {step+1} loss {losses[-1]:.5f}",flush=True)
        if development and ((step+1)%128==0 or step+1==args.steps):
            dev=evaluate(model,development)
            absent=[x for x in dev["results"] if x["expected"]=="UNKNOWN"]
            known=[x for x in dev["results"] if x["expected"]!="UNKNOWN"]
            score=(min(sum(x["exact_match"] for x in absent)/len(absent),sum(x["exact_match"] for x in known)/len(known)),dev["correct"])
            checkpoints.append({"step":step+1,"development_correct":dev["correct"],"development_count":dev["count"],
                                "missing_correct":sum(x["exact_match"] for x in absent),"missing_count":len(absent),
                                "known_correct":sum(x["exact_match"] for x in known),"known_count":len(known)})
            print("DEVELOPMENT CHECKPOINT "+json.dumps(checkpoints[-1]),flush=True)
            if score>best_score:
                best_score=score
                best_state={k:v.detach().cpu().clone() for k,v in get_peft_model_state_dict(model).items()}
                best_step=step+1
            model.train()
            if score==(1.0,len(development)):
                break
    if not losses:raise ValueError("No training steps completed")
    if best_state is not None:
        set_peft_model_state_dict(model,best_state)
    after=evaluate(model,evaluation)
    synthetic_after=evaluate(model,synthetic_test) if synthetic_test else None
    abstention_after=evaluate(model,abstention) if abstention else None
    independent_after=evaluate(model,external) if external else None
    model.save_pretrained(args.output_dir/"adapter",safe_serialization=True)
    tokenizer.save_pretrained(args.output_dir/"tokenizer")
    corpus="\n".join(json.dumps(r,sort_keys=True) for r in rows+augmented)
    report={"base_model":BASE,"revision":REVISION,"license":"Apache-2.0 base; CC BY 4.0 IFC corpus attribution retained",
            "train_rows":len(training),"numeric_augmentation_rows":len(augmented),"development_checkpoints":checkpoints,"selected_step":best_step if best_state is not None else len(losses),"synthetic_test":{"before":synthetic_before,"after":synthetic_after,"scope":"Separate synthetic evidence seed; no checkpoint selection using test."},"abstention_evaluation":{"before":abstention_before,"after":abstention_after,"scope":"Synthetic missing-class evidence; held out from training; not source-model evaluation."},"heldout_rows":len(evaluation),"steps":len(losses),"losses":losses,
            "source_sha256":hashlib.sha256(corpus.encode()).hexdigest(),"before":before,"after":after,
            "scope":"Source-group-separated reference extraction experiment, not independent real-world design evaluation.",
            "production_approved":False,"independent_source_evaluation":{"sources":external_sources,"before":independent_before,"after":independent_after,"scope":"Different public repository; two reference IFC files, possible related source revisions. Counts extracted deterministically; not architectural reasoning or native Revit execution."}}
    (args.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    (args.output_dir/"source_manifest.jsonl").write_text(corpus+"\n")
    print(json.dumps({k:v for k,v in report.items() if k not in ("before","after","losses","independent_source_evaluation","synthetic_test","abstention_evaluation")}))
    print(f"Exact match before {before['correct']}/{before['count']}; after {after['correct']}/{after['count']}")
    if synthetic_after:
        print(f"SYNTHETIC TEST exact match {synthetic_after['correct']}/{synthetic_after['count']}")
        for category,subset in (("missing",[r for r in synthetic_after["results"] if r["expected"]=="UNKNOWN"]),("known",[r for r in synthetic_after["results"] if r["expected"]!="UNKNOWN"])):
            print(f"SYNTHETIC TEST {category}: {sum(r['exact_match'] for r in subset)}/{len(subset)}")
    if abstention_after: print(f"LEGACY ABSTENTION {abstention_after['correct']}/{abstention_after['count']}")
    if external: print(f"INDEPENDENT IFC exact match before {independent_before['correct']}/{independent_before['count']}; after {independent_after['correct']}/{independent_after['count']}")
if __name__=="__main__":main()
