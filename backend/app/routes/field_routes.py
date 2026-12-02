"""Authenticated, project-owned field inspections and corrective action workflow.

This is a real persisted observation log, not fabricated sensor readings,
AI field certification, photo evidence or automated issue assignment.
"""
from datetime import UTC, datetime, date
from uuid import uuid4

from fastapi import File, Response, UploadFile
from app.services.field_evidence_service import (
    MAX_PHOTO_BYTES, generate_field_report_pdf, sanitized_photo_bytes,
)
from app.utils.storage_service import storage_service

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.services.engineering_activity import saved_with_activity,record_engineering_activity
from app.routes.asbuilt_routes import _owned_project

router = APIRouter(prefix="/field", tags=["Field Inspections"])

Discipline = Literal["architecture","structural","mechanical","electrical","plumbing","site","other"]
Severity = Literal["low","medium","high","critical"]
FieldStatus = Literal["open","in_progress","resolved","verified"]


class NewFieldInspection(BaseModel):
    project_id: UUID
    title: str = Field(min_length=3, max_length=180)
    description: str = Field(min_length=1, max_length=4000)
    location_label: str | None = Field(default=None, max_length=250)
    discipline: Discipline = "other"
    severity: Severity = "medium"


async def _writable_project(project_id: str, user: dict) -> dict:
    project = await _owned_project(project_id, user)
    if project.get("archived_at"):
        raise HTTPException(status_code=409, detail="Restore project before changing field observations")
    return project


class FieldStatusChange(BaseModel):
    status: FieldStatus


@router.post("/inspections", status_code=201)
async def create_field_inspection(
    payload: NewFieldInspection,
    user: dict = Depends(require_auth),
):
    await _writable_project(str(payload.project_id), user)
    if not payload.title.strip() or not payload.description.strip():
        raise HTTPException(status_code=422, detail="Title and observation must contain text")
    row = {
        **payload.model_dump(mode="json"),
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "created_by": user["user_id"],
        "status": "open",
    }
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_inspections").insert(row).execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field observation could not be saved") from exc
    if not response or not response.data:
        raise HTTPException(status_code=503, detail="Field observation was not saved")
    return await saved_with_activity(user,response.data[0],action="field.observation_created",entity_type="field_inspection",metadata={"status":response.data[0]["status"]})


@router.get("/projects/{project_id}/inspections")
async def list_field_inspections(
    project_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    user: dict = Depends(require_auth),
):
    await _owned_project(str(project_id), user)
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_inspections")
            .select("*")
            .eq("project_id", str(project_id))
            .eq("created_by", user["user_id"])
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field inspection history is unavailable") from exc
    return response.data if response and response.data else []


@router.patch("/inspections/{inspection_id}/status")
async def update_field_inspection(
    inspection_id: UUID,
    payload: FieldStatusChange,
    user: dict = Depends(require_auth),
):
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_inspections")
            .select("*")
            .eq("id", str(inspection_id))
            .eq("created_by", user["user_id"])
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field inspection lookup failed") from exc
    record = response.data if response else None
    if not record:
        raise HTTPException(status_code=404, detail="Inspection not found")
    await _writable_project(str(record["project_id"]), user)
    current = str(record["status"])
    if payload.status == current:
        return record
    # Verified is a human action after resolution, never an automatic status.
    transition = {
        "open": {"in_progress", "resolved"},
        "in_progress": {"open", "resolved"},
        "resolved": {"open", "verified"},
        "verified": {"open"},
    }
    if payload.status not in transition.get(current, set()):
        raise HTTPException(status_code=409, detail="Invalid inspection status transition")
    resolved_at = (record.get("resolved_at") or datetime.now(UTC).isoformat()) if payload.status in {"resolved", "verified"} else None
    updates = {
        "status": payload.status,
        "updated_at": datetime.now(UTC).isoformat(),
        "resolved_at": resolved_at,
    }
    try:
        updated = await run_in_threadpool(
            lambda: db.table("field_inspections")
            .update(updates)
            .eq("id", str(inspection_id))
            .eq("created_by", user["user_id"])
            .eq("status", current)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not update inspection") from exc
    if not updated or not updated.data:
        raise HTTPException(status_code=409, detail="Inspection was changed concurrently")
    return await saved_with_activity(user,updated.data[0],action="field.status_changed",entity_type="field_inspection",metadata={"previous_status":current,"updated_status":updated.data[0]["status"]})


async def _owned_field_inspection(inspection_id: str, user: dict) -> dict:
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_inspections")
            .select("*")
            .eq("id", inspection_id)
            .eq("created_by", user["user_id"])
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field inspection record unavailable") from exc
    observation = response.data if response else None
    if not observation:
        raise HTTPException(status_code=404, detail="Field inspection not found")
    await _owned_project(str(observation["project_id"]), user)
    return observation


class FieldObservationNote(BaseModel):
    kind: Literal["comment","corrective_action","progress_update"]
    body: str = Field(min_length=1,max_length=4000)
    due_date: date | None = None


@router.post("/inspections/{inspection_id}/notes", status_code=201)
async def create_field_observation_note(
    inspection_id: UUID, payload: FieldObservationNote, user: dict = Depends(require_auth),
):
    inspection = await _owned_field_inspection(str(inspection_id), user)
    project = await _owned_project(str(inspection["project_id"]), user)
    if project.get("archived_at"):
        raise HTTPException(status_code=409, detail="Restore project before adding observation notes")
    if not payload.body.strip() or (payload.due_date and payload.kind != "corrective_action"):
        raise HTTPException(status_code=422, detail="Enter a note; due dates apply only to corrective actions")
    row = {**payload.model_dump(mode="json"), "body": payload.body.strip(),
           "inspection_id":str(inspection_id), "created_by":user["user_id"]}
    try:
        response = await run_in_threadpool(lambda: db.table("field_observation_notes").insert(row).execute())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Observation note could not be saved") from exc
    if not response or not response.data:
        raise HTTPException(status_code=503, detail="Observation note not saved")
    return await saved_with_activity(user,response.data[0],action="field.note_created",entity_type="field_note",project_id=inspection["project_id"],metadata={"inspection_id":str(inspection_id)})


@router.get("/inspections/{inspection_id}/notes")
async def list_field_observation_notes(
    inspection_id: UUID, limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000), user: dict = Depends(require_auth),
):
    await _owned_field_inspection(str(inspection_id), user)
    try:
        response = await run_in_threadpool(lambda: db.table("field_observation_notes").select("*")
            .eq("inspection_id",str(inspection_id)).eq("created_by",user["user_id"])
            .order("created_at",desc=True).order("id",desc=True).range(offset,offset+limit-1).execute())
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Observation notes unavailable") from exc
    if response is None or response.data is None:
        raise HTTPException(status_code=503, detail="Observation notes unavailable")
    return response.data


@router.post("/inspections/{inspection_id}/photos", status_code=201)
async def upload_field_photo(
    inspection_id: UUID,
    photo: UploadFile = File(...),
    user: dict = Depends(require_auth),
):
    """Scan, remove EXIF/GPS, save private photo evidence for a real observation."""
    try:
        inspection = await _owned_field_inspection(str(inspection_id), user)
        await _writable_project(str(inspection["project_id"]), user)
        filename = photo.filename or ""
        if not filename or "/" in filename or chr(92) in filename or "." not in filename:
            raise HTTPException(status_code=415, detail="Invalid photo filename")
        extension = filename.rsplit(".", 1)[-1].lower()
        data = await photo.read(MAX_PHOTO_BYTES + 1)
        sanitized, metadata = await run_in_threadpool(
            sanitized_photo_bytes, data, extension
        )
        user_id = str(user["user_id"])
        project_id = str(inspection["project_id"])
        storage_path = (
            f"{user_id}/{project_id}/field/{inspection_id}/photo_{uuid4().hex}.jpg"
        )
        client, bucket, region = storage_service.resolve_target_bucket_and_client(None)
        if region != "global":
            raise HTTPException(status_code=503, detail="Regional photo storage is unavailable")
        try:
            await run_in_threadpool(
                lambda: client.storage.from_(bucket).upload(
                    path=storage_path, file=sanitized,
                    file_options={"content-type": "image/jpeg", "upsert": "false"},
                )
            )
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Private field photo upload failed") from exc

        row = {
            "project_id": project_id,
            "inspection_id": str(inspection_id),
            "created_by": user_id,
            "bucket": bucket,
            "path": storage_path,
            "mime_type": "image/jpeg",
            "size_bytes": len(sanitized),
            "source_metadata": metadata,
        }
        try:
            response = await run_in_threadpool(
                lambda: db.table("field_photos").insert(row).execute()
            )
            if not response or not response.data:
                raise RuntimeError("Field photo metadata was not persisted")
        except Exception as exc:
            try:
                await run_in_threadpool(
                    lambda: client.storage.from_(bucket).remove([storage_path])
                )
            except Exception:
                pass
            raise HTTPException(status_code=503, detail="Field photo could not be saved") from exc
        return await saved_with_activity(user,response.data[0],action="field.photo_added",entity_type="field_photo",metadata={"inspection_id":str(inspection_id)})
    finally:
        await photo.close()


@router.get("/inspections/{inspection_id}/photos")
async def list_field_photos(
    inspection_id: UUID,
    user: dict = Depends(require_auth),
):
    inspection = await _owned_field_inspection(str(inspection_id), user)
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_photos")
            .select("id,inspection_id,project_id,mime_type,size_bytes,created_at,source_metadata")
            .eq("inspection_id", str(inspection_id))
            .eq("project_id", str(inspection["project_id"]))
            .eq("created_by", user["user_id"])
            .order("created_at", desc=False)
            .limit(100)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field photo history unavailable") from exc
    return response.data if response and response.data else []


@router.get("/photos/{photo_id}/signed-url")
async def get_field_photo_signed_url(
    photo_id: UUID,
    user: dict = Depends(require_auth),
):
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_photos")
            .select("*")
            .eq("id", str(photo_id))
            .eq("created_by", user["user_id"])
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field photo lookup unavailable") from exc
    photo = response.data if response else None
    if not photo:
        raise HTTPException(status_code=404, detail="Field photo not found")
    await _owned_field_inspection(str(photo["inspection_id"]), user)
    project_id = str(photo["project_id"])
    user_id = str(user["user_id"])
    expected = f"{user_id}/{project_id}/field/{photo['inspection_id']}/"
    path = photo.get("path")
    client, bucket, region = storage_service.resolve_target_bucket_and_client(None)
    if (
        region != "global" or photo.get("bucket") != bucket
        or not isinstance(path, str) or not path.startswith(expected)
        or not path.endswith(".jpg") or chr(92) in path
        or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        raise HTTPException(status_code=409, detail="Unsafe field photo storage reference")
    try:
        signed = await run_in_threadpool(
            lambda: client.storage.from_(bucket).create_signed_url(path, 900)
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field photo signing unavailable") from exc
    url = signed.get("signedURL") or signed.get("signed_url") or signed.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise HTTPException(status_code=503, detail="Private field photo URL unavailable")
    return {"signed_url": url, "expires_in": 900}


class FieldVisualRequest(BaseModel):
    consent_external_processing: bool = False
    drawing_file_id: UUID | None = None


@router.post("/photos/{photo_id}/visual-observations",status_code=201)
async def analyze_field_photo(photo_id: UUID,payload: FieldVisualRequest,user:dict=Depends(require_auth)):
    import asyncio
    import json
    from hashlib import sha256
    from app.core.config import settings
    from app.routes.asbuilt_routes import _read_dxf
    from app.services.field_visual_candidates import resized_photo,propose_field_observations
    from app.services.chat_native_cad import make_preview
    if not payload.consent_external_processing:
        raise HTTPException(status_code=422,detail="Explicit consent to external processing is required")
    if not settings.GEMINI_ALLOW_PAID_FIELD_INTERPRETATION or not settings.GEMINI_API_KEY:
        raise HTTPException(status_code=503,detail="External field interpretation is not enabled")
    try:
        response=await run_in_threadpool(lambda:db.table("field_photos").select("*")
            .eq("id",str(photo_id)).eq("created_by",user["user_id"]).maybe_single().execute())
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Field photo lookup unavailable") from exc
    photo=response.data if response else None
    if not photo:raise HTTPException(status_code=404,detail="Field photo not found")
    inspection=await _owned_field_inspection(str(photo["inspection_id"]),user)
    pid=str(inspection["project_id"])
    await _writable_project(pid,user)
    meta=photo.get("source_metadata") or {}
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    path=photo.get("path")
    expected=f"{user['user_id']}/{pid}/field/{inspection['id']}/"
    if (str(photo.get("project_id"))!=pid or region!="global" or photo.get("bucket")!=bucket
        or not isinstance(path,str) or not path.startswith(expected) or not path.endswith(".jpg")
        or chr(92) in path or any(p in ("",".","..") for p in path.split("/"))
        or meta.get("malware_scan_completed") is not True or meta.get("exif_gps_removed") is not True
        or not 0<int(photo.get("size_bytes") or 0)<=MAX_PHOTO_BYTES):
        raise HTTPException(status_code=409,detail="Unverified field photo evidence")
    try:
        raw=await run_in_threadpool(lambda:client.storage.from_(bucket).download(path))
        photo_part=await run_in_threadpool(resized_photo,raw,meta.get("stored_sha256"))
        drawing_part=None;drawing_hash=None
        if payload.drawing_file_id:
            drawing=await _read_dxf(str(payload.drawing_file_id),pid,user)
            drawing_hash=sha256(drawing).hexdigest()
            preview=await run_in_threadpool(make_preview,drawing,{})
            drawing_part={"inlineData":{"mimeType":"image/png","data":preview.split(",",1)[1]}}
        result=await asyncio.wait_for(propose_field_observations(photo_part,drawing_part),timeout=90)
    except HTTPException:raise
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Source identity or candidate validation failed") from exc
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Visual observation provider unavailable") from exc
    # Recheck ownership and archive state immediately before storing a candidate.
    # A candidate never changes the inspection severity or resolution status.
    evidence={"photo_id":str(photo_id),"photo_sha256":meta["stored_sha256"],
        "drawing_file_id":str(payload.drawing_file_id) if payload.drawing_file_id else None,
        "drawing_sha256":drawing_hash,"provider_model":settings.GEMINI_MODEL,
        "engineering_defect_confirmed":False,"physical_registration_verified":False,
        "requires_professional_review":True,"candidate":result}
    body="AI VISUAL CANDIDATE - NOT A VERIFIED DEFECT OR MEASUREMENT. "+json.dumps(evidence,ensure_ascii=False,separators=(",",":"))
    if len(body)>4000:raise HTTPException(status_code=422,detail="Candidate exceeds saved note budget")
    saved=await create_field_observation_note(UUID(str(inspection["id"])),FieldObservationNote(kind="progress_update",body=body),user)
    return {"note_id":saved["id"],"evidence":evidence,"audit_recorded":saved.get("audit_recorded",False)}


@router.get("/projects/{project_id}/report.pdf")
async def get_field_project_report_pdf(
    project_id: UUID,
    user: dict = Depends(require_auth),
):
    """Generate a real PDF only from persisted, owned site observations."""
    project_id_str = str(project_id)
    await _owned_project(project_id_str, user)
    try:
        response = await run_in_threadpool(
            lambda: db.table("field_inspections")
            .select("*")
            .eq("project_id", project_id_str)
            .eq("created_by", user["user_id"])
            .order("created_at", desc=False)
            .limit(201)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Cannot load report observations") from exc
    if response is None or response.data is None:
        raise HTTPException(status_code=503, detail="Cannot load report observations")
    rows = response.data
    if len(rows) > 200:
        raise HTTPException(
            status_code=409,
            detail="Report exceeds 200 observations; use scoped reporting",
        )
    # Attach saved comments, corrective actions and photo evidence metadata.
    # Never retrieve private image bytes or signed URLs for this report.
    inspection_ids = [str(row["id"]) for row in rows]
    notes_by_id = {key: [] for key in inspection_ids}
    photos_by_id = {key: [] for key in inspection_ids}
    if inspection_ids:
        try:
            for start in range(0, len(inspection_ids), 50):
                batch = inspection_ids[start:start + 50]
                notes = await run_in_threadpool(lambda: db.table("field_observation_notes")
                    .select("id,inspection_id,kind,body,due_date,created_at")
                    .eq("created_by", user["user_id"]).in_("inspection_id", batch)
                    .order("created_at").order("id").limit(501).execute())
                photos = await run_in_threadpool(lambda: db.table("field_photos")
                    .select("id,inspection_id,created_at,source_metadata")
                    .eq("created_by", user["user_id"]).eq("project_id", project_id_str)
                    .in_("inspection_id", batch).order("created_at").order("id").limit(501).execute())
                if notes is None or notes.data is None or photos is None or photos.data is None:
                    raise RuntimeError("Report evidence unavailable")
                for item in notes.data:
                    notes_by_id[str(item["inspection_id"])].append(item)
                for item in photos.data:
                    photos_by_id[str(item["inspection_id"])].append(item)
                if sum(map(len, notes_by_id.values())) > 500 or sum(map(len, photos_by_id.values())) > 500:
                    raise HTTPException(status_code=409, detail="Report exceeds 500 notes or photo references")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Cannot load report evidence") from exc
    enriched = [{**row, "report_notes": notes_by_id[str(row["id"])],
                 "report_photos": photos_by_id[str(row["id"])]} for row in rows]
    try:
        pdf = await run_in_threadpool(generate_field_report_pdf, project_id_str, enriched)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Field PDF generation failed") from exc
    audited=await record_engineering_activity(user,{"id":project_id_str,"project_id":project_id_str},action="report.field_generated",entity_type="project",metadata={"format":"pdf","observation_count":len(rows)})
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="krafzen-field-observations.pdf"',
            "X-Krafzen-Audit-Recorded":str(audited).lower(),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
