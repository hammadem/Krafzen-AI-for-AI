"""CPU-only supervised LLM evidence-choice experiment, separate from number generation.

Train LoRA to select a randomized field ID. Decode only valid IDs, then copy
the declared value from the provided evidence table. No customer data, no
production activation; raw selector correctness is measured independently.
"""
import argparse,hashlib,json,random,re,sys,tempfile
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.reference_retrieval import _index
from scripts.build_ifc_qa_corpus import group
from scripts.finetune_aec_llm import BASE,REVISION,synthetic_examples

IDS="ABCDEFGHIJKLMNOPQRSTUVWXYZ"
UNKNOWN="@unknown";SCHEMA="@schema";INVENTORY="@inventory"
FORM={
 "train":("How many {key} product instances are in this reference model?","Report the exact count of {key} occurrences."),
 "dev":("Give the number of {key} products in the supplied evidence.","Tally the {key} occurrences."),
 "test":("What is the total number of {key} instances recorded in the table?","How many instances are recorded under the exact class {key}?"),
}
ABSENT=("IfcWall","IfcWallStandardCase","IfcPipeSegment","IfcDuctSegment","IfcPump","IfcFan","IfcWindow","IfcSpace","IfcColumn","IfcBuildingElementProxy","IfcRoof")

def from_doc(doc,split):
    counts=doc["entity_counts"];ev={"schema":doc["schema"],"product_counts":counts}
    rows=[]
    for key in sorted(counts):
        for pattern in FORM[split]:
            rows.append((pattern.format(key=key),key))
    for k in [k for k in ABSENT if k not in counts][:5]:
        rows.append((FORM[split][0].format(key=k),UNKNOWN))
    if split=="train":
        rows.extend((("What IFC schema does this model declare?",SCHEMA),("List the product classes.",INVENTORY),("Estimate the wall area.",UNKNOWN)))
    elif split=="dev":
        rows.extend((("What schema version is recorded?",SCHEMA),("Show the declared product types.",INVENTORY),("Report the fire resistance of the wall.",UNKNOWN)))
    else:
        rows.extend((("Give the declared IFC schema identifier.",SCHEMA),("Which product categories appear in the source?",INVENTORY),("Which doors satisfy the fire code?",UNKNOWN)))
    return [{"dataset":doc["dataset_id"],"source_group":group(doc),"source_sha256":doc["sha256"],"question":q,"key":k,"evidence":ev} for q,k in rows]

def synthetic(split,seed,n):
    rows=[]
    for r in synthetic_examples(split,seed,n):
        match=re.search(r"\bIfc[A-Za-z]+\b",r["question"])
        key=UNKNOWN if r["answer"]=="UNKNOWN" else match.group(0)
        rows.append({"dataset":r["dataset_id"],"source_group":r["source_group"],"source_sha256":None,
                     "question":r["question"],"key":key,"evidence":r["evidence"]})
    return rows

def val(row,key):
    if key==UNKNOWN:return "UNKNOWN"
    if key==SCHEMA:return row["evidence"]["schema"]
    if key==INVENTORY:return ", ".join(sorted(row["evidence"]["product_counts"]))
    return str(row["evidence"]["product_counts"][key])

def choices(row,seed):
    rng=random.Random(seed)
    counts=sorted(row["evidence"]["product_counts"])
    keys=counts+[SCHEMA,INVENTORY,UNKNOWN]
    # If the evidence is larger than available single-token labels, retain the
    # requested class when present, and explicit deterministic distractors.
    # Report this limitation: this evaluates choice selection, not retrieval.
    if len(keys)>len(IDS):
        target=row["key"]
        required=[SCHEMA,INVENTORY,UNKNOWN]+([target] if target in counts else [])
        others=[k for k in counts if k not in required]
        keys=required+rng.sample(others,len(IDS)-len(required))
    rng.shuffle(keys)
    return dict(zip(IDS,keys))

def prompt(row,opts):
    lines=[]
    for code,key in opts.items():
        if key==UNKNOWN:desc="Unavailable, unsupported or missing evidence"
        elif key==SCHEMA:desc="Declared IFC schema identifier = "+val(row,key)
        elif key==INVENTORY:desc="List of exact product classes"
        else:desc="Exact occurrence count of "+key+" = "+val(row,key)
        lines.append(code+": "+desc)
    return ("Select the single field that directly answers the question. "
            "Use unavailable if the required information is absent or not a listed exact field. "
            "Return one option letter only. Never estimate values.\n"
            +"Fields:\n"+"\n".join(lines)+"\nQuestion: "+row["question"])

def external_cases():
    import ifcopenshell
    from scripts.verify_public_revit_fixture import FIXTURES,fetch_fixture,REPOSITORY,REVISION as SRC_REV,LICENSE_URL
    rows=[];sources=[]
    with tempfile.TemporaryDirectory(prefix="llm-pointer-external-") as tmp:
        for name,size,digest in FIXTURES:
            if not name.endswith(".ifc"):continue
            model=ifcopenshell.open(str(fetch_fixture(name,size,digest,Path(tmp))))
            doc={"dataset_id":name,"sha256":digest,"schema":str(model.schema),"entity_counts":dict(Counter(e.is_a() for e in model.by_type("IfcProduct")))}
            rows.extend(from_doc(doc,"test"))
            sources.append({"name":name,"source":REPOSITORY,"revision":SRC_REV,"sha256":digest,"license":"MIT","license_url":LICENSE_URL})
    return rows,sources

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);p.add_argument("--steps",type=int,default=256);args=p.parse_args()
    if not 1<=args.steps<=384:raise ValueError("CPU step limit")
    import torch
    from transformers import AutoModelForCausalLM,AutoTokenizer
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from huggingface_hub import snapshot_download
    torch.set_num_threads(2);torch.manual_seed(77);rng=random.Random(77)
    docs=_index();train=[];dev=[];test=[]
    for doc in docs:
        g=group(doc)
        if g=="simple_scene":train.extend(from_doc(doc,"train"))
        elif g in {"column","basin"}:test.extend(from_doc(doc,"test"))
        else:dev.extend(from_doc(doc,"dev"))
    external,sources=external_cases()
    if not all((train,dev,test,external)):raise ValueError("Missing source splits")
    if {r["source_sha256"] for r in train}&{r["source_sha256"] for r in dev+test+external}:raise ValueError("Source leakage")
    train+=synthetic("train",912207,220)
    dev+=synthetic("development",833102,36)
    synthetic_test=synthetic("test",780523,72)
    source=Path(snapshot_download(repo_id=BASE,revision=REVISION,allow_patterns=["config.json","generation_config.json","tokenizer.json","tokenizer_config.json","special_tokens_map.json","vocab.json","merges.txt","model*.safetensors","model.safetensors.index.json"],max_workers=2))
    tokenizer=AutoTokenizer.from_pretrained(source,local_files_only=True,trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(source,local_files_only=True,trust_remote_code=False,use_safetensors=True,torch_dtype=torch.float32)
    tokens={code:tokenizer(code,add_special_tokens=False).input_ids for code in IDS}
    if any(len(v)!=1 for v in tokens.values()) or len({v[0] for v in tokens.values()})!=len(IDS):
        raise ValueError("Option tokens are not distinct single tokens")
    tokens={k:v[0] for k,v in tokens.items()}

    def sample(row,seed):
        opts=choices(row,seed);text=tokenizer.apply_chat_template([{"role":"user","content":prompt(row,opts)}],tokenize=False,add_generation_prompt=True)
        inputs=tokenizer(text,return_tensors="pt",add_special_tokens=False)
        if inputs.input_ids.shape[1]>1536:raise ValueError("Prompt exceeds token budget; no truncation permitted")
        ids=list(opts);target=next(i for i,k in enumerate(ids) if opts[k]==row["key"])
        return inputs,opts,ids,target

    def logits(net,inputs,ids):
        return net(**inputs).logits[0,-1,[tokens[i] for i in ids]]

    def evaluate(net,rows,seed):
        net.eval();res=[]
        for i,row in enumerate(rows):
            inputs,opts,ids,target=sample(row,seed+i)
            with torch.no_grad():
                idx=int(logits(net,inputs,ids).argmax())
            key=opts[ids[idx]]
            res.append({"dataset":row["dataset"],"question":row["question"],"expected_key":row["key"],"selected_key":key,
                        "expected":val(row,row["key"]),"answer":val(row,key),"correct":key==row["key"]})
        known=[r for r in res if r["expected_key"]!=UNKNOWN];missing=[r for r in res if r["expected_key"]==UNKNOWN]
        wrong_accepted=sum(not r["correct"] and r["selected_key"]!=UNKNOWN for r in res)
        return {"count":len(res),"correct":sum(r["correct"] for r in res),"known_count":len(known),
                "known_correct":sum(r["correct"] for r in known),"missing_count":len(missing),"missing_correct":sum(r["correct"] for r in missing),
                "wrong_accepted":wrong_accepted,"results":res}

    baseline={name:evaluate(model,rows,seed) for name,rows,seed in (("heldout",test,100000),("external",external,200000),("synthetic",synthetic_test,300000))}
    model=get_peft_model(model,LoraConfig(r=16,lora_alpha=32,target_modules=["q_proj","k_proj","v_proj","o_proj"],lora_dropout=.05,task_type="CAUSAL_LM"))
    optim=torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),lr=3e-4)
    order=list(range(len(train)));rng.shuffle(order);best=None;history=[]
    for step in range(1,args.steps+1):
        if (step-1)%len(order)==0:rng.shuffle(order)
        row=train[order[(step-1)%len(order)]]
        inputs,opts,ids,target=sample(row,rng.randrange(2**31))
        model.train();optim.zero_grad()
        loss=torch.nn.functional.cross_entropy(logits(model,inputs,ids).unsqueeze(0),torch.tensor([target]))
        if not torch.isfinite(loss):raise ValueError("Nonfinite loss")
        loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.);optim.step()
        if step%64==0 or step==args.steps:
            d=evaluate(model,dev,400000)
            metrics={k:v for k,v in d.items() if k!="results"};metrics["step"]=step;history.append(metrics)
            score=(min(d["known_correct"]/max(1,d["known_count"]),d["missing_correct"]/max(1,d["missing_count"])),d["correct"],-d["wrong_accepted"])
            print("LLM POINTER DEV "+json.dumps(metrics),flush=True)
            if best is None or score>best[0]:
                best=(score,step,{k:v.detach().cpu().clone() for k,v in get_peft_model_state_dict(model).items()})
            if score[0]==1.:break
    set_peft_model_state_dict(model,best[2])
    after={name:evaluate(model,rows,seed) for name,rows,seed in (("heldout",test,100000),("external",external,200000),("synthetic",synthetic_test,300000))}
    args.output_dir.mkdir(parents=True,exist_ok=True)
    model.save_pretrained(args.output_dir/"adapter",safe_serialization=True)
    tokenizer.save_pretrained(args.output_dir/"tokenizer")
    corpus="\n".join(json.dumps(r,sort_keys=True) for r in train)
    report={"base_model":BASE,"revision":REVISION,"training_rows":len(train),"development_rows":len(dev),"selected_step":best[1],
            "checkpoints":history,"source_sha256":hashlib.sha256(corpus.encode()).hexdigest(),"before":baseline,"after":after,
            "external_sources":sources,"scope":"LLM constrained evidence-choice training; selection only, answer copied from source, previously inspected real IFC regression and separate synthetic evidence. Large tables use bounded candidate subsets with target retained. No production approval.",
            "production_approved":False}
    (args.output_dir/"evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    (args.output_dir/"training_manifest.jsonl").write_text(corpus+"\n")
    print("LLM POINTER EVALUATION "+json.dumps({**{k:v for k,v in report.items() if k not in ("before","after","external_sources")},"before":{k:{a:b for a,b in v.items() if a!="results"} for k,v in baseline.items()},"after":{k:{a:b for a,b in v.items() if a!="results"} for k,v in after.items()}}),flush=True)

if __name__=="__main__":main()
