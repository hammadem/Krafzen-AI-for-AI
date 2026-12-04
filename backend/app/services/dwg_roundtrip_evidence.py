"""Conservative native CAD conversion evidence; never certify whole DWG semantics."""
from collections import Counter
from math import isfinite
from pathlib import Path
import ezdxf

SUPPORTED={"LINE","CIRCLE","ARC","LWPOLYLINE","POINT","TEXT","MTEXT","DIMENSION"}
MAX_ENTITIES=50000
def _n(v):
    v=float(v)
    if not isfinite(v) or abs(v)>1e12:raise ValueError("Invalid DXF coordinate")
    # 1e-6 drawing-unit quantization is an explicit numerical comparison,
    # not an engineering or physical construction tolerance.
    r=round(v,6)
    return 0.0 if r==0 else r
def _vec(v):return tuple(_n(x) for x in v)
def _geometry(e):
    d=e.dxf;t=e.dxftype()
    if t=="LINE":return tuple(sorted((_vec(d.start),_vec(d.end))))
    if t=="POINT":return _vec(d.location)
    if t=="CIRCLE":return (_vec(d.center),_n(d.radius),_vec(d.extrusion))
    if t=="ARC":return (_vec(d.center),_n(d.radius),_n(d.start_angle%360),_n(d.end_angle%360),_vec(d.extrusion))
    if t=="LWPOLYLINE":return (bool(e.closed),_n(d.elevation),_vec(d.extrusion),tuple(tuple(_n(x) for x in point) for point in e.get_points("xyseb")))
    if t=="TEXT":return (str(d.text),_vec(d.insert),_vec(d.align_point) if d.hasattr("align_point") else None,_n(d.height),_n(d.rotation),int(d.halign),int(d.valign),_vec(d.extrusion))
    if t=="MTEXT":return (str(e.text),_vec(d.insert),_n(d.char_height),_n(d.width),_vec(e.get_text_direction()),_vec(d.extrusion),int(d.attachment_point))
    if t=="DIMENSION":
        measurement=e.get_measurement()
        return (int(d.dimtype)&15,tuple(_vec(measurement)) if hasattr(measurement,"__iter__") else _n(measurement),_vec(d.defpoint),str(d.text or ""))
    return None
def _inventory(doc):
    counts=Counter();geometry=Counter();unsupported=Counter()
    for i,e in enumerate(doc.modelspace(),1):
        if i>MAX_ENTITIES:raise ValueError("DXF round-trip entity budget exceeded")
        t=e.dxftype();layer=e.dxf.layer.casefold();key=(t,layer);counts[key]+=1
        if t not in SUPPORTED:
            unsupported[t]+=1;continue
        geometry[(key,_geometry(e))]+=1
    if not counts:raise ValueError("DXF round-trip has no modelspace")
    # Modelspace only; block definitions, XREFs, paper layouts, styles,
    # linetypes, custom objects and metadata are deliberately outside scope.
    return counts,geometry,unsupported
def compare_roundtrip(source:Path,recovered:Path):
    a,b=ezdxf.readfile(source),ezdxf.readfile(recovered)
    ca,ga,ua=_inventory(a);cb,gb,ub=_inventory(b)
    lost=sum((ca-cb).values());added=sum((cb-ca).values())
    changed=sum((ga-gb).values());unexpected=sum((gb-ga).values())
    units=int(a.units);same_units=units==int(b.units)
    return {"method":"native_dwg_dxf_roundtrip_v1","source_insunits":units,"recovered_insunits":int(b.units),
        "units_match":same_units,"declared_units_known":units!=0,
        "source_entity_count":sum(ca.values()),"recovered_entity_count":sum(cb.values()),
        "lost_type_layer_count":lost,"added_type_layer_count":added,
        "unmatched_supported_source_geometry":changed,"unmatched_supported_recovered_geometry":unexpected,
        "source_unsupported_types":dict(ua),"recovered_unsupported_types":dict(ub),
        "supported_geometry_match":same_units and not any((lost,added,changed,unexpected)),
        "comparison_resolution_drawing_units":0.000001,
        "full_fidelity_verified":False,"requires_professional_review":True}
