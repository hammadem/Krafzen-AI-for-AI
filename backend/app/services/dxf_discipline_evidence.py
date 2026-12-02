"""Native DXF inventory: declared discipline, actual dimensions, notes and symbol references.

Layer prefixes are only classification hints. Block names and annotations are
drawing-supplied data, not an inferred or validated physical component.
"""
from collections import Counter,defaultdict
from math import isfinite
from hashlib import sha256
from io import StringIO
import re
import ezdxf
from app.services.dxf_preview_service import MAX_BYTES,MAX_ENTITIES

DISCIPLINES={"A":"architecture","S":"structural","M":"mechanical","E":"electrical","P":"plumbing","F":"fire_protection","C":"civil","L":"landscape"}
UNITS={1:0.0254,2:0.3048,4:0.001,5:0.01,6:1.0,7:1000.,10:0.9144,14:0.1}
MAX_ROWS=100
MAX_LAYERS=200

def safe_text(v,n=300):
    # Keep source text readable; do not execute embedded MTEXT or block commands.
    return str(v or "")[:n]

def inventory_from_document(doc):
    units=int(doc.header.get("$INSUNITS",0));factor=UNITS.get(units)
    layers=defaultdict(Counter);disc=Counter();counts=Counter();dimensions=[];notes=[];symbols=[]
    unavailable=0
    for i,e in enumerate(doc.modelspace(),1):
        if i>MAX_ENTITIES:raise ValueError("Drawing inventory exceeds entity limit")
        layer=safe_text(e.dxf.layer,255);kind=e.dxftype();handle=safe_text(e.dxf.handle,64)
        match=re.match(r"^([ASMEPFCL])[-_]",layer.upper())
        discipline=DISCIPLINES[match[1]] if match else "unclassified"
        layers[layer][kind]+=1;disc[discipline]+=1
        ref={"handle":handle,"layer":layer,"declared_layer_discipline_hint":discipline}
        if kind=="DIMENSION":
            counts["dimensions"]+=1
            try:
                dimtype=int(e.dxf.dimtype)&15
                dim_names={0:"rotated_linear",1:"aligned_linear",2:"angular",3:"diameter",4:"radius",5:"angular_three_point",6:"ordinate"}
                item={**ref,"dimension_type":dim_names.get(dimtype,"unknown"),"dimension_text":safe_text(e.dxf.get("text",""),240)}
                item["text_override_present"]=item["dimension_text"] not in ("","<>")
                item["measurement_source"]="native_DXF_dimension_definition"
                value=e.get_measurement()
                if dimtype not in (0,1,2,3,4,5) or type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1e10:
                    raise ValueError("Unsupported dimension measurement")
                item["measurement"]=float(value)
                item["measurement_unit"]="degrees" if dimtype in (2,5) else "drawing_units"
                item["measurement_m"]=value*factor if factor is not None and dimtype in (0,1,3,4) else None
                item["verified_physical_dimension"]=False
            except (ValueError,TypeError,AttributeError,ArithmeticError,NotImplementedError):
                unavailable+=1
                item={**ref,"measurement":None,"measurement_status":"unsupported_or_unavailable","verified_physical_dimension":False}
            if len(dimensions)<MAX_ROWS:dimensions.append(item)
        elif kind in ("TEXT","MTEXT"):
            counts["notes"]+=1
            try:
                val=e.dxf.text if kind=="TEXT" else e.plain_text()
            except (ValueError,TypeError,AttributeError):
                val=""
            if len(notes)<MAX_ROWS:notes.append({**ref,"entity_type":kind,"text":safe_text(val),"source_text_verified_as_fact":False})
        elif kind=="INSERT":
            counts["symbols"]+=1
            if len(symbols)<MAX_ROWS:
                attrs=[{"tag":safe_text(at.dxf.tag,80),"text":safe_text(at.dxf.text)} for at in e.attribs[:20]]
                symbols.append({**ref,"block_name":safe_text(e.dxf.name,160),"attributes":attrs,"attributes_truncated":len(e.attribs)>20,"semantic_component_verified":False})
    layer_rows=[]
    for name,types in sorted(layers.items())[:MAX_LAYERS]:
        match=re.match(r"^([ASMEPFCL])[-_]",name.upper())
        layer_rows.append({"layer":name,"discipline_hint":DISCIPLINES[match[1]] if match else "unclassified","entity_counts":dict(sorted(types.items()))})
    return {"method":"native_dxf_discipline_inventory_v1","insunits":units,"metres_per_drawing_unit":factor,
            "discipline_entity_counts":dict(sorted(disc.items())),"layer_count":len(layers),"layers":layer_rows,
            "dimension_count":counts["dimensions"],"dimension_measurement_unavailable_count":unavailable,"dimensions":dimensions,
            "note_count":counts["notes"],"notes":notes,"symbol_reference_count":counts["symbols"],"symbols":symbols,
            "truncated":len(layers)>MAX_LAYERS or any(counts[k]>MAX_ROWS for k in ("dimensions","notes","symbols")),
            "requires_professional_review":True,"semantic_interpretation_complete":False,
            "limitations":"Modelspace only. A/S/M/E/P/F/C/L layer prefix is a naming hint, not component recognition. Native dimension definition is not a surveyed measurement or necessarily displayed dimension text. Block names and attributes are source declarations; no nested block, design intent, system connectivity, engineering defect or compliance determination."}

def inspect_inventory(raw):
    if not isinstance(raw,bytes) or not raw or len(raw)>MAX_BYTES or b"\x00" in raw[:128]:
        raise ValueError("Invalid DXF source")
    try:
        try:text=raw.decode("utf-8-sig")
        except UnicodeDecodeError:text=raw.decode("cp1252")
        doc=ezdxf.read(StringIO(text))
    except Exception as exc:
        raise ValueError("Invalid DXF source") from exc
    return {**inventory_from_document(doc),"source_sha256":sha256(raw).hexdigest()}
