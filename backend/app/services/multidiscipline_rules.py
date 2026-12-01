"""Limited, source-referenced checks; not a full code or structural review."""
from datetime import UTC, datetime
from decimal import Decimal
from math import isfinite

SOURCES = {
    "ADA": "https://www.access-board.gov/ada/",
    "IBC": "https://codes.iccsafe.org/content/IBC2024V2.0/chapter-10-means-of-egress",
    "NFPA 10": "https://www.nfpa.org/news-blogs-and-articles/blogs/2021/04/30/extinguisher-placement-guide",
    "IRC": "https://codes.iccsafe.org/content/IRC2021P1/chapter-3-building-planning",
    "NEC": "https://www.nfpa.org/news-blogs-and-articles/blogs/2022/12/21/electrical-room-basics-part-2",
    "IPC": "https://codes.iccsafe.org/content/IPC2024P1/chapter-4-fixtures-faucets-and-fixture-fittings",
    "IMC": "https://codes.iccsafe.org/content/IMC2021P1/chapter-3-general-regulations",
    "IECC": "https://codes.iccsafe.org/content/IECC2015/chapter-4-re-residential-energy-efficiency",
    "ASCE 7": "https://www.asce.org/publications-and-news/codes-and-standards/asce-sei-7-22/",
}
# Each entry is a narrowly scoped numerical comparison. The reviewer must
# identify the exact element, verify the edition and exclude exceptions.
def rule(id, family, edition, section, title, category, unit, direction, threshold, applicability, extra=None, source_url=None):
    return {"rule_id":id,"code_family":family,"edition":edition,"section_reference":section,
            "title":title,"category":category,"unit":unit,"direction":direction,
            "threshold":threshold,"applicability":applicability,"source_url":source_url or SOURCES[family],
            "extra_input":extra}

RULES = [
    rule("ADA-304.3.1-diameter","ADA","2010","304.3.1","Circular turning space diameter","accessibility","in","min",60,"Circular turning-space option only; T-shaped alternative, permitted knee/toe clearances, floor slope, level changes and other conditions independently reviewed."),
    rule("ADA-403.3-running-slope","ADA","2010","403.3","Accessible walking surface running slope","accessibility","%","max",5,"Ordinary accessible walking surface, not a ramp or curb ramp; measured absolute rise divided by horizontal run times 100. All other route conditions reviewed separately."),
    rule("ADA-403.3-cross-slope","ADA","2010","403.3","Accessible walking surface cross slope","accessibility","%","max",100/48,"Ordinary accessible walking surface; measured absolute transverse rise divided by horizontal run times 100. The maximum ratio is 1:48, not a rounded 2.1 percent. Other route conditions reviewed separately."),
    rule("ADA-305.3-width","ADA","2010","305.3","Clear floor space width","accessibility","in","min",30,"Required unobstructed rectangular clear floor space; approach/orientation, alcove and additional requirements verified separately."),
    rule("ADA-305.3-length","ADA","2010","305.3","Clear floor space length","accessibility","in","min",48,"Required unobstructed rectangular clear floor space; approach/orientation and alcove requirements verified separately."),
    rule("ADA-308.2.1-low","ADA","2010","308.2.1","Lowest unobstructed adult forward reach","accessibility","in","min",15,"Adult forward reach, unobstructed; no special exception or alternative reach condition."),
    rule("ADA-308.2.1-high","ADA","2010","308.2.1","Highest unobstructed adult forward reach","accessibility","in","max",48,"Adult forward reach, unobstructed; no special exception or alternative reach condition."),
    rule("ADA-404.2.5-threshold-height","ADA","2010","404.2.5","Ordinary new door threshold height","accessibility","in","max",0.5,"New accessible doorway; no existing or altered threshold exception. Changes in level and bevel verified separately."),
    rule("ADA-405.7.3-landing-length","ADA","2010","405.7.3","Ramp landing clear length","accessibility","in","min",60,"Required ramp landing, clear length along run; all widths, direction changes, slopes and door maneuvering separately reviewed."),
    rule("ADA-405.7.4-turn-width","ADA","2010","405.7.4","Direction-changing ramp landing clear width","accessibility","in","min",60,"Ramp changes direction between runs; measure clear width, independent length and other criteria separately."),
    rule("ADA-405.7.4-turn-length","ADA","2010","405.7.4","Direction-changing ramp landing clear length","accessibility","in","min",60,"Ramp changes direction between runs; measure clear length, independent width and other criteria separately."),
    rule("ADA-407.2.1.2-button-size","ADA","2010","407.2.1.2","New elevator call button smallest dimension","accessibility","in","min",0.75,"New covered passenger elevator call button; existing elevator exception excluded; controls and placement separately reviewed."),
    rule("ADA-502.2-car-width","ADA","2010","502.2","Accessible car space width","parking","in","min",96,"Required accessible car space; parking-space length, access aisle, markings, slope, route and scoping evaluated separately.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.2-van-width","ADA","2010","502.2","Van space width — standard option","parking","in","min",132,"Van space uses the 132-inch space and 60-inch aisle option; do not apply to the alternate configuration.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.2-van-alternate-width","ADA","2010","502.2 exception","Van space width — alternate option","parking","in","min",96,"Only the alternate van configuration with a verified minimum 96-inch aisle; other provisions reviewed.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.2-van-alternate-aisle","ADA","2010","502.2 exception","Alternate van access aisle width","parking","in","min",96,"Only the alternate van space configuration; space width and other provisions independently confirmed.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.3.1-aisle-width","ADA","2010","502.3.1","Ordinary parking access aisle width","parking","in","min",60,"Accessible car or standard-width van parking configuration; not the alternate narrow-van configuration.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.5-van-height","ADA","2010","502.5","Van parking and access route vertical clearance","parking","in","min",98,"Minimum actual overhead clearance across the required van space, aisle and vehicular route; route verified separately.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-502.6-sign-height","ADA","2010","502.6","Parking identification sign lower edge","parking","in","min",60,"Required parking identification sign, measured to bottom above finished surface; applicable sign exception excluded.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-504.2-riser-min","ADA","2010","504.2","Stair riser height minimum","stairs","in","min",4,"A covered stair riser; all risers must be individually assessed, and uniformity and other stair provisions reviewed.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-504.2-riser-max","ADA","2010","504.2","Stair riser height maximum","stairs","in","max",7,"A covered stair riser; uniformity and other stair provisions are independent checks.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-504.2-tread","ADA","2010","504.2","Stair tread depth","stairs","in","min",11,"Covered stair tread with measurement method verified; uniformity, nosing, slope and other provisions separately evaluated.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-505.4-height-min","ADA","2010","505.4","Adult handrail height minimum","handrails","in","min",34,"Covered adult handrail measured vertically to top of gripping surface from applicable walking surface or nosing; child-specific provisions separate.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-505.4-height-max","ADA","2010","505.4","Adult handrail height maximum","handrails","in","max",38,"Covered adult handrail; measurement reference and other handrail provisions separately confirmed.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-505.5-clearance","ADA","2010","505.5","Handrail clearance to adjacent surface","handrails","in","min",1.5,"Covered handrail, clear gap to adjacent surface; gripping surface and obstruction conditions independently reviewed.",source_url="https://www.access-board.gov/ada/chapter/ch05/"),
    rule("ADA-604.2-centerline-min","ADA","2010","604.2","Adult wheelchair WC centerline minimum offset","toilets","in","min",16,"Adult wheelchair-accessible water closet; exclude ambulatory and children's configurations.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-604.2-centerline-max","ADA","2010","604.2","Adult wheelchair WC centerline maximum offset","toilets","in","max",18,"Adult wheelchair-accessible water closet; exclude ambulatory and children's configurations.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-604.3.1-width","ADA","2010","604.3.1","Water closet clearance width","toilets","in","min",60,"Ordinary covered wheelchair WC clearance measured perpendicular to side wall; compartment and residential exceptions reviewed separately.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-604.3.1-depth","ADA","2010","604.3.1","Water closet clearance depth","toilets","in","min",56,"Ordinary covered wheelchair WC clearance measured perpendicular to rear wall; additional compartment/fixture conditions separately reviewed.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-604.4-seat-min","ADA","2010","604.4","Adult accessible toilet seat height minimum","toilets","in","min",17,"Ordinary covered adult accessible toilet; exclude private-office, residential and children's exceptions.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-604.4-seat-max","ADA","2010","604.4","Adult accessible toilet seat height maximum","toilets","in","max",19,"Ordinary covered adult accessible toilet; exclude private-office, residential and children's exceptions.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-606.3-height","ADA","2010","606.3","Accessible lavatory or sink height","toilets","in","max",34,"Measure higher of front rim or counter surface; exclude applicable private-office and adjustable residential exceptions; knee clearance separate.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-602.4-spout-height","ADA","2010","602.4","Lower accessible drinking fountain spout height","drinking_fountains","in","max",36,"Lower wheelchair-accessible drinking fountain; standing-person fountain requirements and clearances separate.",source_url="https://www.access-board.gov/ada/chapter/ch06/"),
    rule("ADA-703.4.1-low","ADA","2010","703.4.1","Lowest tactile character baseline","signage","in","min",48,"Covered tactile sign, not elevator car controls; measure baseline of lowest tactile character above finished surface.",source_url="https://www.access-board.gov/ada/chapter/ch07/"),
    rule("ADA-703.4.1-high","ADA","2010","703.4.1","Highest tactile character baseline","signage","in","max",60,"Covered tactile sign, not elevator car controls; measure baseline of highest tactile character above finished surface.",source_url="https://www.access-board.gov/ada/chapter/ch07/"),
    rule("IBC-1010.1.1-width","IBC","2024","1010.1.1","Ordinary required egress door clear opening","exit_access","in","min",32,"Ordinary egress door, measured clear opening; excludes special occupancy, bed movement, exceptions and other width/capacity requirements."),
    rule("NFPA10-6.2.1.1-travel","NFPA 10","2022","Table 6.2.1.1","Maximum actual travel to Class A extinguisher","fire_extinguishers","ft","max",75,"Class A hazard; applicable rating, coverage area, floor layout and exceptions independently reviewed; measure along actual path, not straight-line radius."),
    rule("IRC-R304.1-area","IRC","2021","R304.1","Qualifying habitable room floor area","habitable_rooms","ft²","min",70,"Non-kitchen habitable room; area qualifies under ceiling-height rules; no applicable exception."),
    rule("IRC-R304.2-width","IRC","2021","R304.2","Minimum horizontal habitable-room dimension","habitable_rooms","ft","min",7,"Non-kitchen habitable room; minimum horizontal dimension, no applicable exception."),
    rule("IRC-R305.1-height","IRC","2021","R305.1","Habitable-room ceiling height","habitable_rooms","ft","min",7,"Ordinary flat-ceiling habitable room; excludes bathrooms, special rooms, beams and sloped ceiling exceptions."),
    rule("NEC-110.26A2-width","NEC","2023","110.26(A)(2)","Electrical equipment working-space width","electrical_clearance","in","min",30,"Covered equipment likely to require energized servicing; working space, equipment width and applicable exceptions reviewed. Depth, height and door opening are separate checks.","Equipment width (in)"),
    rule("IPC-405.3.1-side","IPC","2024","405.3.1","Fixture centerline to nearest side obstruction","fixture_clearance","in","min",15,"Ordinary covered fixture, measured centerline to side wall/partition/obstruction; excludes special accessibility and other requirements."),
    rule("IPC-405.3.1-front","IPC","2024","405.3.1","Clearance in front of covered fixture","fixture_clearance","in","min",21,"Ordinary water closet, urinal, lavatory or bidet; measure actual front clearance to obstruction; other spacing and accessibility requirements separate."),
    rule("IMC-306.1-width","IMC","2021","306.1","Level service space width at appliance controls","service_access","in","min",30,"Covered appliance; level service area in front of control side, no relevant exception; access/removal and other provisions separate."),
    rule("IMC-306.1-depth","IMC","2021","306.1","Level service space depth at appliance controls","service_access","in","min",30,"Covered appliance; level service area in front of control side, no relevant exception; access/removal and other provisions separate."),
    rule("IECC-R402.4.1.2-warm","IECC","2015","R402.4.1.2","Envelope leakage — climate zones 1–2","envelope_leakage","ACH50","max",5,"2015 residential IECC, climate zone 1 or 2 confirmed; valid blower-door test at 50 Pa and applicable amendments/exceptions checked."),
    rule("IECC-R402.4.1.2-cold","IECC","2015","R402.4.1.2","Envelope leakage — climate zones 3–8","envelope_leakage","ACH50","max",3,"2015 residential IECC, climate zone 3–8 confirmed; valid blower-door test at 50 Pa and applicable amendments/exceptions checked."),
    rule("ASCE7-2.3.1-dead","ASCE 7","7-22","2.3.1 (1)","Dead-load-only factored demand vs supplied design resistance","structural_load_effect","kN","min",None,"Structural engineer confirms same positive force effect, linear dead-load response, compatible design resistance and combination applicability; no additional load terms in this isolated combination. Not a full design or load combination envelope.","Unfactored dead-load effect (kN)"),
]
CATALOG={r["rule_id"]:r for r in RULES}
SUPPORT={
    "NEC":"https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.303",
    "NFPA 10":"https://www.nfpa.org/codes-and-standards/nfpa/10",
    "ASCE 7":"https://www.iccsafe.org/wp-content/uploads/DemystifyingLoads_24IBC_ASCE7-22_EC-85122-Part1.pdf",
}
def number(value):
    if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1e9:
        return None
    return Decimal(str(value))

def evaluate_multidiscipline(*, context, entries, source_file_id, source_version):
    findings=[]
    ready=bool(source_file_id and source_version and context.get("local_amendments_reviewed_no_conflict") is True
        and all(str(context.get(k) or "").strip() for k in ("state","municipality","project_address","occupancy","building_type","adoption_reference","reviewer_name","reviewer_credential")))
    for entry in entries:
        rule=CATALOG[entry["rule_id"]]
        measured=number(entry.get("measured"))
        extra=number(entry.get("extra_value"))
        threshold=Decimal(str(rule["threshold"])) if rule["threshold"] is not None else None
        method=f'{rule["direction"]} {threshold} {rule["unit"]}'
        if rule["code_family"]=="NEC":
            threshold=max(Decimal("30"),extra) if extra is not None and extra>0 else None
            method="max(30 in, actual equipment width)"
        if rule["code_family"]=="ASCE 7":
            threshold=Decimal("1.4")*extra if extra is not None and extra>0 else None
            method="declared design resistance >= 1.4 × declared dead-load force effect; only combination (1)"
        known=ready and entry.get("adopted_edition")==rule["edition"] and entry.get("applicability_confirmed") is True and bool(str(entry.get("element_reference") or "").strip()) and measured is not None and threshold is not None
        status="unknown"
        if known:
            status="pass" if (measured>=threshold if rule["direction"]=="min" else measured<=threshold) else "fail"
        findings.append({**rule,"threshold":float(threshold) if threshold is not None else None,
            "measured":float(measured) if measured is not None else None,"result":status,
            "severity":"review_required" if status!="pass" else "informational",
            "calculation_method":method,"required_inputs":["adopted_edition","applicability_confirmed","element_reference","measured"]+(["extra_value"] if rule["extra_input"] else []),
            "jurisdiction":context,"supporting_reference_url":SUPPORT.get(rule["code_family"],rule["source_url"]),
            "evidence":{"source_file_id":source_file_id,"source_file_version":source_version,"element_reference":entry.get("element_reference"),"type":"user_declared_measurement","independently_verified":False,"reviewer_credential_verified":False},
            "explanation":("Only the isolated declared numerical condition was compared." if known else "Missing or unconfirmed edition, applicability, source, reviewer, jurisdiction or measurement."),
            "suggested_action":"Qualified reviewer must confirm adopted provisions, exceptions, measurement fidelity and remaining requirements."})
    counts={s:sum(f["result"]==s for f in findings) for s in ("pass","fail","unknown")}
    coverage=[]
    for family in SOURCES:
        subset=[f["rule_id"] for f in findings if f["code_family"]==family]
        coverage.append({"code_family":family,"category":"selected_numeric_checks","coverage":"partial_numeric_rules" if subset else "not_assessed","rule_ids":subset,"full_category_compliance":"unknown"})
    return {"assessment_kind":"multidiscipline_v1","rule_version":"multidiscipline_v1","generated_at":datetime.now(UTC).isoformat(),"overall_status":"pending_qualified_review","complete_code_compliance_determined":False,"rule_results":findings,"counts":counts,"coverage":coverage,"missing_information":["All unselected provisions and independent source/credential verification remain outstanding."], "disclaimer":"Selected edition-specific calculations only; user assertions do not establish professional licensure, adoption, authority approval or full compliance. ASCE check is one force-effect comparison, not a structural design."}
