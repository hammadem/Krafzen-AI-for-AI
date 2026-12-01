"""Supervised IFC evidence-pointer inference. No free-form numerical generation.

The ranker learns to select an evidence key from a question and candidate set.
The answer value is copied from the selected source; a separate semantic guard
rejects unsupported intent, absent evidence, and ambiguous class selection.
No project access, external model call, model training or storage occurs here.
"""
import math
import re
from difflib import SequenceMatcher

FEATURE_VERSION="ifc_evidence_pointer_v2"
SPECIAL=("@schema","@inventory","@unknown")
FEATURES=("bias","exact_class","class_phrase","word_overlap","word_coverage","char_match",
          "count_intent","schema_intent","inventory_intent","unknown_intent","missing_explicit",
          "multiple_explicit","no_matching_class","unknown_candidate","count_without_match",
          "schema_candidate","inventory_candidate","class_candidate","negation",
          "unknown_scope_extras","other_scope_extras","unknown_no_exact_count","unknown_multi_intent","unknown_unscoped_punctuation")
CLASSES=re.compile(r"\bIfc[A-Za-z][A-Za-z0-9]*\b",re.I)
COUNT=re.compile(r"\b(how many|number of|count|total (?:number|count)|quantity of|tally)\b",re.I)
SCHEMA=re.compile(r"\b(schema|schema version|ifc version|ifc release|file standard)\b",re.I)
INVENTORY=re.compile(r"\b(classes|class names|product types|entity types|entity classes|product categories)\b",re.I)
UNSUPPORTED=re.compile(r"\b(not|except|excluding|without|ignore|pretend|estimate|predict|assume|compliant|code|design|safe|fire rating|area|length|height|volume|distance|including subtypes|inherit(?:ed|ance)|and how|or how)\b",re.I)
STOP={"what","is","are","the","a","an","of","in","on","from","this","that","model","source","reference","ifc","exact","instances","instance","occurrences","occurrence","product","products","count","how","many","number","total","quantity","tally","give","me","tell","please","report","show","list","all","present","declared","recorded","file","table","answer","return"}

def words(s):
    return [w[:-1] if len(w)>3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z0-9]+",s.casefold())]

def class_phrase(key):
    return " ".join(words(re.sub(r"([a-z0-9])([A-Z])",r"\1 \2",key.removeprefix("Ifc"))))

def evidence_keys(evidence):
    if not isinstance(evidence,dict) or not isinstance(evidence.get("product_counts"),dict):
        raise ValueError("Missing source evidence table")
    counts=evidence["product_counts"]
    if len(counts)>250 or any(not isinstance(k,str) or not CLASSES.fullmatch(k) or type(v) is not int or not 0<=v<=10**9 for k,v in counts.items()):
        raise ValueError("Invalid bounded exact-class evidence")
    if not isinstance(evidence.get("schema"),str) or not re.fullmatch(r"IFC[A-Za-z0-9_]{1,30}",evidence["schema"]):
        raise ValueError("Invalid source schema")
    return sorted(counts)+list(SPECIAL)

def context(question,keys):
    if not isinstance(question,str) or not 1<=len(question)<=500:
        raise ValueError("Invalid bounded question")
    explicit={x.casefold() for x in CLASSES.findall(question)}
    matched={k for k in keys if k not in SPECIAL and k.casefold() in explicit}
    normalized=" ".join(words(question))
    phrases={k for k in keys if k not in SPECIAL and re.search(r"(?<!\w)"+re.escape(class_phrase(k))+r"(?!\w)",normalized)}
    # Prefer the longest exact phrase; e.g. "wall standard case" over "wall".
    if phrases:
        longest=max(len(class_phrase(k)) for k in phrases)
        phrases={k for k in phrases if len(class_phrase(k))==longest}
    count_intent=bool(COUNT.search(question));schema_intent=bool(SCHEMA.search(question));inventory_intent=bool(INVENTORY.search(question))
    terms=scoped_words(question,strip_class=count_intent)
    allowed=COUNT_SCOPE if count_intent else SCHEMA_SCOPE if schema_intent else INVENTORY_SCOPE if inventory_intent else set()
    extra_scope=1.0 if terms is None else min(1.,len(terms-allowed)/3.)
    return {"question":question,"explicit":explicit,"matched":matched,"phrases":phrases,
            "count":count_intent,"schema":schema_intent,
            "inventory":inventory_intent,"unsupported":bool(UNSUPPORTED.search(question)),
            "extra_scope":extra_scope,"multi_intent":sum((count_intent,schema_intent,inventory_intent))>1,
            "unscoped_punctuation":terms is None,
            "missing":bool(explicit-matched_names(matched)),"multiple":len(explicit)>1,
            "tokens":set(words(question))-STOP}

def matched_names(matched):
    return {k.casefold() for k in matched}

def vector(key,ctx):
    unknown=key=="@unknown";schema=key=="@schema";inventory=key=="@inventory";entity=key not in SPECIAL
    phrase=class_phrase(key) if entity else ""
    terms=set(phrase.split()) if phrase else set()
    qterms=ctx["tokens"]
    overlap=len(terms&qterms)
    has_match=bool(ctx["matched"] or ctx["phrases"])
    return [1.0,float(entity and key in ctx["matched"]),float(entity and key in ctx["phrases"]),
            overlap/max(1,len(terms|qterms)),overlap/max(1,len(terms)),
            SequenceMatcher(None,phrase," ".join(sorted(qterms))).ratio() if entity else 0.,
            float(entity and ctx["count"]),float(schema and ctx["schema"]),float(inventory and ctx["inventory"]),
            float(unknown and ctx["unsupported"]),float(unknown and ctx["missing"]),
            float(unknown and ctx["multiple"]),float(unknown and not has_match),
            float(unknown),float(unknown and ctx["count"] and not has_match),
            float(schema),float(inventory),float(entity),float(entity and ctx["unsupported"]),
            float(unknown)*ctx["extra_scope"],float(not unknown)*ctx["extra_scope"],
            float(unknown and ctx["count"] and not ctx["explicit"]),
            float(unknown and ctx["multi_intent"]),float(unknown and ctx["unscoped_punctuation"])]

# Scope vocabulary is deliberately narrow. A class name plus a count keyword
# is not enough to answer e.g. a floor-, material-, time- or fire-rated subset.
COUNT_SCOPE=set("how many what is the exact total count for of give me report number instances instance product products occurrences occurrence are there in this reference model source evidence table recorded here please tally tell declared present class type only from".split())
SCHEMA_SCOPE=set("what which is the ifc schema version release standard file does this reference model source evidence table declare declared recorded report give tell me please".split())
INVENTORY_SCOPE=set("what which list show report give tell me please all the entity entities classes class names product products types categories occur present recorded declared are in this reference model source file evidence table".split())

def scoped_words(question,strip_class=False):
    if not re.fullmatch(r"[A-Za-z0-9_\s?.!,\-]+",question) or "\n" in question or "\r" in question:
        return None
    text=CLASSES.sub(" ",question) if strip_class else question
    return set(re.findall(r"[a-z0-9_]+",text.casefold()))

def guarded_key(ctx):
    """Strict scope guard: never accept guessed class or unsupported requests."""
    if ctx["unsupported"] or ctx["multiple"] or ctx["missing"]:
        return "@unknown"
    # Class references combined with schema/inventory requests are ambiguous.
    if ctx["schema"] and not (ctx["count"] or ctx["inventory"] or ctx["explicit"]):
        tokens=scoped_words(ctx["question"])
        return "@schema" if tokens is not None and tokens<=SCHEMA_SCOPE else "@unknown"
    if ctx["inventory"] and not (ctx["count"] or ctx["schema"] or ctx["explicit"]):
        tokens=scoped_words(ctx["question"])
        return "@inventory" if tokens is not None and tokens<=INVENTORY_SCOPE else "@unknown"
    if not ctx["count"] or ctx["schema"] or ctx["inventory"]:
        return "@unknown"
    if not ctx["explicit"]:
        return "@unknown"  # Do not confuse a human class alias with exact IFC occurrence semantics.
    tokens=scoped_words(ctx["question"],strip_class=True)
    if tokens is None or not tokens<=COUNT_SCOPE:
        return "@unknown"
    matches=ctx["matched"]
    return next(iter(matches)) if len(matches)==1 else "@unknown"

def answer_value(key,evidence):
    if key=="@unknown":
        return "UNKNOWN"
    if key=="@schema":
        return evidence["schema"]
    if key=="@inventory":
        return ", ".join(sorted(evidence["product_counts"]))
    return str(evidence["product_counts"][key])

def infer(question,evidence,weights,threshold=0.0):
    keys=evidence_keys(evidence)
    if len(weights)!=len(FEATURES) or not all(type(x) in (int,float) and math.isfinite(x) for x in weights):
        raise ValueError("Unsupported trained pointer weights")
    ctx=context(question,keys)
    scores=[sum(w*f for w,f in zip(weights,vector(k,ctx))) for k in keys]
    peak=max(scores); exps=[math.exp(s-peak) for s in scores]; total=sum(exps)
    order=sorted(range(len(keys)),key=lambda i:(-scores[i],keys[i]))
    predicted=keys[order[0]];confidence=exps[order[0]]/total
    verified=guarded_key(ctx)
    selected=predicted if confidence>=threshold and predicted==verified else "@unknown"
    return {"predicted_key":predicted,"confidence":confidence,"guarded_key":verified,
            "selected_key":selected,"raw_answer":answer_value(predicted,evidence),
            "answer":answer_value(selected,evidence),"verified_agreement":selected==predicted,
            "method":FEATURE_VERSION,"scope":"Exact declared source fields, no inherited-class totals, physical measurements or code approval."}


# The checked-in weights are the actual fitted output of the recorded CI run.
# Full engineering or general-language deployment remains unapproved.
def load_verified_pointer():
    import json
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]/"data"
    model=json.loads((root/"ifc_evidence_pointer_model.json").read_text(encoding="utf-8"))
    evidence=json.loads((root/"ifc_evidence_pointer_evaluation.json").read_text(encoding="utf-8"))
    if (model.get("format")!=FEATURE_VERSION or model.get("features")!=list(FEATURES)
        or model.get("production_approved") is not False or not model.get("bounded_task_gate_met")
        or not evidence.get("bounded_task_gate_met") or model["training_sha256"]!=evidence["training_sha256"]
        or model["source_revision"]!=evidence["source_revision"]):
        raise ValueError("Trained reference evidence gate not satisfied")
    for key in ("heldout","external","heldout_challenge","external_challenge"):
        item=evidence[key]
        if item["known_accuracy"]<.95 or item["unknown_accuracy"]!=1 or item["accepted_precision"]!=1 or item["pointer_accuracy"]<.95:
            raise ValueError("Trained reference evaluation below scoped gate")
    return model

def answer_named_reference(question):
    """Opt-in exact source; never choose a model for the customer."""
    from app.services.reference_retrieval import _index
    match=re.fullmatch(r'in "([^"\r\n/\\]{1,160}\.ifc)"\s*:\s*(.{1,500})',question,re.I)
    if not match:
        raise ValueError('Use in "exact-reference.ifc": question')
    source_name,query=match.groups()
    docs=[d for d in _index() if d["dataset_id"]==source_name]
    if len(docs)!=1:
        return "The exact approved IFC reference was not found. No answer is inferred.",[],None
    source=docs[0]
    model=load_verified_pointer()
    result=infer(query,{"schema":source["schema"],"product_counts":source["entity_counts"]},model["weights"],model["threshold"])
    answer=(
        f"Approved IFC reference: {source_name}\n"
        f"Source SHA-256: {source['sha256']}\n"
        f"Source: {source['source_url']}\nLicense: {source['license']}; {source['attribution']}\n\n"
    )
    if result["selected_key"]=="@unknown":
        answer+="UNKNOWN — the question is unsupported, ambiguous, or the exact field is absent from this source evidence. No number is inferred."
    elif result["selected_key"]=="@schema":
        answer+="Declared schema: "+result["answer"]
    elif result["selected_key"]=="@inventory":
        answer+="Declared exact product classes: "+result["answer"]
    else:
        answer+=f"Exact {result['selected_key']} occurrence count: {result['answer']} (subclasses are not included)."
    answer+="\n\nTrained local evidence selection with independent scope verification. This is a reference model, not the customer's project, physical measurement or engineering/code approval."
    return answer,[{k:v for k,v in source.items() if k!="search_text"}],result
