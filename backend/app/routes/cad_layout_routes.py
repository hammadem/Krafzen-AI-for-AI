"""Authenticated preview and confirm for explicit positioned native layouts."""
import hashlib
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.db.queries.file_queries import create_file
from app.db.queries.job_queries import get_job
from app.db.queries.project_queries import get_project
from app.middlewares.auth import require_auth
from app.services.activity_service import record_audit_event
from app.services.parametric_layout_service import LayoutSpec, build_layout_dxf
from app.utils.storage_service import storage_service

router = APIRouter(prefix="/cad/layouts", tags=["Native CAD Layouts"])


class PreviewLayout(BaseModel):
    project_id: UUID
    spec: LayoutSpec


class CreateLayout(PreviewLayout):
    job_id: UUID
    expected_spec_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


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


@router.post("/preview")
async def preview_layout(payload: PreviewLayout,user:dict=Depends(require_auth)):
    await _project(payload.project_id,user)
    _,geometry=await _build(payload.spec)
    return {"geometry":geometry,"requires_confirmation":True}


@router.post("",status_code=201)
async def create_layout(payload: CreateLayout,user:dict=Depends(require_auth)):
    await _project(payload.project_id,user)
    project_id,job_id=str(payload.project_id),str(payload.job_id)
    job=await get_job(job_id,user)
    if not job or str(job.get("project_id") or "")!=project_id:
        raise HTTPException(status_code=404,detail="Project job not found")
    raw,geometry=await _build(payload.spec)
    if geometry["spec_sha256"]!=payload.expected_spec_sha256:
        raise HTTPException(status_code=409,detail="Specification changed; preview again before saving")
    if len(raw)>25*1024*1024:
        raise HTTPException(status_code=413,detail="Generated DXF exceeds file limit")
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
            "name":payload.spec.name.strip()+".dxf","import_metadata":geometry,"version":1},user)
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
