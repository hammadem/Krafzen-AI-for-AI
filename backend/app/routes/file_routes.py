
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app.db.queries.file_queries import (
    archive_file,
    create_file,
    delete_file,
    get_file,
    get_files,
    get_signed_url,
    mark_revision_reviewed,
    restore_file,
    set_revision_approval,
    update_file,
)
from app.middlewares.auth import require_auth
from app.services.project_source_service import resolve_project_source
from app.models.file_model import FileCreate, FileResponse, FileUpdate
from app.services.import_service import import_document_for_job, import_dwg_for_job, import_dxf_for_job, import_ifc_for_job, import_revit_bridge_for_job
from app.services.notification_service import create_notification
from app.utils.logger import logger

router = APIRouter(prefix="/files", tags=["Files"])


async def _record_import_failure(user, error: HTTPException) -> None:
    # Do not record ownership/entitlement denials or untrusted file names and
    # project IDs. Only the caller receives a generic account-scoped outcome.
    if error.status_code not in {400, 413, 415, 422, 503}:
        return
    try:
        await create_notification(user_id=user["user_id"],notification_type="import_failed",
            message="A file import could not be completed. Review the import error and try again.",
            metadata={"http_status":error.status_code})
    except Exception:
        logger.warning("Import failure notification could not be saved")


class RevisionDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


@router.post("/", response_model=FileResponse, status_code=201)
async def create_file_route(
    file: FileCreate,
    user=Depends(require_auth)  # enforce authentication
):
    # Never register arbitrary customer-supplied bucket/path metadata.
    # A service-role storage client could otherwise sign another tenant's file.
    raise HTTPException(
        status_code=403,
        detail="Direct file metadata registration is disabled. Use /files/import-dxf.",
    )


@router.post("/import-dxf", response_model=FileResponse, status_code=201)
async def import_dxf_route(
    job_id: str | None = Form(None), project_id: str | None = Form(None),
    upload: UploadFile = File(...),
    user=Depends(require_auth),
):
    """Accept a DXF into a verified project/job after mandatory scanning."""
    try:
        if project_id or not job_id:
            job_id = await resolve_project_source(user, project_id=project_id, job_id=job_id)
        record = await import_dxf_for_job(job_id=job_id, upload=upload, user=user)
        await create_notification(
            user_id=user["user_id"], notification_type="import_completed",
            message="Imported and validated " + record["name"],
            project_id=record["project_id"], metadata={"file_id": record["id"]},
        )
        return record
    except HTTPException as exc:
        await _record_import_failure(user,exc)
        raise
    finally:
        await upload.close()


@router.post("/import-dwg", response_model=FileResponse, status_code=201)
async def import_dwg_route(job_id: str | None = Form(None), project_id: str | None = Form(None), upload: UploadFile = File(...), user=Depends(require_auth)):
    try:
        if project_id or not job_id:
            job_id = await resolve_project_source(user, project_id=project_id, job_id=job_id)
        record = await import_dwg_for_job(job_id=job_id, upload=upload, user=user)
        await create_notification(user_id=user["user_id"], notification_type="import_completed",
            message="DWG converted and validated as DXF: " + record["name"],
            project_id=record["project_id"], metadata={"file_id":record["id"]})
        return record
    except HTTPException as exc:
        await _record_import_failure(user,exc)
        raise
    finally:
        await upload.close()


@router.post("/import-ifc", response_model=FileResponse, status_code=201)
async def import_ifc_route(
    job_id: str | None = Form(None), project_id: str | None = Form(None),
    upload: UploadFile = File(...),
    user=Depends(require_auth),
):
    """Import scanned and parsed IFC models with stored BIM metadata."""
    try:
        if project_id or not job_id:
            job_id = await resolve_project_source(user, project_id=project_id, job_id=job_id)
        record = await import_ifc_for_job(job_id=job_id, upload=upload, user=user)
        await create_notification(
            user_id=user["user_id"], notification_type="import_completed",
            message="Imported and validated " + record["name"],
            project_id=record["project_id"], metadata={"file_id": record["id"]},
        )
        return record
    except HTTPException as exc:
        await _record_import_failure(user,exc)
        raise
    finally:
        await upload.close()


@router.post("/import-revit-bridge", response_model=FileResponse, status_code=201)
async def import_revit_bridge_route(job_id: str | None = Form(None), project_id: str | None = Form(None), source: UploadFile = File(...),
    upload: UploadFile = File(...), confirmed: bool = Form(...), user=Depends(require_auth)):
    try:
        if not confirmed:
            raise HTTPException(status_code=422, detail="Confirm the RVT and IFC source relationship")
        if project_id or not job_id:
            job_id = await resolve_project_source(user, project_id=project_id, job_id=job_id)
        record = await import_revit_bridge_for_job(job_id=job_id,source=source,upload=upload,user=user)
        await create_notification(user_id=user["user_id"],notification_type="import_completed",
            message="Revit-exported IFC imported: "+record["name"],project_id=record["project_id"],
            metadata={"file_id":record["id"]})
        return record
    except HTTPException as exc:
        await _record_import_failure(user,exc)
        raise
    finally:
        await source.close()
        await upload.close()


@router.post("/import-document", response_model=FileResponse, status_code=201)
async def import_document_route(
    job_id: str | None = Form(None), project_id: str | None = Form(None),
    upload: UploadFile = File(...),
    user=Depends(require_auth),
):
    """Import an authenticated, scanned and parsed project document."""
    try:
        if project_id or not job_id:
            job_id = await resolve_project_source(user, project_id=project_id, job_id=job_id)
        record = await import_document_for_job(job_id=job_id, upload=upload, user=user)
        await create_notification(
            user_id=user["user_id"], notification_type="import_completed",
            message="Imported and validated " + record["name"],
            project_id=record["project_id"], metadata={"file_id": record["id"]},
        )
        return record
    except HTTPException as exc:
        await _record_import_failure(user,exc)
        raise
    finally:
        await upload.close()


@router.get("/", response_model=list[FileResponse])
async def list_files(
    job_id: str = Query(..., description="Filter files by job_id"),
    user=Depends(require_auth)
):
    files = await get_files(job_id, user)
    return files


@router.get("/project/{project_id}", response_model=list[FileResponse])
async def list_project_files(project_id: str, offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(100, ge=1, le=100), user=Depends(require_auth)):
    """Canonical project-wide drawings, including legacy records with null project_id."""
    from uuid import UUID
    from fastapi.concurrency import run_in_threadpool
    from app.db.supabase_client import db
    from app.utils.validators import _user_owns_project
    try:
        project_id = str(UUID(project_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid project identifier") from exc
    if not await _user_owns_project(project_id, user["user_id"]):
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        result = await run_in_threadpool(lambda: db.table("files")
            .select("*,jobs!inner(project_id)").eq("jobs.project_id", project_id)
            .or_(f"project_id.is.null,project_id.eq.{project_id}")
            .is_("archived_at","null").order("created_at",desc=True)
            .order("id",desc=True).range(offset,offset+limit-1).execute())
        return [{**{k:v for k,v in row.items() if k!="jobs"}, "project_id":project_id}
                for row in result.data or []]
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Project drawings unavailable") from exc


@router.get("/capabilities")
async def import_runtime_capabilities(user=Depends(require_auth)):
    """Actual runtime checks; no claim that customer files have been processed."""
    import shutil
    from fastapi.concurrency import run_in_threadpool
    from app.services.scanner_readiness import scanner_status
    from app.services.dwg_converter_service import dwg_converter_service
    scanner=await run_in_threadpool(scanner_status)
    return {
        "scanner_prerequisites_detected":bool(scanner.get("scanner_binary_detected") and scanner.get("scanner_signature_metadata_current")),
        "private_scanner_self_test_verified":bool(scanner.get("private_scanner_verified")),
        "dwg_engine":dwg_converter_service.converter_type,
        "dwg_runtime_available":dwg_converter_service.is_configured(),
        "ocr_engine_detected":bool(shutil.which("tesseract")),
        "revit_native_conversion_available":False,
        "revit_ifc_bridge_implemented":True,
        "customer_upload_verified":False,
    }


@router.get("/{file_id}", response_model=FileResponse)
async def get_file_route(
    file_id: str,
    user=Depends(require_auth)
):
    file = await get_file(file_id, user)
    if not file:
        raise HTTPException(status_code=404, detail={"error": "File not found"})
    return file


@router.patch("/{file_id}", response_model=FileResponse)
async def update_file_route(
    file_id: str,
    updates: FileUpdate,
    user=Depends(require_auth)
):
    updated = await update_file(file_id, updates.model_dump(exclude_unset=True), user)
    if not updated or (isinstance(updated, dict) and updated.get("error")):
        raise HTTPException(status_code=400, detail={"error": updated.get("error", "File update failed") if updated else "File update failed"})
    return updated


@router.delete("/{file_id}")
async def delete_file_route(
    file_id: str,
    user=Depends(require_auth)
):
    deleted = await delete_file(file_id, user)
    if not deleted:
        raise HTTPException(status_code=400, detail={"error": "File deletion failed"})
    return {"message": "File deleted successfully"}


@router.post("/{file_id}/archive", response_model=FileResponse)
async def archive_file_route(
    file_id: str,
    user=Depends(require_auth)
):
    archived = await archive_file(file_id, user)
    if not archived:
        raise HTTPException(status_code=404, detail={"error": "File not found"})
    return archived


@router.post("/{file_id}/restore", response_model=FileResponse)
async def restore_file_route(
    file_id: str,
    user=Depends(require_auth)
):
    restored = await restore_file(file_id, user)
    if not restored:
        raise HTTPException(status_code=404, detail={"error": "File not found"})
    return restored


@router.post("/{file_id}/revision-decision", response_model=FileResponse)
async def set_revision_decision_route(
    file_id: str,
    request: RevisionDecisionRequest,
    user=Depends(require_auth),
):
    revision = await set_revision_approval(file_id, request.decision, user)
    if not revision:
        raise HTTPException(status_code=404, detail={"error": "Revision not found"})
    return revision


@router.post("/{file_id}/review", response_model=FileResponse)
async def mark_revision_reviewed_route(
    file_id: str,
    user=Depends(require_auth),
):
    revision = await mark_revision_reviewed(file_id, user)
    if not revision:
        raise HTTPException(status_code=404, detail={"error": "Revision not found"})
    return revision


@router.get("/{file_id}/bim-summary")
async def get_ifc_model_summary(
    file_id: str,
    user=Depends(require_auth),
):
    """Read only verified IFC summary saved at import, after ownership checks."""
    record = await get_file(file_id, user)
    if not record:
        raise HTTPException(status_code=404, detail="File not found")
    if str(record.get("file_type") or "").lower() != "ifc":
        raise HTTPException(status_code=415, detail="This file is not an IFC model")
    summary = record.get("import_metadata")
    if not isinstance(summary, dict) or summary.get("type") != "ifc":
        raise HTTPException(
            status_code=409,
            detail="This IFC file has no verified parsed metadata",
        )
    # Do not return storage URL, bucket, raw object bytes or user-controlled paths.
    return {"file_id": record["id"], "project_id": record["project_id"], "model": summary}


@router.get("/{file_id}/signed-url")
async def get_signed_url_route(
    file_id: str,
    user=Depends(require_auth)
):
    url = await get_signed_url(file_id, user)
    if not url:
        raise HTTPException(status_code=404, detail={"error": "Could not generate signed URL"})
    return {"signed_url": url, "expires_in": 3600}
