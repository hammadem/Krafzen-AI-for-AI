"""Compare bounded IFC occurrence declarations, independent of mesh equivalence."""
from collections import Counter, defaultdict
import json, math, sys

MAX_PRODUCTS=10000
MAX_DECLARATIONS=100000
MAX_CHANGES=500
QTY={"IfcQuantityLength":"LengthValue","IfcQuantityArea":"AreaValue","IfcQuantityVolume":"VolumeValue","IfcQuantityCount":"CountValue","IfcQuantityWeight":"WeightValue","IfcQuantityTime":"TimeValue"}

def scalar(value):
    if value is None:return None
    if hasattr(value,"wrappedValue"):return {"ifc_type":value.is_a(),"value":scalar(value.wrappedValue)}
    if isinstance(value,(bool,int)):return value
    if isinstance(value,float):
        if not math.isfinite(value):raise ValueError("Nonfinite declaration")
        return 0.0 if value==0 else value
    if isinstance(value,str) and len(value)<=1024:return value
    raise ValueError("Unsupported scalar declaration")

def unit(u,depth=0):
    if not u:return None
    if depth>3:raise ValueError("Unit recursion limit")
    if u.is_a("IfcSIUnit"):return {"type":u.is_a(),"kind":str(u.UnitType),"name":str(u.Name),"prefix":str(u.Prefix) if u.Prefix else None}
    if u.is_a("IfcConversionBasedUnit"):
        f=u.ConversionFactor
        result={"type":u.is_a(),"kind":str(u.UnitType),"name":str(u.Name),"factor":scalar(f.ValueComponent),"base":unit(f.UnitComponent,depth+1)}
        if hasattr(u,"ConversionOffset"):result["offset"]=scalar(u.ConversionOffset)
        return result
    raise ValueError("Unsupported declared unit")

def guid(e):
    value=str(getattr(e,"GlobalId","") or "")
    return value if len(value)==22 else None

def canonical(v):return json.dumps(v,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(",",":"))

def inventory(path):
    import ifcopenshell
    model=ifcopenshell.open(path)
    products=model.by_type("IfcProduct")
    if not 0<len(products)<=MAX_PRODUCTS:raise ValueError("IFC product budget exceeded")
    roots=model.by_type("IfcRoot")
    if len(roots)>MAX_DECLARATIONS:raise ValueError("IFC root budget exceeded")
    ids=Counter(guid(e) for e in roots)
    blocked={g for g,n in ids.items() if g and n>1}
    records={};unknown=Counter();steps=0;project_units={}
    projects=model.by_type("IfcProject")
    if len(projects)==1 and getattr(projects[0],"UnitsInContext",None):
        for u in projects[0].UnitsInContext.Units or ():
            k=str(getattr(u,"UnitType","") or "")
            if not k:continue
            try:
                val=unit(u)
                if k in project_units:project_units[k]={"ambiguous":True};unknown["ambiguous_project_unit"]+=1
                else:project_units[k]=val
            except ValueError:
                project_units[k]={"unknown":True};unknown["unsupported_project_unit"]+=1
    else:unknown["missing_project_units"]+=1
    def step():
        nonlocal steps
        steps+=1
        if steps>MAX_DECLARATIONS:raise ValueError("IFC declaration budget exceeded")
    def name(s):
        if not isinstance(s,str) or not s or len(s)>250:raise ValueError("Invalid declaration name")
        return s
    def target(e):
        g=guid(e)
        if not g or g in blocked:
            unknown["ambiguous_relationship_target"]+=1;return None
        return g
    for e in products:
        g=guid(e)
        if not g or g in blocked:
            unknown["missing_or_duplicate_product_guid"]+=1;continue
        entries=defaultdict(list);seen=set()
        def add(category,set_name,key,value):
            step();entries[(category,set_name,key)].append(value)
        add("identity","IfcProduct","type",str(e.is_a()))
        try:add("identity","IfcProduct","name",scalar(getattr(e,"Name",None)))
        except ValueError:unknown["unsupported_product_name"]+=1
        for r in getattr(e,"IsDefinedBy",()) or ():
            step()
            if r.is_a("IfcRelDefinesByProperties"):
                p=r.RelatingPropertyDefinition
                if not p or not hasattr(p,"is_a") or not hasattr(p,"id"):
                    unknown["unsupported_property_definition"]+=1;continue
                if p.id() in seen:continue
                seen.add(p.id())
                if p.is_a("IfcPropertySet"):
                    for prop in p.HasProperties or ():
                        step()
                        if not prop.is_a("IfcPropertySingleValue"):
                            unknown["unsupported_property_type"]+=1;continue
                        try:add("property",name(p.Name),name(prop.Name),{"nominal":scalar(prop.NominalValue),"explicit_unit":unit(prop.Unit)})
                        except ValueError:unknown["unsupported_property_value"]+=1
                elif p.is_a("IfcElementQuantity"):
                    for q in p.Quantities or ():
                        step();attr=QTY.get(q.is_a())
                        if not attr:unknown["unsupported_quantity_type"]+=1;continue
                        try:add("quantity",name(p.Name),name(q.Name),{"quantity_type":q.is_a(),"value":scalar(getattr(q,attr)),"explicit_unit":unit(q.Unit)})
                        except ValueError:unknown["unsupported_quantity_value"]+=1
                else:unknown["unsupported_property_definition"]+=1
            elif r.is_a("IfcRelDefinesByType"):
                v=target(r.RelatingType)
                if v:add("relationship","type","target_guid",v)
        for attr,field,kind,role in (
            ("ContainedInStructure","RelatingStructure","IfcRelContainedInSpatialStructure","containment"),
            ("Decomposes","RelatingObject","IfcRelAggregates","aggregation"),
            ("IsTypedBy","RelatingType","IfcRelDefinesByType","type"),
            ("HasAssignments","RelatingGroup","IfcRelAssignsToGroup","group"),
            ("FillsVoids","RelatingOpeningElement","IfcRelFillsElement","filled_opening"),
            ("VoidsElements","RelatingBuildingElement","IfcRelVoidsElement","void_host")):
            for r in getattr(e,attr,()) or ():
                step()
                if not r.is_a(kind):continue
                v=target(getattr(r,field,None))
                if v:add("relationship",role,"target_guid",v)
        clean={};ambiguous=set()
        for k,vals in entries.items():
            if k[0]=="relationship":clean[k]=sorted(set(vals))
            elif len(vals)==1:clean[k]=vals[0]
            else:ambiguous.add(k);unknown["ambiguous_declaration_key"]+=1
        records[g]=(clean,ambiguous)
    return records,blocked,unknown,project_units,str(model.schema)

def compare_semantics(first,second):
    a,da,ua,units_a,schema_a=inventory(first);b,db,ub,units_b,schema_b=inventory(second)
    for g in da|db:a.pop(g,None);b.pop(g,None)
    changes=[];counts=Counter();unchanged=0;total=0
    def add(row):
        nonlocal total
        total+=1;counts[row["change"]]+=1
        if len(changes)<MAX_CHANGES:changes.append(row)
    for g in sorted(a.keys()-b.keys()):add({"guid":g,"change":"product_removed_from_declarations"})
    for g in sorted(b.keys()-a.keys()):add({"guid":g,"change":"product_added_to_declarations"})
    for g in sorted(a.keys()&b.keys()):
        av,ab=a[g];bv,bb=b[g];before=total
        for k in sorted((av.keys()|bv.keys())-(ab|bb)):
            if k in av and k in bv and canonical(av[k])==canonical(bv[k]):continue
            add({"guid":g,"change":"declaration_changed" if k in av and k in bv else "declaration_removed" if k in av else "declaration_added",
                "category":k[0],"set":k[1],"name":k[2],"original":av.get(k),"revised":bv.get(k)})
        unchanged+=total==before and not(ab or bb)
    if canonical(units_a)!=canonical(units_b):add({"change":"project_unit_declarations_changed","original":units_a,"revised":units_b})
    if schema_a!=schema_b:add({"change":"schema_changed","original":schema_a,"revised":schema_b})
    return {"method":"ifc_occurrence_semantic_revision_v1","counts":dict(counts),"changes":changes,
        "changes_truncated":total>len(changes),"unchanged_product_declaration_count":unchanged,
        "matched_product_count":len(a.keys()&b.keys()),"original_unsupported":dict(ua),"revised_unsupported":dict(ub),
        "ambiguous_guids":sorted(da|db)[:500],"analysis_partial":bool(ua or ub or da or db),
        "original_schema":schema_a,"revised_schema":schema_b,"full_semantic_equivalence_verified":False,
        "limits":"Occurrence scalar properties, raw quantities with explicit units, selected GUID relationships and project unit declarations only. No type-inherited properties, complex/list values, complete relationship graph, equivalent unit normalization or material equivalence. Ambiguous declarations excluded; differences are not physical deviations."}

def main():
    if len(sys.argv)!=3:return 2
    try:
        try:
            import resource
            cap=1536*1024*1024
            resource.setrlimit(resource.RLIMIT_AS,(cap,cap))
        except (ImportError,OSError,ValueError):pass
        print(canonical(compare_semantics(sys.argv[1],sys.argv[2])))
        return 0
    except Exception:return 2
if __name__=="__main__":sys.exit(main())
