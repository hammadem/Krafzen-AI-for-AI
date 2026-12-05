"""Read-only professional verification evidence. Never self-certifies or promotes.
Release authority remains external and must independently authenticate reviewer
credentials and evaluate the exact artifacts. A completed form alone is not approval.
"""
import json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/"data"

def wilson_lower(correct,total,z=1.96):
    if type(correct) is not int or type(total) is not int or not 0<=correct<=total or total<=0:
        raise ValueError("Invalid counts")
    p=correct/total
    return (p+z*z/(2*total)-z*math.sqrt(p*(1-p)/total+z*z/(4*total*total)))/(1+z*z/total)

def evaluate_external_counts(total,accepted,correct,critical_false_accepts,policy):
    """Count-based proposed gate, not approval. Always requires human review."""
    if any(type(x) is not int for x in (total,accepted,correct,critical_false_accepts)) or not 0<=critical_false_accepts<=accepted-correct or not 0<=correct<=accepted<=total or total<=0:
        raise ValueError("Invalid independent score counts")
    return {"sufficient_cases":total>=policy["minimum_external_case_count_per_task"],
            "precision_met":accepted>0 and correct/accepted>=policy["minimum_external_accepted_precision"],
            "coverage_met":accepted/total>=policy["minimum_coverage"],
            "confidence_bound_met":accepted>0 and wilson_lower(correct,accepted)>=policy["minimum_wilson_lower_bound"],
            "critical_false_accepts_met":critical_false_accepts<=policy["critical_false_accepts_allowed"],
            "professional_verification":False,"production_approved":False}

def release_readiness():
    data=json.loads((ROOT/"aec_release_readiness.json").read_text())
    # This release has no verified professional sign-off mechanism or receipts.
    # Editing a static JSON flag must never imply a licensed professional review.
    data["status"]="blocked"
    data["comprehensive_accuracy_established"]=False
    data["professional_verification"]="not_completed"
    return data
