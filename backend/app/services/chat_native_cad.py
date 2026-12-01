"""Native measured CAD through the existing chat workspace.

No new screen, provider calls or schema migration. Source binding is recorded
in server-authored file metadata and the persisted preview hash. An image is
never used to infer the dimensions of a native drawing.
"""
import base64
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

from app.db.supabase_client import db
from app.db.queries.file_queries import create_file, get_file
from app.db.queries.project_queries import get_project
from app.routes.asbuilt_routes import _read_dxf
from app.services.project_source_service import resolve_project_source
from app.services.parametric_cad_service import build_room_dxf
from app.services.dxf_layer_viewer import inspect_drawing
from app.services.room_interpretation import parse_explicit_room
from app.services.cad_command_service import propose_room_edit
from app.services.chat_history_service import chat_history_service
from app.utils.storage_service import storage_service

NATIVE_PREFIX = "NATIVE MEASURED CAD — "
NATIVE_METHODS = {"parametric_room_v1","parametric_layout_v1","dxf_entity_revision_v1","dxf_opened_source_v1"}


def command_kind(command):
    """Reserve only explicit measured CAD commands; normal prompts stay unchanged."""
    text=command.strip()
    lower=text.lower()
    if lower.startswith("/open "):
        return "open",text[6:].strip()
    if lower.startswith("/entity "):
        return "entity",text[8:].strip()
    if lower.startswith("/cad "):
        inner=text[5:].strip()
        return ("layout" if inner.lower().startswith("layout ") else "create"),inner
    if lower.startswith("layout ") and ";" in text:
        return "layout",text
    if lower.startswith("/arrange "):
        return "arrange",text[9:].strip()
    if lower.startswith("/edit "):
        return "edit",text[6:].strip()
    if lower.startswith("room ") and " width " in lower and " length " in lower:
        return "create",text
    import re
    if re.match(r"(?:create|design|make) (?:a )?room (?:called|named) ",lower) or re.match(r"(?:create|design|make) (?:a )?\d+(?:\.\d+)? (?:by|x) \d",lower):
        return "create",text
    return None,None


def make_preview(raw, geometry):
    report=inspect_drawing(raw)
    x0,y0,x1,y1=report["bounds"]
    scale=min(850/max(x1-x0,1e-6),550/max(y1-y0,1e-6))
    cx,cy=(x0+x1)/2,(y0+y1)/2
    def pixel(p):return (500+(p[0]-cx)*scale,360-(p[1]-cy)*scale)
    image=Image.new("RGB",(1000,760),"white")
    draw=ImageDraw.Draw(image)
    try:
        label=ImageFont.truetype("DejaVuSans.ttf",20)
        small=ImageFont.truetype("DejaVuSans.ttf",16)
    except OSError:
        label=ImageFont.load_default(size=20);small=ImageFont.load_default(size=16)
    colors={"WALLS":"#172554","DOORS":"#047857","WINDOWS":"#0369a1","JAMBS":"#475569","NOTES":"#334155"}
    draw.text((25,24),"MEASURED CAD CONCEPT — REVIEW REQUIRED",font=label,fill="black")
    for layer in report["layers"]:
        color=colors.get(layer["name"],"#475569")
        for shape in layer["shapes"]:
            kind=shape["kind"]
            if kind=="poly":
                pts=[pixel(p) for p in shape["points"]]
                if shape["closed"]:pts.append(pts[0])
                draw.line(pts,fill=color,width=3)
            elif kind=="circle":
                x,y=pixel(shape["center"]);radius=shape["radius"]*scale
                draw.ellipse((x-radius,y-radius,x+radius,y+radius),outline=color,width=2)
            elif kind=="text":
                draw.text(pixel(shape["point"]),shape["text"],font=small,fill=color)
    caption=(f"{geometry['room_count']} rooms | total clear area {geometry['interior_clear_area_m2']:.3f} m²" if geometry.get("room_count") else f"Exterior: {geometry['exterior_width_m']:.3f} m × {geometry['exterior_length_m']:.3f} m | wall {geometry['wall_thickness_m']:.3f} m" if geometry.get("exterior_width_m") is not None else f"Source DXF: {report['entity_count']} entities | INSUNITS {report['insunits']}")
    draw.text((25,665),caption,font=label,fill="black")
    draw.text((25,700),"Partial XY preview. Native DXF contains exact geometry and dimension entities.",font=small,fill="black")
    draw.text((25,725),"Not a construction drawing or compliance approval.",font=small,fill="black")
    out=BytesIO()
    info=PngInfo()
    # Unique preview identity makes two otherwise identical revisions distinct.
    info.add_text("KrafzenSourceNonce",uuid4().hex)
    image.save(out,format="PNG",pnginfo=info)
    return "data:image/png;base64,"+base64.b64encode(out.getvalue()).decode("ascii")


async def owned_message(message_id,user):
    context=await chat_history_service.get_assistant_message_context(str(message_id),user["user_id"])
    if not context:
        raise HTTPException(status_code=404,detail="Saved drawing not found")
    result=await run_in_threadpool(lambda:db.table("chat_messages").select("id,session_id,image_url,content")
        .eq("id",str(message_id)).eq("session_id",context["session_id"]).limit(1).execute())
    rows=result.data or []
    if not rows or not rows[0].get("image_url"):
        raise HTTPException(status_code=404,detail="Saved drawing not found")
    return context,rows[0]


async def native_source(context,row,user):
    """Fail closed if native metadata, project, image or bytes do not agree."""
    if not str(row.get("content") or "").startswith(NATIVE_PREFIX):
        return None
    pid=context.get("project_id")
    if not pid:
        raise HTTPException(status_code=409,detail="Native drawing project link unavailable")
    project=await get_project(pid,user)
    if not project or project.get("workspace_id"):
        raise HTTPException(status_code=404,detail="Native drawing project unavailable")
    digest=sha256(row["image_url"].encode("utf-8")).hexdigest()
    result=await run_in_threadpool(lambda:db.table("files").select("*")
        .eq("project_id",pid).eq("file_type","dxf")
        .eq("import_metadata->>chat_session_id",context["session_id"])
        .eq("import_metadata->>chat_preview_sha256",digest).limit(2).execute())
    rows=result.data or []
    if len(rows)!=1 or rows[0].get("archived_at"):
        raise HTTPException(status_code=409,detail="Native drawing source is missing, archived or ambiguous")
    source=rows[0]
    meta=source.get("import_metadata") or {}
    if meta.get("generation_method") not in NATIVE_METHODS or meta.get("engineering_accuracy_verified") is not False or meta.get("requires_professional_review") is not True:
        raise HTTPException(status_code=409,detail="Native drawing provenance unavailable")
    raw=await _read_dxf(str(source["id"]),pid,user)
    if sha256(raw).hexdigest()!=meta.get("source_sha256"):
        raise HTTPException(status_code=409,detail="Native drawing integrity mismatch")
    return source,raw


async def previous_native_source(session_id,previous_image,user):
    history=await chat_history_service.get_session_messages(session_id,limit=100)
    messages=history.get("messages",[])
    for row in reversed(messages):
        if row.get("role")!="assistant" or not row.get("image_url"):
            continue
        if previous_image and row["image_url"]!=previous_image:
            continue
        context,record=await owned_message(row["id"],user)
        result=await native_source(context,record,user)
        if result is None:
            break
        return result[0]
    raise HTTPException(status_code=422,detail="Select a saved native measured room drawing before using /edit.")


async def create_chat_native(command_kind,command,session_id,project_id,user,previous_image=None):
    project=await get_project(project_id,user)
    if not project or project.get("archived_at") or project.get("workspace_id"):
        raise HTTPException(status_code=409,detail="An active personal project is required for native CAD")
    parent=None
    parent_hash=None
    try:
        if command_kind=="open":
            from app.services.chat_entity_commands import parse_open
            filename=parse_open(command)
            result=await run_in_threadpool(lambda:db.table("files").select("id").eq("project_id",project_id)
                .eq("file_type","dxf").eq("name",filename).is_("archived_at","null").limit(2).execute())
            rows=result.data or []
            if len(rows)!=1:
                raise HTTPException(status_code=409 if rows else 404,detail="Use the exact unique active project DXF filename")
            parent=await get_file(str(rows[0]["id"]),user)
            if not parent or str(parent.get("project_id"))!=project_id or parent.get("archived_at"):
                raise HTTPException(status_code=404,detail="Source drawing not found")
            raw=await _read_dxf(str(parent["id"]),project_id,user)
            parent_hash=sha256(raw).hexdigest()
            source_meta=parent.get("import_metadata") or {}
            if source_meta.get("generation_method") in NATIVE_METHODS and source_meta.get("source_sha256")==parent_hash:
                geometry={**source_meta}
            else:
                geometry={"type":"cad","generation_method":"dxf_opened_source_v1","engineering_accuracy_verified":False,
                    "requires_professional_review":True}
            geometry["source_name"]=filename
        elif command_kind=="entity":
            from app.services.chat_entity_commands import parse_entity_command
            from app.services.dxf_entity_editor import edit_dxf
            parent=await previous_native_source(session_id,previous_image,user)
            if str(parent["project_id"])!=project_id:
                raise HTTPException(status_code=404,detail="Source drawing not in current project")
            original=await _read_dxf(str(parent["id"]),project_id,user)
            parent_hash=sha256(original).hexdigest()
            if parent_hash!=parent["import_metadata"]["source_sha256"]:
                raise HTTPException(status_code=409,detail="Source drawing integrity mismatch")
            operation=parse_entity_command(command)
            raw,report,_=await run_in_threadpool(edit_dxf,original,operation)
            geometry={"type":"cad","generation_method":"dxf_entity_revision_v1","operation":operation,
                      "source_name":str(parent.get("name") or "Drawing.dxf"),
                      "engineering_accuracy_verified":False,"requires_professional_review":True,
                      "parametric_spec_invalidated":True,"insunits":report["insunits"]}
        elif command_kind=="layout":
            from app.services.layout_brief_service import parse_layout_brief
            from app.services.parametric_layout_service import build_layout_dxf
            candidate=await run_in_threadpool(parse_layout_brief,command)
            raw,geometry=await run_in_threadpool(build_layout_dxf,candidate["spec"])
        elif command_kind=="arrange":
            from app.services.layout_brief_service import parse_arrangement_brief
            from app.services.parametric_layout_service import build_layout_dxf
            candidate=await run_in_threadpool(parse_arrangement_brief,command)
            raw,geometry=await run_in_threadpool(build_layout_dxf,candidate["geometry"]["spec"])
            geometry["placement"]=candidate["placement"]
        elif command_kind=="edit":
            parent=await previous_native_source(session_id,previous_image,user)
            if str(parent["project_id"])!=project_id:
                raise HTTPException(status_code=404,detail="Source drawing not in current project")
            if parent["import_metadata"]["generation_method"]=="parametric_layout_v1":
                from app.services.layout_brief_service import revise_layout
                from app.services.parametric_layout_service import build_layout_dxf
                spec=await run_in_threadpool(revise_layout,parent["import_metadata"]["spec"],command)
                raw,geometry=await run_in_threadpool(build_layout_dxf,spec)
            elif parent["import_metadata"]["generation_method"]=="parametric_room_v1":
                spec,_=await run_in_threadpool(propose_room_edit,parent["import_metadata"],command)
                raw,geometry=await run_in_threadpool(lambda:build_room_dxf(name=spec["room_name"],
                    width_m=spec["exterior_width_m"],length_m=spec["exterior_length_m"],
                    wall_thickness_m=spec["wall_thickness_m"],openings=spec["openings"]))
            else:
                raise ValueError("Freeform drawing supports /entity commands, not parametric edits")
        else:
            spec,_=await run_in_threadpool(parse_explicit_room,command)
            raw,geometry=await run_in_threadpool(lambda:build_room_dxf(name=spec["room_name"],
                width_m=spec["exterior_width_m"],length_m=spec["exterior_length_m"],
                wall_thickness_m=spec["wall_thickness_m"],openings=spec["openings"]))
        preview=await run_in_threadpool(make_preview,raw,geometry)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Complete explicit measurements and supported geometry required. Use: room Kitchen width 12 ft length 10 ft wall 200 mm; door south at 1 m width 900 mm. For edits: /edit set width to 6 m.") from exc
    if len(raw)>25*1024*1024:
        raise HTTPException(status_code=413,detail="Native drawing exceeds size limit")
    geometry.update(source_sha256=sha256(raw).hexdigest(),chat_session_id=session_id,
        chat_preview_sha256=sha256(preview.encode("utf-8")).hexdigest())
    if parent:
        geometry.update(parent_file_id=str(parent["id"]),parent_source_sha256=parent_hash or parent["import_metadata"]["source_sha256"])
    job_id=await resolve_project_source(user,project_id=project_id)
    uid=str(user["user_id"])
    path=f"{uid}/{project_id}/generated/{job_id}/chat_{uuid4().hex}.dxf"
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    if region!="global":
        raise HTTPException(status_code=503,detail="Native CAD storage unavailable")
    try:
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(path=path,file=raw,
            file_options={"content-type":"application/dxf","upsert":"false"}))
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Native CAD storage unavailable") from exc
    try:
        record=await create_file({"job_id":job_id,"project_id":project_id,"bucket":bucket,"path":path,
            "file_type":"dxf","mime_type":"application/dxf","size_bytes":len(raw),
            "name":((geometry.get("source_name") or "Drawing.dxf").removesuffix(".dxf")[:100]+(" - opened" if command_kind=="open" else " - edited")+".dxf" if command_kind in ("open","entity") else (geometry.get("room_name") or geometry["spec"]["name"])+".dxf"),"import_metadata":geometry,
            "version":int(parent.get("version") or 1)+1 if parent else 1},user)
        if not record or not record.get("id") or record.get("error"):
            raise RuntimeError("Native drawing metadata unavailable")
    except Exception as exc:
        try:await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
        except Exception:pass
        raise HTTPException(status_code=503,detail="Native drawing persistence unavailable") from exc
    prefix=NATIVE_PREFIX+("Revision saved; original retained. " if parent else "Drawing saved. ")
    if command_kind in ("open","entity"):
        summary=NATIVE_PREFIX+("Source opened as a private byte-identical working copy. " if command_kind=="open" else "Entity revision saved; original retained. Parametric dimensions are no longer asserted. ")+f"Source: {geometry['source_name']}. Inspect actual layers and handles. Drawing units remain unchanged. Professional review required."
    elif geometry.get("room_count"):
        summary=prefix+f"{geometry['spec']['name']}: {geometry['room_count']} rooms, total clear area {geometry['interior_clear_area_m2']:.3f} m². "+geometry["limitations"]
        if geometry.get("placement"):
            summary+=" "+geometry["placement"]["limitations"]
        summary+=" Use /edit move room 1 to x 0 m y 0 m to revise placement. Use /ifc height 2.8 m to create a measured IFC clear-space model."
    else:
        summary=prefix+(
            f"{geometry['room_name']}: exterior {geometry['exterior_width_m']:.3f} × {geometry['exterior_length_m']:.3f} m; wall {geometry['wall_thickness_m']:.3f} m. "
            f"Clear area {geometry['interior_clear_area_m2']:.3f} m². "
            "Review geometry and dimensions before use. No compliance or engineering approval. "
            "Use /edit set width to 6 m (or length, wall thickness, opening commands) to create a revision.")
    return summary,preview


async def create_ifc_from_chat(command,session_id,project_id,user,previous_image=None):
    import re
    from app.services.cad_command_service import VALUE,metre
    from app.services.parametric_ifc_service import build_space_ifc
    from app.services.ifc_component_authoring import parse_component_clause, MAX_COMPONENTS
    if not isinstance(command,str) or len(command)>8000:
        raise HTTPException(status_code=422,detail="Use a measured IFC brief of at most 8000 characters")
    clauses=[c.strip() for c in command.strip().split(";")]
    match=re.fullmatch(r"/ifc height "+VALUE,clauses[0],re.I)
    if not match:
        raise HTTPException(status_code=422,detail="Use /ifc height 2.8 m; walls; door height 2.1 m; window sill 900 mm; window height 1.2 m")
    height=metre(match[1],match[2])
    options=None
    components=[]
    seen=set()
    for clause in clauses[1:]:
        if clause.lower()=="walls" and options is None:
            options={}
            continue
        item=re.fullmatch(r"(door height|window sill|window height) "+VALUE,clause,re.I)
        if item:
            if options is None or item[1].lower() in seen:
                raise HTTPException(status_code=422,detail="IFC walls and each opening height must be explicit")
            field=item[1].lower();seen.add(field)
            options[{"door height":"door_height_m","window sill":"window_sill_m","window height":"window_height_m"}[field]]=metre(item[2],item[3])
            continue
        try:
            if len(components)>=MAX_COMPONENTS:
                raise ValueError("Too many components")
            components.append(parse_component_clause(clause))
        except ValueError as exc:
            raise HTTPException(status_code=422,detail="Provide explicit component name, XYZ coordinates, dimensions and units; pipe and duct require axis and wall thickness") from exc
    parent=await previous_native_source(session_id,previous_image,user)
    if str(parent["project_id"])!=project_id or parent["import_metadata"].get("generation_method")!="parametric_layout_v1":
        raise HTTPException(status_code=422,detail="Select a saved measured multi-room layout for IFC authoring")
    meta=parent["import_metadata"]
    try:
        raw,geometry=await run_in_threadpool(build_space_ifc,meta["spec"],height,options,components)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Invalid or missing vertical measurements or component geometry for the selected layout") from exc
    except (ImportError,RuntimeError) as exc:
        raise HTTPException(status_code=503,detail="IFC authoring runtime unavailable") from exc
    if len(raw)>40*1024*1024:
        raise HTTPException(status_code=413,detail="IFC exceeds model size limit")
    job_id=await resolve_project_source(user,project_id=project_id)
    uid=str(user["user_id"])
    path=f"{uid}/{project_id}/generated/{job_id}/chat_{uuid4().hex}.ifc"
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    if region!="global":
        raise HTTPException(status_code=503,detail="IFC storage unavailable")
    geometry.update(source_sha256=sha256(raw).hexdigest(),parent_file_id=str(parent["id"]),
                    parent_source_sha256=meta["source_sha256"])
    try:
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(path=path,file=raw,
            file_options={"content-type":"application/octet-stream","upsert":"false"}))
    except Exception as exc:
        raise HTTPException(status_code=503,detail="IFC storage unavailable") from exc
    filename=meta["spec"]["name"]+" - "+("spaces and walls" if options is not None else "clear spaces")+(" with components" if components else "")+".ifc"
    try:
        record=await create_file({"job_id":job_id,"project_id":project_id,"bucket":bucket,"path":path,
            "file_type":"ifc","mime_type":"application/octet-stream","size_bytes":len(raw),
            "name":filename,"import_metadata":geometry,"version":1},user)
        if not record or not record.get("id") or record.get("error"):
            raise RuntimeError("IFC metadata unavailable")
    except Exception as exc:
        try:await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
        except Exception:pass
        raise HTTPException(status_code=503,detail="IFC persistence unavailable") from exc
    answer=(f"IFC4 model saved to the current project: {filename}\n"
        f"{geometry['space_count']} spaces, {geometry['wall_count']} wall solids, {geometry['opening_void_count']} opening voids. "
        f"Explicit components: {geometry['component_count']} ({geometry['component_counts']}). "
        f"Clear height {height:.3f} m. Source layout version {parent.get('version') or 1}.\n"
        f"File ID: {record['id']}\nSHA-256: {geometry['source_sha256']}\n"
        f"{geometry['limitations']}\nOpen this file in the existing BIM Models viewer or ask /model count IfcSpace in \"{filename}\".")
    return answer,str(record["id"]),geometry["source_sha256"]
