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
    m=re.fullmatch(r'/model properties ([0-9A-Za-z_$]{22}) in ('+token+r')',command,re.I)
    if m:
        return "ifc",json.loads(m[2]),ModelQuery(mode="properties",element_guid=m[1])
    raise ValueError('Use /drawing inspect "plan.dxf", /model count IfcWall in "model.ifc", /model elements IfcSpace in "model.ifc", or /model quantity IfcSpace "Qto_SpaceBaseQuantities" "NetFloorArea" in "model.ifc".')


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


async def answer_file_question(question,project_id,user):
    try:
        kind,name,request=parse_file_question(question)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Unsupported file query. Use /drawing inspect \"plan.dxf\" or /model count IfcWall in \"model.ifc\".") from exc
    # Exact user-facing file name, not an untrusted storage path.
    result=await run_in_threadpool(lambda:db.table("files").select("id,name,version,archived_at")
        .eq("project_id",project_id).eq("file_type",kind).eq("name",name)
        .is_("archived_at","null").limit(2).execute())
    rows=result.data or []
    if len(rows)!=1:
        raise HTTPException(status_code=409 if rows else 404,detail="Multiple matching active revisions; rename/select one in project files" if rows else "No active file with that exact name in this project")
    record=await get_file(str(rows[0]["id"]),user)
    if not record or str(record.get("project_id"))!=project_id or record.get("archived_at"):
        raise HTTPException(status_code=404,detail="Source file not found")
    if kind=="ifc":
        response=await query_ifc_source(UUID(str(record["id"])),request,user)
        if response["project_id"]!=project_id:
            raise HTTPException(status_code=404,detail="Source file not in project")
        data=response["result"]
        digest=response["source_sha256"]
        if data["mode"]=="count":
            summary=f'{data.get("match_count")} matching {data["entity_class"]} occurrences in {data["schema"]}.'
        else:
            # Include bounded structured evidence rather than a model-generated interpretation.
            keys=("status","match_count","element","elements","properties","totals","missing_count","ambiguous_count","truncated","quantity_name","set_name")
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
