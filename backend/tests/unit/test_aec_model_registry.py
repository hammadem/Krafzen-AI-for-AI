from app.services.aec_model_registry import model_registry

def test_registry_matches_real_artifacts():
    r=model_registry()
    assert r["reference_count"]==len(r["references"])>=13
    models={m["mode"]:m for m in r["models"]}
    pointer=models["server_source_grounded_readonly"]
    assert pointer["runtime_available"] is True and pointer["training_count"]==579
    assert pointer["correct"]==pointer["evaluation_count"]==378
    assert models["server_advisory"]["correct"]==31
    assert models["browser_advisory"]["correct"]==206
    symbol=models["browser_advisory"]
    assert symbol["accepted_count"]==182 and symbol["accepted_correct"]==182
    assert sum(x["total"] for x in symbol["class_results"])==240
    assert sum(x["correct"] for x in symbol["class_results"])==206
    assert next(x for x in symbol["class_results"] if x["label"]=="annotation_arrow")=={"label":"annotation_arrow","correct":8,"total":40}
    assert models["offline_experiment"]["runtime_available"] is False
    assert models["offline_experiment"]["correct"]==8
    assert models["offline_experiment"]["optimizer_steps"]==128
    assert models["offline_experiment"]["independent_evaluation"]["correct"]==10
    assert models["offline_experiment"]["independent_evaluation"]["total"]==19
    assert any(s["name"]=="CubiCasa5K" and s["training_use"]=="excluded" for s in r["datasets"])
    assert models["offline_geometry_experiment"]["runtime_available"] is False
    assert models["offline_geometry_experiment"]["evaluation_count"]==8140
    assert models["offline_geometry_experiment"]["correct"]==5954
    independent=models["offline_geometry_experiment"]["independent_evaluation"]
    assert independent["correct"]==63 and independent["total"]==69
    assert sum(c["total"] for c in independent["class_results"])==69
    assert sum(c["correct"] for c in independent["class_results"])==63
    assert models["offline_geometry_experiment"]["selected_candidate"]=="baseline_rf"
