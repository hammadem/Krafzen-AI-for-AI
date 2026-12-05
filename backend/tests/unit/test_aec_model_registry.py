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


def test_training_rounds_preserve_failed_gates_and_real_metrics():
    rounds={r["model"]:r for r in model_registry()["training_rounds"]}
    assert rounds["free_text_numeric_128"]["external"]=={"correct":13,"total":19}
    assert rounds["free_text_curriculum_512"]["external"]=={"correct":12,"total":19}
    assert rounds["free_text_curriculum_512"]["synthetic_missing"]=={"correct":28,"total":32}
    assert rounds["swiss_shape_context_v3"]["accepted_holdout"]=={"correct":1992,"total":2268}
    assert rounds["cad_symbol_cnn_v1"]["holdout"]=={"correct":803,"total":840}
    assert rounds["cad_symbol_cnn_v1"]["gate_met"] is False
    assert all(r["production_approved"] is False for r in rounds.values())
