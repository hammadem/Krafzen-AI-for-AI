"""Authenticated preview and confirm for explicit positioned native layouts."""
import hashlib
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.db.queries.file_queries import create_file, get_file
from app.routes.asbuilt_routes import _read_dxf
from app.db.queries.project_queries import get_project
from app.middlewares.auth import require_auth
from app.services.project_source_service import resolve_project_source
from app.services.activity_service import record_audit_event
from app.services.parametric_layout_service import LayoutSpec, build_layout_dxf
from app.services.layout_packing_service import PackingSpec, propose_packed_layout
from app.services.parametric_ifc_service import WallModelOptions
from app.utils.storage_service import storage_service

router = APIRouter(prefix="/cad/layouts", tags=["Native CAD Layouts"])


class PreviewLayout(BaseModel):
    project_id: UUID
    spec: LayoutSpec


class CreateLayout(PreviewLayout):
    job_id: UUID | None = None
    expected_spec_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_file_id: UUID | None = None
    expected_parent_sha256: str | None = Field(default=None,pattern=r"^[0-9a-f]{64}$")


async def _project(project_id, user):
    project = await get_project(str(project_id), user)
    if not project:
        raise HTTPException(status_code=404,detail="Project not found")
    if project.get("archived_at"):
        raise HTTPException(status_code=409,detail="Restore the project before generating CAD")
    if project.get("workspace_id"):
        raise HTTPException(status_code=503,detail="Organization CAD requires verified regional processing")


async def _build(spec):
    try:
        return await run_in_threadpool(build_layout_dxf,spec.model_dump())
    except ValueError as exc:
        # Service errors identify invalid geometry without exposing another user's data.
        raise HTTPException(status_code=422,detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503,detail="Native CAD layout could not be generated") from exc


async def _layout_source(file_id, user):
    source = await get_file(str(file_id), user)
    if not source or source.get("archived_at"):
        raise HTTPException(status_code=404,detail="Active layout not found")
    await _project(source["project_id"],user)
    meta=source.get("import_metadata")
    if not isinstance(meta,dict) or meta.get("generation_method")!="parametric_layout_v1":
        raise HTTPException(status_code=422,detail="Select a native parametric layout")
    raw=await _read_dxf(str(file_id),str(source["project_id"]),user)
    if hashlib.sha256(raw).hexdigest()!=meta.get("source_sha256"):
        raise HTTPException(status_code=409,detail="Layout source integrity mismatch")
    return source,meta


@router.get("/{file_id}/spec")
async def load_layout(file_id: UUID,user:dict=Depends(require_auth)):
    source,meta=await _layout_source(file_id,user)
    return {"file_id":str(file_id),"project_id":str(source["project_id"]),
            "version":int(source.get("version") or 1),"source_sha256":meta["source_sha256"],
            "spec":meta["spec"]}


class LayoutBrief(BaseModel):
    project_id: UUID
    command: str = Field(min_length=1,max_length=8000)


@router.post("/interpret")
async def interpret_layout(payload: LayoutBrief,user:dict=Depends(require_auth)):
    from app.services.layout_brief_service import parse_layout_brief
    await _project(payload.project_id,user)
    try:
        geometry=await run_in_threadpool(parse_layout_brief,payload.command)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Incomplete, unsupported or conflicting measured layout brief") from exc
    return {"geometry":geometry,"requires_confirmation":True,"mode":"local_explicit",
            "engineering_accuracy_verified":False}


class ArrangeLayout(BaseModel):
    project_id: UUID
    spec: PackingSpec


@router.post("/arrange")
async def arrange_layout(payload: ArrangeLayout,user:dict=Depends(require_auth)):
    await _project(payload.project_id,user)
    try:
        return await run_in_threadpool(propose_packed_layout,payload.spec.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)[:300]) from exc


@router.post("/preview")
async def preview_layout(payload: PreviewLayout,user:dict=Depends(require_auth)):
    await _project(payload.project_id,user)
    _,geometry=await _build(payload.spec)
    return {"geometry":geometry,"requires_confirmation":True}


@router.post("",status_code=201)
async def create_layout(payload: CreateLayout,user:dict=Depends(require_auth)):
    await _project(payload.project_id,user)
    project_id=str(payload.project_id)
    raw,geometry=await _build(payload.spec)
    if geometry["spec_sha256"]!=payload.expected_spec_sha256:
        raise HTTPException(status_code=409,detail="Specification changed; preview again before saving")
    parent=None
    if payload.parent_file_id:
        parent,meta=await _layout_source(payload.parent_file_id,user)
        if str(parent["project_id"])!=project_id:
            raise HTTPException(status_code=404,detail="Layout is not in destination project")
        if not payload.expected_parent_sha256 or payload.expected_parent_sha256!=meta["source_sha256"]:
            raise HTTPException(status_code=409,detail="Reload the original layout before saving a revision")
        geometry["parent_file_id"]=str(parent["id"])
        geometry["parent_source_sha256"]=meta["source_sha256"]
    elif payload.expected_parent_sha256:
        raise HTTPException(status_code=422,detail="Missing source layout")
    if len(raw)>25*1024*1024:
        raise HTTPException(status_code=413,detail="Generated DXF exceeds file limit")
    job_id=await resolve_project_source(user,project_id=project_id,job_id=payload.job_id)
    uid=str(user["user_id"])
    path=f"{uid}/{project_id}/generated/{job_id}/layout_{uuid4().hex}.dxf"
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    if region!="global":
        raise HTTPException(status_code=503,detail="Unexpected CAD storage region")
    try:
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(
            path=path,file=raw,file_options={"content-type":"application/dxf","upsert":"false"}))
    except Exception as exc:
        raise HTTPException(status_code=503,detail="CAD drawing storage unavailable") from exc
    geometry["source_sha256"]=hashlib.sha256(raw).hexdigest()
    try:
        record=await create_file({"job_id":job_id,"project_id":project_id,"bucket":bucket,"path":path,
            "file_type":"dxf","mime_type":"application/dxf","size_bytes":len(raw),
            "name":payload.spec.name.strip()+".dxf","import_metadata":geometry,"version":int(parent.get("version") or 1)+1 if parent else 1},user)
        if not record or record.get("error") or not record.get("id"):
            raise RuntimeError("Missing file metadata")
    except Exception as exc:
        try:
            await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
        except Exception:
            pass
        raise HTTPException(status_code=503,detail="CAD drawing could not be persisted") from exc
    try:
        await record_audit_event(action="cad.layout_generated",entity_type="file",entity_id=str(record["id"]),
            actor_user_id=uid,project_id=project_id,metadata={"generation_method":"parametric_layout_v1",
            "room_count":geometry["room_count"],"spec_sha256":geometry["spec_sha256"]})
    except Exception:
        pass
    return {"file":record,"geometry":geometry}


class SpaceIfcRequest(BaseModel):
    expected_source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    clear_height_m: float = Field(ge=1,le=20,allow_inf_nan=False)
    wall_options: WallModelOptions | None = None


@router.post("/{file_id}/space-ifc",status_code=201)
async def export_space_ifc(file_id:UUID,payload:SpaceIfcRequest,user:dict=Depends(require_auth)):
    from app.services.parametric_ifc_service import build_space_ifc
    source,meta=await _layout_source(file_id,user)
    if payload.expected_source_sha256!=meta["source_sha256"]:
        raise HTTPException(status_code=409,detail="Reload layout before exporting")
    try:
        raw,geometry=await run_in_threadpool(build_space_ifc,meta["spec"],payload.clear_height_m,payload.wall_options.model_dump() if payload.wall_options else None)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Invalid measured space specification") from exc
    except (ImportError,RuntimeError) as exc:
        raise HTTPException(status_code=503,detail="IFC authoring runtime unavailable") from exc
    project_id=str(source["project_id"])
    uid=str(user["user_id"])
    job_id=await resolve_project_source(user,project_id=project_id)
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    if region!="global":
        raise HTTPException(status_code=503,detail="Unexpected IFC storage region")
    path=f"{uid}/{project_id}/generated/{job_id}/spaces_{uuid4().hex}.ifc"
    geometry.update(source_sha256=hashlib.sha256(raw).hexdigest(),parent_file_id=str(file_id),
                    parent_source_sha256=meta["source_sha256"])
    try:
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(path=path,file=raw,
            file_options={"content-type":"application/octet-stream","upsert":"false"}))
    except Exception as exc:
        raise HTTPException(status_code=503,detail="IFC storage unavailable") from exc
    try:
        record=await create_file({"job_id":job_id,"project_id":project_id,"bucket":bucket,"path":path,
            "file_type":"ifc","mime_type":"application/octet-stream","size_bytes":len(raw),
            "name":meta["spec"]["name"]+(" - spaces and walls.ifc" if payload.wall_options else " - clear spaces.ifc"),"import_metadata":geometry,"version":1},user)
        if not record or not record.get("id") or record.get("error"):
            raise RuntimeError("IFC metadata unavailable")
    except Exception as exc:
        try:
            await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
        except Exception:
            pass
        raise HTTPException(status_code=503,detail="IFC persistence failed") from exc
    return {"file":record,"geometry":geometry}
