"""Project-backed DXF/DWG and visual-reference PDF export pipeline.

Current implementation traces the persisted project image to vectors. It does NOT
reconstruct dimensional CAD primitives or BIM geometry. IFC/Revit exports are not
implemented and are explicitly rejected rather than uploading sample content.
"""

import asyncio
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import ezdxf
from fastapi.concurrency import run_in_threadpool

from app.core.export_stage_catalog import EXPORT_STAGE_CATALOG
from app.db.queries.export_queries import update_export_status
from app.db.queries.file_queries import create_artifact_file
from app.db.supabase_client import db
from app.schemas.export_contracts import PipelineStage
from app.services.dwg_converter_service import dwg_converter_service
from app.services.export_validation_service import run_postflight, run_preflight
from app.services.local_dxf_service import local_dxf_service
from app.services.reference_pdf_service import create_reference_pdf
from app.utils.logger import logger
from app.utils.storage_service import MAX_FILE_SIZES_BYTES, storage_service

# Only inline images persisted on the server are accepted. Never fetch arbitrary
# project image URLs using worker credentials (SSRF and cross-region exposure).
_IMAGE_DATA_URI = re.compile(r"^data:image/(?:png|jpeg|webp);base64,", re.IGNORECASE)
_MAX_INLINE_IMAGE_LENGTH = 25 * 1024 * 1024


async def _load_source_project(project_id: str, user_id: str) -> dict[str, Any]:
    """Load the persisted project and verify it belongs to the export requester."""
    response = await run_in_threadpool(
        lambda: db.table("projects")
        .select("id,user_id,image_url,workspace_id,archived_at")
        .eq("id", project_id)
        .maybe_single()
        .execute()
    )
    project = response.data if response else None
    if not isinstance(project, dict):
        raise RuntimeError("Export source project does not exist")
    if str(project.get("user_id") or "") != user_id:
        raise PermissionError("Export requester does not own the source project")
    if project.get("archived_at"):
        raise PermissionError("Archived project cannot generate new exports")
    return project


def _source_image(project: dict[str, Any]) -> str:
    image = project.get("image_url")
    if not isinstance(image, str) or not _IMAGE_DATA_URI.match(image):
        raise RuntimeError(
            "The project has no supported stored image. "
            "Export requires a PNG/JPEG/WebP data URI; remote image URLs are not fetched."
        )
    if len(image) > _MAX_INLINE_IMAGE_LENGTH:
        raise RuntimeError("Project source image exceeds the export limit")
    return image


def _validate_dxf(path: str) -> None:
    """Reject empty, truncated or unreadable DXF output."""
    doc = ezdxf.readfile(path)
    if not any(True for _ in doc.modelspace()):
        raise RuntimeError("DXF conversion produced no drawable entities")


def _read_bounded(path: str, export_format: str) -> bytes:
    max_size = MAX_FILE_SIZES_BYTES[export_format]
    size = os.path.getsize(path)
    if size <= 0 or size > max_size:
        raise RuntimeError("Generated artifact has an invalid file size")
    data = Path(path).read_bytes()
    if export_format == "dwg" and (len(data) < 256 or not data.startswith(b"AC10")):
        raise RuntimeError("DWG converter output has no valid AutoCAD header")
    return data


async def _load_imported_dxf(
    job: dict[str, Any], project_id: str, user_id: str,
) -> tuple[bytes, str, int, str]:
    """Read a genuine imported or native generated DXF from the same project.

    Never use a caller-provided storage path or fetch an external URL.
    Return original bytes unchanged so DXF layers, coordinates, dimensional
    entities and header unit metadata are preserved exactly.
    """
    from io import StringIO

    source_job_id = str(job.get("source_job_id") or "")
    metadata = job.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise RuntimeError("Invalid export source metadata")
    selected_file_id = str(metadata.get("source_file_id") or "")
    if not source_job_id:
        raise RuntimeError("A source import job is required for CAD-preserving export")
    try:
        UUID(source_job_id)
        if selected_file_id:
            UUID(selected_file_id)
    except ValueError as exc:
        raise RuntimeError("Invalid source job or selected drawing identifier") from exc

    source_job_res = await run_in_threadpool(
        lambda: db.table("jobs")
        .select("project_id")
        .eq("id", source_job_id)
        .maybe_single()
        .execute()
    )
    source_job = source_job_res.data if source_job_res else None
    if not source_job or str(source_job.get("project_id") or "") != project_id:
        raise PermissionError("Source job does not belong to the export project")

    def source_query():
        query = (db.table("files")
            .select("id,project_id,job_id,file_type,bucket,path,size_bytes,archived_at,import_metadata")
            .eq("job_id", source_job_id).eq("file_type", "dxf"))
        if selected_file_id:
            query = query.eq("id", selected_file_id)
        return query.limit(101).execute()

    file_res = await run_in_threadpool(source_query)
    candidates = file_res.data if file_res and file_res.data else []
    if selected_file_id:
        matches = [
            candidate for candidate in candidates
            if str(candidate.get("id") or "") == selected_file_id
        ]
        if len(matches) != 1:
            raise RuntimeError("Selected drawing was not found in the source job")
        source = matches[0]
    elif len(candidates) == 1:
        source = candidates[0]
    else:
        raise RuntimeError(
            "Source job must contain one unambiguous DXF, or select a source_file_id"
        )

    imported_prefix = f"{user_id}/{project_id}/imports/{source_job_id}/"
    generated_prefix = f"{user_id}/{project_id}/generated/{source_job_id}/"
    storage_client, bucket_name, region = (
        storage_service.resolve_target_bucket_and_client(None)
    )
    path = source.get("path")
    native = isinstance(path, str) and path.startswith(generated_prefix)
    native_metadata = source.get("import_metadata")
    if native and (not isinstance(native_metadata, dict) or native_metadata.get("generation_method") not in {"parametric_room_v1", "parametric_layout_v1", "dxf_entity_revision_v1", "dxf_opened_source_v1"} or native_metadata.get("engineering_accuracy_verified") is not False or native_metadata.get("requires_professional_review") is not True):
        raise PermissionError("Unverified native DXF source provenance")
    if (
        str(source.get("job_id") or "") != source_job_id
        or (source.get("project_id") is not None and str(source["project_id"]) != project_id)
        or source.get("archived_at") is not None
        or str(source.get("bucket") or "") != bucket_name
        or region != "global"
        or not isinstance(path, str)
        or not path.startswith((imported_prefix, generated_prefix))
        or not path.lower().endswith(".dxf")
        or chr(92) in path
        or any(segment in ("", ".", "..") for segment in path.split("/"))
    ):
        raise PermissionError("Untrusted or archived DXF source storage reference")

    size = source.get("size_bytes")
    if not isinstance(size, int) or size < 1 or size > 25 * 1024 * 1024:
        raise RuntimeError("DXF source size is missing or exceeds import limits")
    raw = await run_in_threadpool(
        lambda: storage_client.storage.from_(bucket_name).download(path)
    )
    if not isinstance(raw, bytes) or not raw or len(raw) > 25 * 1024 * 1024:
        raise RuntimeError("DXF source is empty, oversized or inaccessible")
    if len(raw) != size:
        raise RuntimeError("DXF source bytes do not match persisted file size")
    if native:
        from hashlib import sha256
        from hmac import compare_digest
        digest = native_metadata.get("source_sha256")
        if not isinstance(digest, str) or not compare_digest(digest, sha256(raw).hexdigest()):
            raise RuntimeError("Native DXF source integrity check failed")
    if raw.startswith(b"AutoCAD Binary DXF") or bytes([0]) in raw[:1024]:
        raise RuntimeError("Binary DXF is not supported")

    try:
        try:
            decoded = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = raw.decode("cp1252")
        doc = ezdxf.read(StringIO(decoded))
        modelspace = doc.modelspace()
        entities = 0
        for entity in modelspace:
            entities += 1
            if entities > 50_000:
                raise RuntimeError("DXF source exceeds 50,000 modelspace entities")
        if not entities:
            raise RuntimeError("DXF source has no modelspace geometry")
        source_units = int(doc.header.get("$INSUNITS", 0))
    except (ezdxf.DXFError, UnicodeError, TypeError, ValueError, OSError) as exc:
        raise RuntimeError("Imported DXF source could not be parsed") from exc

    return raw, str(source["id"]), source_units, ("verified_native_dxf" if native else "verified_imported_dxf")



async def _load_source_artifact(job,project_id,user_id,output):
    from hashlib import sha256
    from app.db.queries.file_queries import get_file
    from app.services.source_export_service import inspect_source,build_source_artifact
    meta=job.get("metadata") or {}
    try:
        fid=str(UUID(str(meta.get("source_file_id"))))
        jid=str(UUID(str(job.get("source_job_id"))))
    except (TypeError,ValueError) as exc:
        raise RuntimeError("Select a real source file and job") from exc
    record=await get_file(fid,{"user_id":user_id})
    if not record or str(record.get("job_id"))!=jid or str(record.get("project_id"))!=project_id or record.get("archived_at"):
        raise PermissionError("Source is outside the active project or job")
    kind=record.get("file_type")
    if kind not in ("dxf","ifc","pdf") or (output in ("ifc","pdf") and kind!=output) or (output=="revit_package" and kind!="ifc"):
        raise RuntimeError("Unsupported source/output pair")
    details=record.get("import_metadata") or {}
    native=details.get("generation_method") in {"parametric_space_ifc_v1","parametric_room_v1","parametric_layout_v1","dxf_entity_revision_v1","dxf_opened_source_v1"}
    path=record.get("path")
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    prefix=f"{user_id}/{project_id}/{'generated' if native else 'imports'}/{jid}/"
    if region!="global" or record.get("bucket")!=bucket or not isinstance(path,str) or not path.startswith(prefix) or not path.lower().endswith("."+kind) or chr(92) in path or any(x in ("",".","..") for x in path.split("/")):
        raise PermissionError("Unsafe export source storage reference")
    size=record.get("size_bytes")
    if not isinstance(size,int) or not 0<size<=(40 if kind=="ifc" else 25)*1024*1024:
        raise RuntimeError("Source size exceeds limit")
    raw=await run_in_threadpool(lambda:client.storage.from_(bucket).download(path))
    if not isinstance(raw,bytes) or len(raw)!=size:raise RuntimeError("Source bytes differ from saved size")
    digest=sha256(raw).hexdigest()
    if native and (details.get("source_sha256")!=digest or details.get("engineering_accuracy_verified") is not False or details.get("requires_professional_review") is not True):
        raise RuntimeError("Native source provenance mismatch")
    for key in ("stored_sha256","stored_dxf_sha256"):
        if details.get(key) and details[key]!=digest:raise RuntimeError("Stored source hash mismatch")
    if kind=="ifc" and details.get("type")!="ifc":raise RuntimeError("IFC import evidence missing")
    if kind=="pdf" and details.get("malware_scan_completed") is not True:raise RuntimeError("PDF scan evidence missing")
    inspection=await asyncio.to_thread(inspect_source,raw,kind)
    content,manifest=await asyncio.to_thread(build_source_artifact,raw,kind,output,project_id=project_id,file_id=fid,version=record.get("version") or 1,inspection=inspection)
    return content,fid,manifest


async def _convert_imported_dxf_to_dwg(raw: bytes) -> bytes:
    """Use a genuine configured ODA conversion. Never rename DXF as DWG."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="krafzen-import-export-") as directory:
        dxf_path = str(Path(directory) / "verified_source.dxf")
        await asyncio.to_thread(Path(dxf_path).write_bytes, raw)
        result = await asyncio.to_thread(
            dwg_converter_service.convert_dxf_path_to_dwg, dxf_path
        )
        try:
            return await asyncio.to_thread(_read_bounded, result.dwg_path, "dwg")
        finally:
            if result.work_dir:
                await asyncio.to_thread(
                    shutil.rmtree, result.work_dir, ignore_errors=True
                )


async def _generate_file(image_source: str, export_format: str) -> bytes:
    """Generate a real reference PDF or trace image to DXF/DWG via ODA."""
    if export_format == "pdf":
        return await asyncio.to_thread(create_reference_pdf, image_source)
    dxf_path: str | None = None
    work_dir: str | None = None
    try:
        dxf_path = await local_dxf_service.convert_to_dxf(image_source)
        await asyncio.to_thread(_validate_dxf, dxf_path)
        if export_format == "dxf":
            return await asyncio.to_thread(_read_bounded, dxf_path, "dxf")

        result = await asyncio.to_thread(
            dwg_converter_service.convert_dxf_path_to_dwg, dxf_path
        )
        work_dir = result.work_dir
        return await asyncio.to_thread(_read_bounded, result.dwg_path, "dwg")
    finally:
        if dxf_path:
            try:
                await asyncio.to_thread(os.unlink, dxf_path)
            except FileNotFoundError:
                pass
        if work_dir:
            await asyncio.to_thread(shutil.rmtree, work_dir, ignore_errors=True)


async def run_export_generation(job: dict[str, Any]) -> dict[str, Any]:
    """Generate a genuine project-backed file and persist the artifact reference."""
    export_format = str(job.get("format") or "").lower()
    if export_format not in ("dxf", "dwg", "pdf", "ifc", "csv", "json", "zip", "revit_package"):
        raise RuntimeError(
            f"Export format '{export_format}' has no implemented generator. "
            "IFC and Revit packages must not contain placeholder bytes."
        )

    project_id = str(job.get("project_id") or "")
    job_id = str(job.get("id") or "")
    user_id = str(job.get("requested_by") or "")
    if not project_id or not job_id or not user_id:
        raise RuntimeError("Export requires project_id, job id and requested_by")

    raw_org = job.get("organization_id")
    try:
        org_id = UUID(str(raw_org)) if raw_org else None
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Invalid export organization ID") from exc

    # Regional metadata/files still use central persistence elsewhere in this
    # application. Do not process sovereign artifacts until fully regionalized.
    if str(job.get("region_code") or "global").lower() != "global":
        raise RuntimeError(
            "Sovereign exports are unavailable until regional artifact metadata "
            "persistence and source reads are verified."
        )

    project = await _load_source_project(project_id, user_id)
    workspace = project.get("workspace_id")
    if workspace and (not org_id or str(workspace) != str(org_id)):
        raise PermissionError("Export organization does not match source project")
    if org_id and not workspace:
        raise PermissionError("Export organization is not linked to source project")

    # CAD import exports use the user's actual scanned drawing, NOT a raster
    # trace. A file selection is fully revalidated at worker execution time.
    source_file_id = None
    units = None
    source_manifest=None
    if export_format in ("ifc","csv","json","zip","revit_package") or (export_format=="pdf" and job.get("source_job_id")):
        if workspace or org_id:raise PermissionError("Regional source export is not verified")
        file_bytes,source_file_id,source_manifest=await _load_source_artifact(job,project_id,user_id,export_format)
        generation_method="source_preserving_export_v1" if export_format==source_manifest["source_format"] else "source_evidence_bundle_v1"
    elif job.get("source_job_id") and export_format in ("dxf", "dwg"):
        original_dxf, source_file_id, units, generation_method = await _load_imported_dxf(
            job, project_id, user_id
        )
        file_bytes = (
            original_dxf if export_format == "dxf"
            else await _convert_imported_dxf_to_dwg(original_dxf)
        )
    else:
        # Project image conversion remains a separate, explicitly unscaled
        # reference path and is never described as dimensionally certified.
        if (job.get("metadata") or {}).get("source_file_id"):
            raise RuntimeError("Selected DXF source requires source_job_id")
        image = _source_image(project)
        file_bytes = await _generate_file(image, export_format)
        generation_method = (
            "project_raster_reference_pdf"
            if export_format == "pdf" else "raster_vector_trace"
        )
    logger.info(
        "[export_pipeline] generating real artifact",
        job_id=job_id,
        format=export_format,
        stage=PipelineStage.EXPORT_GENERATION.value,
        generation_method=generation_method,
    )
    from hashlib import sha256
    extension="zip" if export_format=="revit_package" else export_format
    filename = (
        f"export_{job_id}_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_"
        f"{uuid4().hex[:12]}.{extension}"
    )

    # Do not register or complete an export unless the upload succeeded.
    artifact_url = await storage_service.upload_cad_file(
        file_bytes=file_bytes,
        project_id=project_id,
        user_id=user_id,
        file_extension=extension,
        filename=filename,
        organization_id=org_id,
    )
    if not artifact_url:
        raise RuntimeError("Artifact upload did not return a storage URL")

    _, bucket_name, _ = storage_service.resolve_target_bucket_and_client(org_id)
    storage_path = (
        f"tenants/{org_id}/cad/{project_id}/{filename}"
        if org_id else f"{user_id}/{project_id}/{filename}"
    )
    payload: dict[str, Any] = {
        "bucket": bucket_name,
        "project_id": project_id,
        # files.job_id references ordinary jobs; export_jobs.artifact_file_id
        # is the canonical export association. Bind the path to the export ID.
        "job_id": None,
        "path": storage_path,
        "file_type": export_format,
        "mime_type": storage_service._content_type_for_extension(extension),
        "size_bytes": len(file_bytes),
        "name": filename,
    }
    artifact = await create_artifact_file(
        file_data=payload, user_id=user_id, organization_id=org_id
    )
    artifact_id = artifact.get("id") if isinstance(artifact, dict) else None
    if not artifact_id:
        raise RuntimeError("Artifact file record could not be persisted")

    patch = {
        "artifact_file_id": artifact_id,
        "bucket": bucket_name,
        "file_path": storage_path,
        "metadata": {
            **(job.get("metadata") or {}),
            "stage": PipelineStage.ARTIFACT_STORAGE.value,
            "generation_method": generation_method,
            "source_file_id": source_file_id,
            "source_insunits": units,
            "artifact_sha256": sha256(file_bytes).hexdigest(),
            "source_evidence": source_manifest,
            "native_rvt_generated": False,
            "engineering_accuracy_verified": False,
        },
    }
    saved = await update_export_status(job_id, patch, user_id)
    if not saved or str(saved.get("artifact_file_id") or "") != str(artifact_id):
        raise RuntimeError("Artifact reference was not persisted on the export job")

    job["artifact_file_id"] = artifact_id
    job["metadata"] = patch["metadata"]
    return {
        "stage": PipelineStage.ARTIFACT_STORAGE.value,
        "format": export_format,
        "artifact_file_id": artifact_id,
        "artifact_url": artifact_url,
        "bucket": bucket_name,
        "file_path": storage_path,
        "generation_method": generation_method,
        "source_file_id": source_file_id,
        "source_insunits": units,
        "engineering_accuracy_verified": False,
    }


async def run_preflight_gate(export_context: dict[str, Any]):
    """Run preflight; worker must fail a job if can_proceed is False."""
    report = await run_preflight(export_context)
    if not report.can_proceed:
        logger.warning(
            "[export_pipeline] preflight blocked",
            export_id=export_context.get("id"),
            issue_count=len(report.issues),
        )
    return report


async def run_postflight_gate(export_context: dict[str, Any]):
    """Run postflight; worker uses passed/requires_review for status routing."""
    return await run_postflight(export_context)


def get_stage_catalog():
    return EXPORT_STAGE_CATALOG
