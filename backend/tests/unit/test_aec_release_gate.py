from app.services.aec_release_gate import evaluate_external_counts,release_readiness

def test_release_is_not_professionally_verified():
    r=release_readiness()
    assert r["status"]=="blocked"
    assert not r["comprehensive_accuracy_established"]
    assert r["professional_verification"]=="not_completed"
    assert r["review_receipts"]==[]

def test_perfect_tiny_test_not_enough():
    p=release_readiness()["proposed_acceptance_policy"]
    r=evaluate_external_counts(10,10,10,0,p)
    assert not r["sufficient_cases"] and not r["confidence_bound_met"]
    assert not r["production_approved"]

def test_abstain_all_not_accepted():
    p=release_readiness()["proposed_acceptance_policy"]
    r=evaluate_external_counts(400,0,0,0,p)
    assert not r["coverage_met"] and not r["precision_met"]
    assert not r["professional_verification"]

def test_numerical_success_not_professional_approval():
    p=release_readiness()["proposed_acceptance_policy"]
    r=evaluate_external_counts(400,400,400,0,p)
    assert all(r[k] for k in ("sufficient_cases","precision_met","coverage_met","confidence_bound_met","critical_false_accepts_met"))
    assert not r["production_approved"] and not r["professional_verification"]
