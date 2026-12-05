import pytest
from app.services.multidiscipline_rules import RULES,evaluate_multidiscipline
CTX={"state":"QA","municipality":"Test","project_address":"100 Test Road","occupancy":"B","building_type":"office","adoption_reference":"test ordinance","reviewer_name":"test reviewer","reviewer_credential":"test fixture","local_amendments_reviewed_no_conflict":True}
def check(rule,value,extra=None,**changes):
    entry={"rule_id":rule["rule_id"],"adopted_edition":rule["edition"],"element_reference":"Sheet A1 / test", "applicability_confirmed":True,"measured":value,"extra_value":extra,**changes}
    return evaluate_multidiscipline(context=CTX,entries=[entry],source_file_id="file",source_version=2)

@pytest.mark.parametrize("rule",RULES,ids=lambda r:r["rule_id"])
def test_all_catalog_boundaries(rule):
    extra=40 if rule["code_family"]=="NEC" else 100 if rule["code_family"]=="ASCE 7" else None
    threshold=40 if rule["code_family"]=="NEC" else 140 if rule["code_family"]=="ASCE 7" else rule["threshold"]
    assert check(rule,threshold,extra)["counts"]["pass"]==1
    bad=threshold-0.01 if rule["direction"]=="min" else threshold+0.01
    report=check(rule,bad,extra)
    assert report["counts"]["fail"]==1
    assert report["complete_code_compliance_determined"] is False
    assert report["rule_results"][0]["evidence"]["source_file_version"]==2
    assert check(rule,threshold,extra,adopted_edition="other")["counts"]["unknown"]==1
    assert check(rule,threshold,extra,applicability_confirmed=False)["counts"]["unknown"]==1

def test_pdf_integration_and_missing_evidence():
    from app.services.compliance_pdf_service import build_compliance_pdf
    rule=RULES[0]
    report=check(rule,30)
    assert build_compliance_pdf({"id":"assessment","project_id":"project","source_file_id":"file","jurisdiction":CTX,"measurements":{},"result":report}).startswith(b"%PDF-")
    r=evaluate_multidiscipline(context=CTX,entries=[{"rule_id":rule["rule_id"],"measured":30,"adopted_edition":"2010","element_reference":"A1","applicability_confirmed":True}],source_file_id=None,source_version=None)
    assert r["counts"]["unknown"]==1


@pytest.mark.parametrize("rule_id,valid,invalid",[
    ("ADA-304.3.1-diameter",60,59.99),
    ("ADA-403.3-running-slope",0,5.01),
    ("ADA-403.3-cross-slope",100/48,2.1),
])
def test_reconciled_ada_rules_keep_scope_and_limits(rule_id,valid,invalid):
    rule=next(r for r in RULES if r["rule_id"]==rule_id)
    result=check(rule,valid)["rule_results"][0]
    assert result["result"]=="pass"
    assert result["evidence"]["independently_verified"] is False
    assert result["source_url"]=="https://www.access-board.gov/ada/"
    assert check(rule,invalid)["counts"]["fail"]==1
    assert check(rule,valid,element_reference="")["counts"]["unknown"]==1
    assert check(rule,None)["counts"]["unknown"]==1


@pytest.mark.parametrize("rule_id,chapter,threshold",[
    ("ADA-502.2-car-width",5,96),
    ("ADA-502.2-van-width",5,132),
    ("ADA-502.2-van-alternate-aisle",5,96),
    ("ADA-504.2-tread",5,11),
    ("ADA-505.5-clearance",5,1.5),
    ("ADA-604.2-centerline-min",6,16),
    ("ADA-604.2-centerline-max",6,18),
    ("ADA-606.3-height",6,34),
    ("ADA-703.4.1-high",7,60),
])
def test_expanded_accessibility_catalog_has_official_section_provenance(rule_id,chapter,threshold):
    rule=next(r for r in RULES if r["rule_id"]==rule_id)
    result=check(rule,threshold)
    item=result["rule_results"][0]
    assert item["result"]=="pass"
    assert item["source_url"]==f"https://www.access-board.gov/ada/chapter/ch0{chapter}/"
    assert item["supporting_reference_url"]==item["source_url"]
    assert item["threshold"]==threshold
    assert item["evidence"]["independently_verified"] is False
    assert result["overall_status"]=="pending_qualified_review"
    assert result["complete_code_compliance_determined"] is False
    assert check(rule,threshold,applicability_confirmed=False)["counts"]["unknown"]==1
    assert check(rule,None)["counts"]["unknown"]==1


def test_catalog_identifiers_unique():
    assert len({r["rule_id"] for r in RULES})==len(RULES)


@pytest.mark.parametrize("rule_id,threshold,chapter", [["ADA-302.2-carpet-pile",0.5,3],["ADA-302.3-opening",0.5,3],["ADA-307.2-projection",4,3],["ADA-307.3-overhang",12,3],["ADA-403.5.1-width",36,4],["ADA-406.2-counter-slope",5,4],["ADA-406.3-flare",10,4],["ADA-406.4-top-length",36,4],["ADA-503.2-pullup-width",96,5],["ADA-503.2-pullup-length",20,5],["ADA-503.3.1-aisle",60,5],["ADA-602.5-support",15,6],["ADA-602.5-front",5,6],["ADA-602.6-water-height",4,6],["ADA-604.5.1-side-length",42,6],["ADA-604.5.1-side-start",12,6],["ADA-604.5.1-side-end",54,6],["ADA-604.5.2-rear-length",36,6],["ADA-605.2-urinal-rim",17,6],["ADA-605.2-urinal-depth",13.5,6],["ADA-608.2.2-rollin-width",30,6],["ADA-608.2.2-rollin-depth",60,6],["ADA-608.2.2-rollin-entry",60,6],["ADA-608.7-rollin-threshold",0.5,6],["ADA-609.2.1-grab-min",1.25,6],["ADA-609.2.1-grab-max",2,6],["ADA-609.4-grab-min",33,6],["ADA-609.4-grab-max",36,6],["ADA-703.2.1-raised-depth",0.03125,7],["ADA-703.2.5-height-min",0.625,7],["ADA-703.2.5-height-max",2,7]])
def test_added_accessibility_rule_provenance_and_abstention(rule_id,threshold,chapter):
    rule=next(r for r in RULES if r["rule_id"]==rule_id)
    assert rule["threshold"]==threshold
    finding=check(rule,threshold)["rule_results"][0]
    assert finding["result"]=="pass"
    assert finding["source_url"]==f"https://www.access-board.gov/ada/chapter/ch0{chapter}/"
    assert finding["evidence"]["independently_verified"] is False
    assert check(rule,threshold,applicability_confirmed=False)["counts"]["unknown"]==1
    assert check(rule,None)["counts"]["unknown"]==1


@pytest.mark.parametrize("rule_id,edition,threshold",[["IBC-2024-1011.5.2-riser-min","2024",4],["IBC-2024-1011.5.2-riser-max","2024",7],["IBC-2024-1011.5.2-tread","2024",11],["IBC-2024-1011.5.4-riser-variation","2024",0.375],["IBC-2024-1011.5.4-tread-variation","2024",0.375],["IBC-2024-1011.5.5-nosing-min","2024",0.0625],["IBC-2024-1011.5.5-nosing-max","2024",0.5625],["IBC-2024-1011.5.5.1-projection","2024",1.25],["IBC-2024-1011.8-rise","2024",12],["IBC-2024-1014.2-handrail-min","2024",34],["IBC-2024-1014.2-handrail-max","2024",38],["IBC-2024-1014.4.1-round-min","2024",1.25],["IBC-2024-1014.4.1-round-max","2024",2],["IBC-2024-1015.3-guard","2024",42],["NFPA10-2026-A-travel","2026",75],["NFPA10-2026-D-travel","2026",75],["NFPA10-2026-K-travel","2026",30],["NFPA10-2026-B-30","2026",30],["NFPA10-2026-B-50","2026",50]])
def test_expanded_egress_and_extinguisher_rules(rule_id,edition,threshold):
    rule=next(r for r in RULES if r["rule_id"]==rule_id)
    assert rule["edition"]==edition and rule["threshold"]==threshold
    finding=check(rule,threshold)["rule_results"][0]
    assert finding["result"]=="pass" and finding["evidence"]["independently_verified"] is False
    assert check(rule,threshold,adopted_edition="unverified")["counts"]["unknown"]==1
    assert check(rule,None)["counts"]["unknown"]==1
    assert check(rule,threshold,applicability_confirmed=False)["counts"]["unknown"]==1


@pytest.mark.parametrize("rule_id,threshold,direction,chapter,section,unit",[["ADA-603.3-mirror-over-counter",40,"max",6,"603.3","in"],["ADA-603.3-mirror-other",35,"max",6,"603.3","in"],["ADA-603.4-shelf-low",40,"min",6,"603.4","in"],["ADA-603.4-shelf-high",48,"max",6,"603.4","in"],["ADA-606.4-metering-time",10,"min",6,"606.4","s"],["ADA-607.2-clear-width",30,"min",6,"607.2","in"],["ADA-607.2-permanent-seat-extension",12,"min",6,"607.2","in"],["ADA-608.5.1-control-low",38,"min",6,"608.5.1","in"],["ADA-608.5.1-control-high",48,"max",6,"608.5.1","in"],["ADA-608.5.1-control-offset",15,"max",6,"608.5.1","in"],["ADA-902.3-height-low",28,"min",9,"902.3","in"],["ADA-902.3-height-high",34,"max",9,"902.3","in"],["ADA-904.4.1-parallel-length",36,"min",9,"904.4.1","in"],["ADA-904.4.1-parallel-height",36,"max",9,"904.4.1","in"],["ADA-904.4.2-forward-length",30,"min",9,"904.4.2","in"],["ADA-904.4.2-forward-height",36,"max",9,"904.4.2","in"]])
def test_bathing_and_counter_scope(rule_id,threshold,direction,chapter,section,unit):
    rule=next(r for r in RULES if r["rule_id"]==rule_id)
    assert (rule["edition"],rule["section_reference"],rule["unit"])==("2010",section,unit)
    assert rule["source_url"]==f"https://www.access-board.gov/ada/chapter/ch0{chapter}/"
    assert check(rule,threshold)["counts"]["pass"]==1
    invalid=threshold-0.01 if direction=="min" else threshold+0.01
    assert check(rule,invalid)["counts"]["fail"]==1
    assert check(rule,None)["counts"]["unknown"]==1
    assert check(rule,threshold,adopted_edition="unknown")["counts"]["unknown"]==1
    assert check(rule,threshold,applicability_confirmed=False)["counts"]["unknown"]==1
    assert check(rule,threshold,element_reference=" ")["counts"]["unknown"]==1
    assert check(rule,threshold)["complete_code_compliance_determined"] is False
