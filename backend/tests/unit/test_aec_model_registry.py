from app.services.aec_model_registry import model_registry

def test_registry_matches_real_artifacts():
    r=model_registry()
    assert r["reference_count"]==len(r["references"])>=13
    models={m["mode"]:m for m in r["models"]}
    assert models["server_advisory"]["correct"]==31
    assert models["browser_advisory"]["correct"]==206
    symbol=models["browser_advisory"]
    assert symbol["accepted_count"]==182 and symbol["accepted_correct"]==182
    assert sum(x["total"] for x in symbol["class_results"])==240
    assert sum(x["correct"] for x in symbol["class_results"])==206
    assert next(x for x in symbol["class_results"] if x["label"]=="annotation_arrow")=={"label":"annotation_arrow","correct":8,"total":40}
    assert models["offline_experiment"]["runtime_available"] is False
    assert models["offline_experiment"]["correct"]==6
    assert any(s["name"]=="CubiCasa5K" and s["training_use"]=="excluded" for s in r["datasets"])
    assert models["offline_geometry_experiment"]["runtime_available"] is False
    assert models["offline_geometry_experiment"]["evaluation_count"]==8140
    assert models["offline_geometry_experiment"]["correct"]==5954
