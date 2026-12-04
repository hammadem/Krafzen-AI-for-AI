"""Bounded deterministic queries against an original IFC STEP model.

Occurrence-level declared quantities/properties and bounded local space mesh extents.
No type-inherited defaults, physical measurements, code certification or remote AI provider calls.
"""
import json
import math
import sys

MAX_ROWS = 100
MAX_SCAN = 100000
CLASSES = {"IfcElement", "IfcWall", "IfcSlab", "IfcDoor", "IfcWindow", "IfcSpace", "IfcColumn", "IfcBeam", "IfcStair", "IfcRoof", "IfcDistributionElement", "IfcPipeSegment", "IfcDuctSegment", "IfcCableCarrierSegment", "IfcFlowTerminal", "IfcFlowFitting"}
QUANTITY_VALUES = {
    "IfcQuantityLength": "LengthValue", "IfcQuantityArea": "AreaValue",
    "IfcQuantityVolume": "VolumeValue", "IfcQuantityCount": "CountValue",
    "IfcQuantityWeight": "WeightValue", "IfcQuantityTime": "TimeValue",
}

def brief(e):
    return {"guid": str(getattr(e,"GlobalId","") or ""), "step_id": e.id(),
            "ifc_type": str(e.is_a()), "name": str(getattr(e,"Name","") or "")[:160]}

def definitions(e, kind):
    seen = set()
    for relation in getattr(e,"IsDefinedBy",()) or ():
        if not relation.is_a("IfcRelDefinesByProperties"):
            continue
        definition = getattr(relation,"RelatingPropertyDefinition",None)
        if definition and hasattr(definition,"is_a") and definition.is_a(kind) and definition.id() not in seen:
            seen.add(definition.id())
            yield definition

def same(a,b):
    return str(a or "").strip().casefold() == str(b or "").strip().casefold()

def declared_storeys(e):
    """Resolve explicit containment and aggregation, not geometric attribution."""
    pending = [e]
    visited = set()
    floors = set()
    while pending:
        obj = pending.pop()
        if obj is None or obj.id() in visited:
            continue
        visited.add(obj.id())
        if len(visited) > 64:
            raise ValueError("Spatial relationship exceeds traversal budget")
        if obj.is_a("IfcBuildingStorey"):
            floors.add(obj.id())
            continue
        for relation in getattr(obj, "ContainedInStructure", ()) or ():
            pending.append(getattr(relation, "RelatingStructure", None))
        for relation in getattr(obj, "Decomposes", ()) or ():
            if relation.is_a("IfcRelAggregates"):
                pending.append(getattr(relation, "RelatingObject", None))
    return floors


def primitive(value):
    value = getattr(value, "wrappedValue", value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (bool,int)) or value is None:
        return value
    return str(value)[:250]

def quantity_unit(q):
    unit = getattr(q,"Unit",None)
    if not unit:
        return "project_declared"
    return f"{unit.is_a()}#{unit.id()}"

def room_dimensions(model, req, storeys):
    """Query one actual space. Bounds are local axis-aligned geometry extents, not inferred clear dimensions."""
    import ifcopenshell.geom
    name=req.get("element_name")
    guid=req.get("element_guid")
    if bool(name)==bool(guid) or (name and (not name.strip() or len(name)>160)):
        raise ValueError("Select one room by exact name or GlobalId")
    spaces=model.by_type("IfcSpace")
    if len(spaces)>MAX_SCAN:
        raise ValueError("Space inventory exceeds query budget")
    matches=[e for e in spaces if (str(e.GlobalId)==guid if guid else same(e.Name,name))]
    if len(matches)!=1:
        return {"status":"not_found_or_ambiguous","match_count":None,"room_match_count":len(matches)}
    space=matches[0]
    floor_ids=declared_storeys(space)
    response={"status":"answered","match_count":1,"element":brief(space),
              "declared_storeys":[brief(e) for e in storeys if e.id() in floor_ids][:MAX_ROWS],
              "limits":"Actual source IFC space mesh, when available; local axis-aligned extents are not necessarily clear width, length or height. Irregular, rotated or disconnected geometry can have different dimensions. Declared occurrence quantities are separate evidence. No physical measurement or compliance conclusion."}
    rows=[]
    seen=set()
    for qset in definitions(space,"IfcElementQuantity"):
        for q in qset.Quantities or ():
            kind=str(q.is_a());attr=QUANTITY_VALUES.get(kind)
            if not attr or q.id() in seen:
                continue
            if len(rows)>=MAX_ROWS:
                response["quantities_truncated"]=True
                break
            val=primitive(getattr(q,attr,None))
            if type(val) not in (int,float) or not math.isfinite(val) or val<0:
                continue
            seen.add(q.id())
            rows.append({"set":str(qset.Name or "")[:120],"name":str(q.Name or "")[:120],"value":val,"type":kind,"unit":quantity_unit(q),"step_id":q.id()})
        if response.get("quantities_truncated"):
            break
    response["declared_quantities"]=rows
    response.setdefault("quantities_truncated",False)
    response["local_geometry_extents_m"]=None
    response["geometry_status"]="unavailable"
    # Require one explicit project length unit, never assume metres for missing units.
    projects=model.by_type("IfcProject")
    if len(projects)!=1 or not getattr(projects[0],"UnitsInContext",None):
        response["geometry_status"]="missing_or_ambiguous_project_units"
        return response
    units=[u for u in projects[0].UnitsInContext.Units if getattr(u,"UnitType",None)=="LENGTHUNIT"]
    if len(units)!=1:
        response["geometry_status"]="missing_or_ambiguous_project_units"
        return response
    if not getattr(space,"Representation",None):
        return response
    try:
        settings=ifcopenshell.geom.settings()
        settings.set("use-world-coords",False)
        settings.set("convert-back-units",False)
        shape=ifcopenshell.geom.create_shape(settings,space)
        verts=shape.geometry.verts
        if len(verts)<9 or len(verts)%3 or len(verts)>300000:
            response["geometry_status"]="unsupported_or_over_budget"
            return response
        if not all(math.isfinite(v) and abs(v)<1e9 for v in verts):
            return response
        lo=[min(verts[i::3]) for i in range(3)]
        hi=[max(verts[i::3]) for i in range(3)]
        response["local_geometry_extents_m"]={"x":hi[0]-lo[0],"y":hi[1]-lo[1],"z":hi[2]-lo[2]}
        response["geometry_status"]="mesh_local_axis_aligned_bounds"
    except (RuntimeError,ValueError,AttributeError,TypeError):
        pass
    return response


GRAPH_MODES={"space_boundaries","door_spaces","opening_host","system_members","port_connections"}

def bounded_type(model,kind):
    try: rows=model.by_type(kind)
    except RuntimeError: return []
    if len(rows)>MAX_SCAN:raise ValueError("Relationship scan exceeds budget")
    return rows

def relationship_query(model,req):
    """Read only explicitly declared IFC relationships, with relation STEP IDs.
    Missing declarations are unknown, not evidence of physical disconnection.
    No inferred egress routes, accessibility, structural or MEP compliance.
    """
    mode=req["mode"];guid=req.get("element_guid");name=req.get("element_name")
    if bool(guid)==bool(name) or (name and (not name.strip() or len(name)>160)):
        raise ValueError("Select one exact GlobalId or name")
    kind={"space_boundaries":"IfcSpace","door_spaces":"IfcDoor","opening_host":"IfcElement",
          "system_members":"IfcSystem","port_connections":"IfcDistributionElement"}[mode]
    matches=[e for e in bounded_type(model,kind) if (str(getattr(e,"GlobalId",""))==guid if guid else same(e.Name,name))]
    if len(matches)!=1:return {"status":"not_found_or_ambiguous","match_count":len(matches),"element":None}
    e=matches[0];rows=[];seen=set();total=0
    def add(other,relation,role,via=None):
        nonlocal total
        if other is None:return
        ids=tuple(x.id() for x in (via or []))
        key=(other.id(),relation.id(),role,ids)
        if key in seen:return
        seen.add(key);total+=1
        if len(rows)<MAX_ROWS:
            rows.append({"related":brief(other),"relation_step_id":relation.id(),"relation_type":relation.is_a(),
                         "role":role,"via_relation_step_ids":list(ids)})
    if mode=="space_boundaries":
        for rel in bounded_type(model,"IfcRelSpaceBoundary"):
            if getattr(rel,"RelatingSpace",None)==e:
                add(getattr(rel,"RelatedBuildingElement",None),rel,"declared_boundary_element")
    elif mode=="door_spaces":
        # Explicit direct boundary to door, or boundary to an opening filled by door.
        # Never infer that all spaces touching its host wall connect through door.
        fills={}
        for rel in bounded_type(model,"IfcRelFillsElement"):
            if rel.RelatedBuildingElement==e:fills[rel.RelatingOpeningElement.id()]=rel
        for rel in bounded_type(model,"IfcRelSpaceBoundary"):
            other=getattr(rel,"RelatedBuildingElement",None)
            if other==e:add(rel.RelatingSpace,rel,"direct_door_boundary")
            elif other is not None and other.id() in fills:
                add(rel.RelatingSpace,rel,"filled_opening_boundary",[fills[other.id()]])
    elif mode=="opening_host":
        openings={}
        if e.is_a("IfcOpeningElement"):openings[e.id()]=None
        for rel in bounded_type(model,"IfcRelFillsElement"):
            if rel.RelatedBuildingElement==e:openings[rel.RelatingOpeningElement.id()]=rel
        for rel in bounded_type(model,"IfcRelVoidsElement"):
            opening=rel.RelatedOpeningElement
            if opening.id() in openings:
                fill=openings[opening.id()]
                add(rel.RelatingBuildingElement,rel,"declared_void_host",[fill] if fill else [])
    elif mode=="system_members":
        for rel in bounded_type(model,"IfcRelAssignsToGroup"):
            if rel.RelatingGroup==e:
                for member in rel.RelatedObjects or []:add(member,rel,"direct_system_member")
    elif mode=="port_connections":
        owners={}
        def own(port,owner,relation):
            if port is not None and port.is_a("IfcDistributionPort") and owner is not None:
                owners.setdefault(port.id(),[]).append((owner,relation))
        for rel in bounded_type(model,"IfcRelConnectsPortToElement"):
            own(rel.RelatingPort,rel.RelatedElement,rel)
        for rel in bounded_type(model,"IfcRelNests"):
            for child in rel.RelatedObjects or []:own(child,rel.RelatingObject,rel)
        for rel in bounded_type(model,"IfcRelConnectsPorts"):
            for a,b in ((rel.RelatingPort,rel.RelatedPort),(rel.RelatedPort,rel.RelatingPort)):
                if a is None or b is None:continue
                first=owners.get(a.id(),[]);second=owners.get(b.id(),[])
                # Only unambiguous ownership. No direction or flow implied.
                if len({x.id() for x,_ in first})!=1 or not any(x==e for x,_ in first):continue
                if len({x.id() for x,_ in second})!=1:continue
                peer,peer_rel=second[0]
                if peer!=e:add(peer,rel,"declared_port_connected_element",[first[0][1],peer_rel])
    return {"status":"answered" if total else "no_declared_relationships","element":brief(e),
            "match_count":total,"relationships":rows,"truncated":total>MAX_ROWS,
            "limits":"Only explicit IFC relationships; absence or ambiguity is not evidence of physical disconnection. No inferred egress, access, flow direction, construction, safety or code compliance."}

def query_file(path, req):
    import ifcopenshell
    return query_model(ifcopenshell.open(path), req)

def query_model(model, req):
    """Same deterministic runtime for file and in-memory evaluation."""
    mode = req["mode"]
    entity_class = req.get("entity_class","IfcElement")
    if entity_class not in CLASSES or mode not in ({"count","elements","properties","missing_property","quantity","storeys","room_dimensions"} | GRAPH_MODES):
        raise ValueError("Unsupported query")
    result = {"method":"ifc_source_query_v1","schema":str(model.schema),"mode":mode,
              "entity_class":entity_class,"limits":"Explicit occurrence-level IFC declarations only; floor filter follows declared containment and aggregation; conflicting storeys are excluded and counted. No type inheritance, physical measurements or compliance conclusions."}
    storeys = model.by_type("IfcBuildingStorey")
    result["storeys"] = [brief(e) for e in storeys[:MAX_ROWS]]
    result["storeys_truncated"] = len(storeys)>MAX_ROWS
    storey_guid = req.get("storey_guid")
    storey_name = req.get("storey_name")
    if storey_guid and storey_name is not None:
        raise ValueError("Conflicting storey selectors")
    if storey_name is not None and (not isinstance(storey_name,str) or not storey_name.strip() or len(storey_name)>160):
        raise ValueError("Invalid storey name")
    if (storey_guid or storey_name is not None) and mode in ({"storeys","properties","room_dimensions"} | GRAPH_MODES):
        raise ValueError("Unsupported storey filter")
    if mode in GRAPH_MODES:
        return {**result,**relationship_query(model,req)}
    if mode == "storeys":
        return {**result,"status":"answered","match_count":len(storeys),"truncated":len(storeys)>MAX_ROWS}
    if mode == "room_dimensions":
        return {**result,**room_dimensions(model,req,storeys)}
    if mode == "properties":
        guid = req.get("element_guid")
        products = model.by_type("IfcProduct")
        if len(products) > MAX_SCAN:
            raise ValueError("Product class exceeds query budget")
        matches = [e for e in products if str(getattr(e,"GlobalId","")) == guid]
        if len(matches) != 1:
            return {**result,"status":"not_found_or_ambiguous","element":None}
        e = matches[0]
        rows = []
        truncated = False
        for pset in definitions(e,"IfcPropertySet"):
            for prop in pset.HasProperties or ():
                if not prop.is_a("IfcPropertySingleValue"):
                    continue
                if len(rows) >= MAX_ROWS:
                    truncated=True
                    break
                rows.append({"set":str(pset.Name or "")[:120],"name":str(prop.Name or "")[:120],"value":primitive(prop.NominalValue),"step_id":prop.id()})
            if truncated: break
        return {**result,"status":"answered","element":brief(e),"properties":rows,"truncated":truncated}
    try:
        elements = model.by_type(entity_class)
    except RuntimeError:
        # IFC2X3 does not declare some IFC4 occurrence classes. Never
        # equate an unsupported schema class with a zero count.
        return {**result,"status":"unsupported_schema_class","match_count":None,
                "reason":"Requested occurrence class is unavailable in this IFC schema; legacy type mapping requires explicit interpretation."}
    if len(elements)>MAX_SCAN:
        raise ValueError("Model class exceeds query budget")
    if storey_guid or storey_name is not None:
        matches = [e for e in storeys if (str(e.GlobalId) == storey_guid if storey_guid else same(e.Name,storey_name))]
        if len(matches) != 1:
            return {**result,"status":"not_found_or_ambiguous","match_count":None,"storey_match_count":len(matches)}
        result["selected_storey"]=brief(matches[0])
        target = matches[0].id()
        selected = []
        ambiguous = 0
        for e in elements:
            floors = declared_storeys(e)
            if target in floors:
                if len(floors) == 1:
                    selected.append(e)
                else:
                    ambiguous += 1
        elements = selected
        result["ambiguous_storey_count"] = ambiguous
        result["storey_relationship_method"] = "explicit_containment_and_aggregation"
    result["match_count"] = len(elements)
    result["status"] = "answered"
    if mode in {"count","elements"}:
        if mode=="elements":
            result["elements"]=[brief(e) for e in elements[:MAX_ROWS]]
            result["truncated"]=len(elements)>MAX_ROWS
        return result
    set_name, property_name = req.get("set_name"),req.get("property_name")
    if not str(set_name or "").strip() or not str(property_name or "").strip():
        raise ValueError("Exact set and property name required")
    if mode == "missing_property":
        missing = []
        missing_count=0
        for e in elements:
            present=any(same(pset.Name,set_name) and any(
                same(prop.Name,property_name) and prop.is_a("IfcPropertySingleValue") and
                getattr(prop,"NominalValue",None) is not None and primitive(prop.NominalValue) not in (None,"")
                for prop in pset.HasProperties or ()) for pset in definitions(e,"IfcPropertySet"))
            if not present:
                missing_count+=1
                if len(missing)<MAX_ROWS: missing.append(brief(e))
        return {**result,"missing_count":missing_count,"elements":missing,"truncated":missing_count>MAX_ROWS,
                "status":"answered","property_name":property_name,"set_name":set_name}
    totals={}
    missing=0
    ambiguous=0
    for e in elements:
        seen={}
        for qset in definitions(e,"IfcElementQuantity"):
            if not same(qset.Name,set_name): continue
            for q in qset.Quantities or ():
                if same(q.Name,property_name): seen[q.id()]=q
        if len(seen)>1:
            ambiguous+=1
            continue
        if not seen:
            missing+=1
            continue
        q=next(iter(seen.values()))
        kind=str(q.is_a())
        attr=QUANTITY_VALUES.get(kind)
        try: value=float(getattr(q,attr)) if attr else None
        except (TypeError,ValueError,AttributeError): value=None
        if value is None or not math.isfinite(value) or not 0 <= value <= 1e15:
            missing+=1
            continue
        unit=quantity_unit(q)
        item=totals.setdefault((kind,unit),{"type":kind,"unit":unit,"sum_raw":0.0,"item_count":0})
        item["sum_raw"]+=value
        item["item_count"]+=1
        if len(totals)>MAX_ROWS:
            raise ValueError("Quantity unit grouping exceeds query budget")
    return {**result,"quantity_name":property_name,"set_name":set_name,"totals":list(totals.values()),
            "missing_count":missing,"ambiguous_count":ambiguous,"quantities_are_declared_not_measured":True}

def main():
    if len(sys.argv)!=2: return 2
    try:
        try:
            import resource
            cap=1024*1024*1024
            resource.setrlimit(resource.RLIMIT_AS,(cap,cap))
        except (ImportError,OSError,ValueError): pass
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192: return 2
        result=query_file(sys.argv[1],json.loads(raw))
        sys.stdout.write(json.dumps(result,allow_nan=False,separators=(",",":")))
        return 0
    except Exception:
        return 2

if __name__=="__main__":
    sys.exit(main())
