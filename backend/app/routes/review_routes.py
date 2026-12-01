"""Project- and drawing-bound review markup workflow for verified DXF imports."""
import asyncio
from typing import Literal
from uuid import UUID, uuid4
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.db.queries.file_queries import get_file, create_file
from app.services.project_source_service import resolve_project_source
from app.services.dxf_entity_editor import EditOperation, edit_dxf
from app.utils.storage_service import storage_service
from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.routes.asbuilt_routes import _owned_project, _read_dxf
from app.services.dxf_preview_service import render_dxf_preview
from app.services.review_pdf_service import build_review_pdf
from app.services.dxf_review_findings import inspect_dxf_review
from app.services.engineering_activity import saved_with_activity,record_engineering_activity

router = APIRouter(prefix="/reviews", tags=["Reviews and Redlines"])


class NewRedline(BaseModel):
    kind: Literal["comment", "line", "arrow", "rectangle", "highlight"]
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    x2: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    y2: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    comment: str = Field(min_length=1, max_length=2000)
    severity: Literal["info", "low", "medium", "high", "critical"] = "info"

class ReviewDecision(BaseModel):
    status: Literal["open", "resolved"]


async def _owned_dxf_record(file_id: str, user: dict) -> dict:
    record = await get_file(file_id, user)
    if not record:
        raise HTTPException(status_code=404, detail="Drawing not found")
    project_id = str(record.get("project_id") or "")
    await _owned_project(project_id, user)
    if str(record.get("file_type") or "").lower() != "dxf":
        raise HTTPException(status_code=415, detail="Only imported DXF drawings support redlines")
    return record


@router.get("/files/{file_id}/preview.svg")
async def drawing_preview(file_id: UUID, user: dict = Depends(require_auth)):
    record = await _owned_dxf_record(str(file_id), user)
    raw = await _read_dxf(str(file_id), str(record["project_id"]), user)
    try:
        rendered = await asyncio.wait_for(
            run_in_threadpool(render_dxf_preview, raw), timeout=30
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail="DXF preview timed out") from exc
    return Response(
        content=rendered,
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.get("/files/{file_id}/layers")
async def drawing_layers(file_id: UUID, user: dict = Depends(require_auth)):
    from app.services.dxf_layer_viewer import inspect_drawing
    record = await _owned_dxf_record(str(file_id), user)
    raw = await _read_dxf(str(file_id), str(record["project_id"]), user)
    try:
        data = await asyncio.wait_for(run_in_threadpool(inspect_drawing, raw), timeout=30)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail="Drawing inspection timed out") from exc
    return {**data, "file_id":str(file_id), "version":int(record.get("version") or 1)}


class DrawingEditRequest(BaseModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: EditOperation
    expected_edit_sha256: str | None = Field(default=None,pattern=r"^[0-9a-f]{64}$")


async def _prepare_drawing_edit(file_id, payload, user):
    source=await _owned_dxf_record(str(file_id),user)
    if source.get("archived_at"):
        raise HTTPException(status_code=409,detail="Restore drawing before editing")
    pid=str(source["project_id"])
    project=await _owned_project(pid,user)
    if project.get("archived_at"):
        raise HTTPException(status_code=409,detail="Restore project before editing")
    raw=await _read_dxf(str(file_id),pid,user)
    if sha256(raw).hexdigest()!=payload.source_sha256:
        raise HTTPException(status_code=409,detail="Drawing changed; reopen it before editing")
    try:
        result,preview,digest=await asyncio.wait_for(run_in_threadpool(edit_dxf,raw,payload.operation.model_dump(exclude_none=True)),timeout=30)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)[:300]) from exc
    except (TimeoutError,RuntimeError) as exc:
        raise HTTPException(status_code=503,detail="Native entity edit unavailable") from exc
    return source,result,preview,digest


@router.post("/files/{file_id}/entity-edit/preview")
async def preview_entity_edit(file_id: UUID,payload: DrawingEditRequest,user:dict=Depends(require_auth)):
    _,_,preview,digest=await _prepare_drawing_edit(file_id,payload,user)
    return {"file_id":str(file_id),"edit_sha256":digest,"drawing":preview,"requires_confirmation":True}


@router.post("/files/{file_id}/entity-edit",status_code=201)
async def save_entity_edit(file_id: UUID,payload: DrawingEditRequest,user:dict=Depends(require_auth)):
    source,raw,preview,digest=await _prepare_drawing_edit(file_id,payload,user)
    if payload.expected_edit_sha256!=digest:
        raise HTTPException(status_code=409,detail="Preview the current edit before saving")
    pid=str(source["project_id"])
    uid=str(user["user_id"])
    job_id=await resolve_project_source(user,project_id=pid)
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    if region!="global":
        raise HTTPException(status_code=503,detail="Unexpected drawing storage region")
    path=f"{uid}/{pid}/generated/{job_id}/edited_{uuid4().hex}.dxf"
    meta={"type":"cad","generation_method":"dxf_entity_revision_v1","source_sha256":sha256(raw).hexdigest(),
          "parent_file_id":str(file_id),"parent_source_sha256":payload.source_sha256,
          "operation":payload.operation.model_dump(exclude_none=True),"insunits":preview["insunits"],
          "parametric_spec_invalidated":True,"engineering_accuracy_verified":False,"requires_professional_review":True}
    try:
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(path=path,file=raw,file_options={"content-type":"application/dxf","upsert":"false"}))
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Edited drawing storage unavailable") from exc
    try:
        record=await create_file({"job_id":job_id,"project_id":pid,"bucket":bucket,"path":path,
            "file_type":"dxf","mime_type":"application/dxf","size_bytes":len(raw),
            "name":str(source.get("name") or "Drawing").removesuffix(".dxf")[:100]+" - edited.dxf",
            "import_metadata":meta,"version":int(source.get("version") or 1)+1},user)
        if not record or not record.get("id") or record.get("error"):
            raise RuntimeError("Edited drawing metadata unavailable")
    except Exception as exc:
        try:
            await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
        except Exception:
            pass
        raise HTTPException(status_code=503,detail="Edited drawing could not be persisted") from exc
    return {"file":record,"geometry":meta}


@router.get("/files/{file_id}/findings")
async def drawing_findings(file_id: UUID, user: dict = Depends(require_auth)):
    record = await _owned_dxf_record(str(file_id), user)
    raw = await _read_dxf(str(file_id), str(record["project_id"]), user)
    try:
        report = await asyncio.wait_for(run_in_threadpool(inspect_dxf_review, raw), timeout=30)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail="Drawing review timed out") from exc
    audited=await record_engineering_activity(user,record,action="review.screen_completed",entity_type="file",file_id=file_id,metadata={"source_sha256":report["source_sha256"],"finding_count":report["finding_count"],"file_version":int(record.get("version") or 1)})
    return {**report, "file_id": str(file_id), "file_version": int(record.get("version") or 1),"audit_recorded":audited}


@router.get("/files/{file_id}/redlines")
async def list_drawing_redlines(
    file_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    user: dict = Depends(require_auth),
):
    record = await _owned_dxf_record(str(file_id), user)
    try:
        response = await run_in_threadpool(
            lambda: db.table("drawing_redlines")
            .select("*")
            .eq("file_id", str(file_id))
            .eq("project_id", str(record["project_id"]))
            .eq("created_by", user["user_id"])
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Drawing redlines are unavailable") from exc
    return response.data if response and response.data else []


@router.post("/files/{file_id}/redlines", status_code=201)
async def create_drawing_redline(
    file_id: UUID,
    payload: NewRedline,
    user: dict = Depends(require_auth),
):
    if payload.kind != "comment" and (payload.x2 is None or payload.y2 is None):
        raise HTTPException(status_code=422, detail="A drawing shape needs two endpoints")
    if not payload.comment.strip():
        raise HTTPException(status_code=422, detail="A review comment is required")
    record = await _owned_dxf_record(str(file_id), user)
    row = {
        "project_id": str(record["project_id"]),
        "file_id": str(file_id),
        "file_version": int(record.get("version") or 1),
        "created_by": user["user_id"],
        **payload.model_dump(),
        "status": "open",
    }
    try:
        response = await run_in_threadpool(
            lambda: db.table("drawing_redlines").insert(row).execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not save redline") from exc
    if not response or not response.data:
        raise HTTPException(status_code=503, detail="Redline was not saved")
    return await saved_with_activity(user,response.data[0],action="redline.created",entity_type="redline",file_id=file_id,metadata={"severity":payload.severity,"kind":payload.kind,"file_version":row["file_version"]})


@router.patch("/redlines/{redline_id}")
async def update_redline_status(
    redline_id: UUID,
    payload: ReviewDecision,
    user: dict = Depends(require_auth),
):
    try:
        lookup = await run_in_threadpool(
            lambda: db.table("drawing_redlines")
            .select("*")
            .eq("id", str(redline_id))
            .eq("created_by", user["user_id"])
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Redline lookup unavailable") from exc
    record = lookup.data if lookup else None
    if not record:
        raise HTTPException(status_code=404, detail="Redline not found")
    await _owned_dxf_record(str(record["file_id"]), user)
    if record["status"] == payload.status:
        return record
    try:
        updated = await run_in_threadpool(
            lambda: db.table("drawing_redlines")
            .update({"status": payload.status})
            .eq("id", str(redline_id))
            .eq("created_by", user["user_id"])
            .eq("status", record["status"])
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Redline status update unavailable") from exc
    if not updated or not updated.data:
        raise HTTPException(status_code=409, detail="Redline status changed concurrently")
    return await saved_with_activity(user,updated.data[0],action="redline.status_changed",entity_type="redline",file_id=record["file_id"],metadata={"previous_status":record["status"],"updated_status":payload.status})

@router.get("/files/{file_id}/marked-up.pdf")
async def export_drawing_review(file_id: UUID, user: dict = Depends(require_auth)):
    record = await _owned_dxf_record(str(file_id), user)
    marks = await run_in_threadpool(lambda: db.table("drawing_redlines").select("*")
        .eq("file_id", str(file_id)).eq("project_id", str(record["project_id"]))
        .eq("created_by", user["user_id"]).order("created_at").limit(201).execute())
    if not marks or marks.data is None:
        raise HTTPException(status_code=503, detail="Redline register unavailable")
    raw = await _read_dxf(str(file_id), str(record["project_id"]), user)
    try:
        result = await asyncio.wait_for(run_in_threadpool(build_review_pdf, raw, record, marks.data), timeout=30)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail="Review export timed out") from exc
    audited=await record_engineering_activity(user,record,action="report.review_generated",entity_type="file",file_id=file_id,metadata={"format":"pdf","redline_count":len(marks.data)})
    return Response(content=result, media_type="application/pdf", headers={
        "X-Krafzen-Audit-Recorded":str(audited).lower(),
        "Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
        "Content-Disposition": f'attachment; filename="review-{file_id}.pdf"',
    })
