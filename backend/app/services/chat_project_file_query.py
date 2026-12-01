"""Local, bounded project-file questions from the existing chat.

The user names an existing source; no arbitrary path, cross-project lookup,
or model-generated measurement is permitted. IFC uses the existing isolated
query engine and DXF reads actual modelspace dimension entities.
"""
import json
import re
from collections import Counter
from hashlib import sha256
from io import StringIO
from math import isfinite
from uuid import UUID

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool

from app.db.supabase_client import db
from app.db.queries.file_queries import get_file
from app.routes.asbuilt_routes import _read_dxf
from app.routes.bim_geometry_routes import ModelQuery, query_ifc_source
from app.services.dxf_preview_service import MAX_ENTITIES


NATURAL_CLASSES={"walls":"IfcWall","slabs":"IfcSlab","doors":"IfcDoor","windows":"IfcWindow","rooms":"IfcSpace","spaces":"IfcSpace","columns":"IfcColumn","beams":"IfcBeam","stairs":"IfcStair","roofs":"IfcRoof","elements":"IfcElement","mep elements":"IfcDistributionElement","pipes":"IfcPipeSegment","ducts":"IfcDuctSegment","cable carriers":"IfcCableCarrierSegment","terminals":"IfcFlowTerminal","fittings":"IfcFlowFitting"}


def parse_natural_file_question(question):
    token=r'"(?:[^"\\\r\n]|\\["\\]){1,160}"'
    classes="|".join(sorted(NATURAL_CLASSES,key=len,reverse=True))
    source=r"(?: (?:in|from) (?:this model|the model|the IFC model|("+token+r")))?"
    m=re.fullmatch(r"(?:what are (?:the )?dimensions of|show dimensions of|measure) (?:room|space) ("+token+r")"+source+r"[.?!]?",question,re.I)
    if m:
        return "ifc",json.loads(m[2]) if m[2] else None,ModelQuery(mode="room_dimensions",entity_class="IfcSpace",element_name=json.loads(m[1]))
    m=re.fullmatch(r"(?:list|show) (?:all |the )?(?:storeys|floors)"+source+r"[.?!]?",question,re.I)
    if m:
        return "ifc",json.loads(m[1]) if m[1] else None,ModelQuery(mode="storeys")
    m=re.fullmatch(r"(how many|list|show) (?:all |the )?("+classes+r")(?: are there| are present| are)? (?:on|in) (?:storey|floor) ("+token+r")"+source+r"[.?!]?",question,re.I)
    if m:
        return "ifc",json.loads(m[4]) if m[4] else None,ModelQuery(mode="count" if m[1].lower()=="how many" else "elements",entity_class=NATURAL_CLASSES[m[2].lower()],storey_name=json.loads(m[3]))
    m=re.fullmatch(r"(?:which|list) ("+classes+r") (?:are missing|missing) property ("+token+r") (?:in|from) set ("+token+r")"+source+r"[.?!]?",question,re.I)
    if m:
        return "ifc",json.loads(m[4]) if m[4] else None,ModelQuery(mode="missing_property",entity_class=NATURAL_CLASSES[m[1].lower()],property_name=json.loads(m[2]),set_name=json.loads(m[3]))
    m=re.fullmatch(r"how many ("+classes+r")(?: are there| are present| are)?"+source+r"\??",question,re.I)
    if m:
        return "ifc",json.loads(m[2]) if m[2] else None,ModelQuery(mode="count",entity_class=NATURAL_CLASSES[m[1].lower()])
    m=re.fullmatch(r"(?:list|show) (?:all |the )?("+classes+r")"+source+r"[.?!]?",question,re.I)
    if m:
        return "ifc",json.loads(m[2]) if m[2] else None,ModelQuery(mode="elements",entity_class=NATURAL_CLASSES[m[1].lower()])
    m=re.fullmatch(r"(?:inspect|show dimensions (?:in|of)|extract dimensions (?:from|of)) (?:this drawing|the drawing|("+token+r"))[.?!]?",question,re.I)
    if m:
        return "dxf",json.loads(m[1]) if m[1] else None,None
    m=re.fullmatch(r"(?:what is|show|calculate) (?:the )?total (net|gross) (slab|space|floor) area"+source+r"[.?!]?",question,re.I)
    if m:
        is_slab=m[2].lower()=="slab"
        entity="IfcSlab" if is_slab else "IfcSpace"
        set_name="Qto_SlabBaseQuantities" if is_slab else "Qto_SpaceBaseQuantities"
        quantity=m[1].capitalize()+("Area" if is_slab else "FloorArea")
        return "ifc",json.loads(m[3]) if m[3] else None,ModelQuery(mode="quantity",entity_class=entity,set_name=set_name,property_name=quantity)
    raise ValueError("Specify an explicit supported source question")

def parse_file_question(question):
    if not isinstance(question,str) or not 1<=len(question)<=1000:
        raise ValueError("Enter a source question of at most 1000 characters")
    # JSON string grammar: filenames and property names may contain spaces.
    token=r'"(?:[^"\\\r\n]|\\["\\]){1,160}"'
    command=question.strip()
    m=re.fullmatch(r'/drawing inspect ('+token+r')',command,re.I)
    if m:
        return "dxf",json.loads(m[1]),None
    m=re.fullmatch(r'/model (count|elements) (Ifc[A-Za-z]+) in ('+token+r')',command,re.I)
    if m:
        return "ifc",json.loads(m[3]),ModelQuery(mode=m[1].lower(),entity_class=m[2])
    m=re.fullmatch(r'/model (quantity|missing_property) (Ifc[A-Za-z]+) ('+token+r') ('+token+r') in ('+token+r')',command,re.I)
    if m:
        return "ifc",json.loads(m[5]),ModelQuery(mode=m[1].lower(),entity_class=m[2],set_name=json.loads(m[3]),property_name=json.loads(m[4]))
    m=re.fullmatch(r'/model (space_boundaries|door_spaces|opening_host|system_members|port_connections) (?:('+token+r')|([0-9A-Za-z_$]{22})) in ('+token+r')',command,re.I)
    if m:
        return "ifc",json.loads(m[4]),ModelQuery(mode=m[1].lower(),element_name=json.loads(m[2]) if m[2] else None,element_guid=m[3])
    m=re.fullmatch(r'/model properties ([0-9A-Za-z_$]{22}) in ('+token+r')',command,re.I)
    if m:
        return "ifc",json.loads(m[2]),ModelQuery(mode="properties",element_guid=m[1])
    return parse_natural_file_question(command)


def inspect_dxf_source(raw):
    import ezdxf
    try:
        try:text=raw.decode("utf-8-sig")
        except UnicodeDecodeError:text=raw.decode("cp1252")
        doc=ezdxf.read(StringIO(text))
    except Exception as exc:
        raise ValueError("Drawing could not be parsed") from exc
    layers=Counter()
    kinds=Counter()
    measurements=[]
    unavailable=0
    for i,e in enumerate(doc.modelspace(),1):
        if i>MAX_ENTITIES:
            raise ValueError("Drawing exceeds query entity limit")
        kind=e.dxftype()
        layers[str(e.dxf.layer)]+=1
        kinds[kind]+=1
        if kind=="DIMENSION":
            try:
                dimension_type=int(e.dxf.dimtype)&15
                # Linear/aligned, diameter, radius are lengths. Angular and
                # ordinate measurements need their own units and semantics.
                value=e.get_measurement()
                if dimension_type not in (0,1,3,4) or not isinstance(value,(int,float)) or not isfinite(value):
                    unavailable+=1;continue
                if len(measurements)<50:
                    measurements.append({"handle":str(e.dxf.handle),"layer":str(e.dxf.layer),
                        "value_drawing_units":float(value),"dimension_type":dimension_type,
                        "text_override":str(e.dxf.get("text","") or "")[:120]})
                else:unavailable+=1
            except (AttributeError,TypeError,ValueError,RuntimeError):
                unavailable+=1
    return {"insunits":int(doc.header.get("$INSUNITS",0)),"entity_count":sum(kinds.values()),
            "layers":dict(sorted(layers.items())[:100]),"layer_count":len(layers),
            "entity_types":dict(sorted(kinds.items())[:100]),"dimensions":measurements,
            "dimension_count":kinds["DIMENSION"],"dimensions_not_reported":unavailable,
            "source_sha256":sha256(raw).hexdigest()}


async def answer_file_question(question,project_id,user,session_id=None,previous_image=None):
    try:
        kind,name,request=parse_file_question(question)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Unsupported file query. Use /drawing inspect \"plan.dxf\" or /model count IfcWall in \"model.ifc\".") from exc
    # Exact user-facing file name, not an untrusted storage path.
    record=None
    if kind=="dxf" and name is None and session_id:
        from app.services.chat_native_cad import previous_native_source
        try:
            record=await previous_native_source(session_id,previous_image,user)
        except HTTPException as exc:
            if exc.status_code!=422 or previous_image:
                raise
    if record is None:
        def source_rows():
            query=db.table("files").select("id,name,version,archived_at").eq("project_id",project_id).eq("file_type",kind).is_("archived_at","null")
            if name is not None:
                query=query.eq("name",name)
            return query.limit(11).execute()
        result=await run_in_threadpool(source_rows)
        rows=result.data or []
        if len(rows)!=1:
            choices=", ".join(str(row.get("name") or row["id"])[:120] for row in rows[:10])
            raise HTTPException(status_code=409 if rows else 404,detail=("Multiple active matching files. Specify an exact filename: "+choices) if rows else "No matching active source file in this project")
        record=await get_file(str(rows[0]["id"]),user)
    if not record or str(record.get("project_id"))!=project_id or record.get("archived_at"):
        raise HTTPException(status_code=404,detail="Source file not found")
    if kind=="ifc":
        response=await query_ifc_source(UUID(str(record["id"])),request,user)
        if response["project_id"]!=project_id:
            raise HTTPException(status_code=404,detail="Source file not in project")
        data=response["result"]
        digest=response["source_sha256"]
        if data.get("status")=="not_found_or_ambiguous":
            summary="The requested element or storey was not found or was ambiguous. No count or property is inferred. Available storeys: "+json.dumps(data.get("storeys",[]),ensure_ascii=False)
            if data.get("storeys_truncated"):
                summary+=" (storey list truncated)"
        elif data["mode"]=="count":
            summary=f'{data.get("match_count")} matching {data["entity_class"]} occurrences in {data["schema"]}.'
            if data.get("selected_storey"):
                summary+="\nSelected storey: "+json.dumps(data["selected_storey"],ensure_ascii=False)
                summary+="\nConflicting storey assignments excluded: "+str(data.get("ambiguous_storey_count",0))
        else:
            # Include bounded structured evidence rather than a model-generated interpretation.
            keys=("status","match_count","element","elements","properties","totals","missing_count","ambiguous_count","truncated","quantity_name","set_name","storeys","storeys_truncated","selected_storey","ambiguous_storey_count","declared_storeys","declared_quantities","quantities_truncated","local_geometry_extents_m","geometry_status","relationships")
            summary=json.dumps({k:data[k] for k in keys if k in data},ensure_ascii=False,indent=2)
            if len(summary)>14000:
                summary=json.dumps({k:data[k] for k in ("status","match_count","totals","missing_count","ambiguous_count") if k in data},ensure_ascii=False,indent=2)+"\nDetailed rows omitted due to chat response limit; inspect the model in BIM Models."
        limitations=data["limits"]
    else:
        raw=await _read_dxf(str(record["id"]),project_id,user)
        try:data=await run_in_threadpool(inspect_dxf_source,raw)
        except ValueError as exc:raise HTTPException(status_code=422,detail=str(exc)) from exc
        digest=data.pop("source_sha256")
        summary=json.dumps(data,ensure_ascii=False,indent=2)
        if len(summary)>14000:
            summary=json.dumps({k:data[k] for k in ("insunits","entity_count","layer_count","dimension_count","dimensions_not_reported")},indent=2)+"\nDetailed rows omitted due to chat response limit."
        limitations="Modelspace only. DIMENSION measurements use declared drawing units (INSUNITS); 0 means unspecified. Text overrides are evidence, not verified lengths. No scale, physical measurements or compliance inferred."
    answer=(f"Source: {record['name']} · version {record.get('version') or 1}\n"
        f"File ID: {record['id']}\nSHA-256: {digest}\n\n{summary}\n\nLimitations: {limitations}")
    return answer,str(record["id"]),digest
