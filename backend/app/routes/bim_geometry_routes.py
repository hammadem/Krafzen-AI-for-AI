"""Project-owned, source-derived IFC triangle mesh for real 3-D viewing."""
import importlib.util
import asyncio
from hashlib import sha256
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.db.queries.file_queries import get_file
from app.db.queries.project_queries import get_project
from app.db.supabase_client import db
from app.services.ifc_spatial_screen import screen_ifc_mesh_overlap
from app.services.bim_pdf_service import build_saved_bim_pdf
from app.services.ifc_revision_service import compare_ifc_mesh_revisions
from app.middlewares.auth import require_auth
from app.services.engineering_activity import saved_with_activity,record_engineering_activity
from app.utils.storage_service import storage_service

router = APIRouter(prefix="/bim", tags=["IFC 3D Geometry"])
MAX_IFC_BYTES = 40 * 1024 * 1024
MAX_MESH_JSON_BYTES = 8 * 1024 * 1024
MAX_COORDINATION_PAIR_BYTES = 20 * 1024 * 1024
_coordination_slot = asyncio.Semaphore(1)


def _extract_bounded_mesh(raw: bytes) -> dict:
    """Parse untrusted IFC in native-code subprocess, with hard memory+time caps."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_IFC_BYTES:
        raise HTTPException(status_code=413, detail="IFC mesh source exceeds 40 MB")
    if (not raw.lstrip().startswith(b"ISO-10303-21;")
        or b"END-ISO-10303-21;" not in raw[-256:]):
        raise HTTPException(status_code=422, detail="Invalid IFC STEP document")
    if importlib.util.find_spec("ifcopenshell") is None:
        raise HTTPException(status_code=503, detail="IFC geometry engine unavailable")
    with tempfile.TemporaryDirectory(prefix="krafzen-mesh-") as folder:
        path = Path(folder) / "source.ifc"
        path.write_bytes(raw)
        try:
            process = subprocess.run(
                [sys.executable, "-m", "app.services.ifc_mesh_extraction", str(path)],
                capture_output=True, check=False, timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(status_code=503, detail="IFC geometry calculation timed out") from exc
    if process.returncode != 0:
        raise HTTPException(
            status_code=422, detail="Model has no supported tessellated IFC geometry"
        )
    if len(process.stdout) > MAX_MESH_JSON_BYTES:
        raise HTTPException(status_code=413, detail="Mesh exceeds view size")
    try:
        data = json.loads(process.stdout)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="IFC geometry engine returned invalid data") from exc
    if (not isinstance(data, dict) or data.get("type") != "ifc_true_mesh" or
        not isinstance(data.get("elements"), list) or not data["elements"]):
        raise HTTPException(status_code=503, detail="Real IFC geometry was not returned")
    return data


async def _read_verified_ifc(file_id: UUID, user: dict):
    record = await get_file(str(file_id), user)
    if not record:
        raise HTTPException(status_code=404, detail="IFC file not found")
    if str(record.get("file_type") or "").lower() != "ifc":
        raise HTTPException(status_code=415, detail="File is not an IFC model")
    project_id = str(record.get("project_id") or "")
    project = await get_project(project_id, user)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("workspace_id"):
        raise HTTPException(
            status_code=503,
            detail="Organization 3D models need verified regional geometry processing",
        )
    summary = record.get("import_metadata")
    if not isinstance(summary, dict) or summary.get("type") != "ifc":
        raise HTTPException(
            status_code=409,
            detail="Model has no verified scanned IFC import metadata",
        )

    path = record.get("path")
    job_id = str(record.get("job_id") or "")
    native = summary.get("generation_method") == "parametric_space_ifc_v1"
    expected = f"{user['user_id']}/{project_id}/{'generated' if native else 'imports'}/{job_id}/"
    client, bucket, region = storage_service.resolve_target_bucket_and_client(None)
    if (region != "global" or record.get("bucket") != bucket
        or not isinstance(path, str) or not path.startswith(expected)
        or not path.lower().endswith(".ifc")
        or chr(92) in path
        or any(segment in ("", ".", "..") for segment in path.split("/"))):
        raise HTTPException(status_code=409, detail="Unsafe IFC source storage reference")
    size = record.get("size_bytes")
    if not isinstance(size, int) or size <= 0 or size > MAX_IFC_BYTES:
        raise HTTPException(status_code=413, detail="IFC source size is invalid")
    try:
        raw = await run_in_threadpool(
            lambda: client.storage.from_(bucket).download(path)
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Cannot read stored IFC source") from exc
    if not isinstance(raw, bytes) or len(raw) != size:
        raise HTTPException(status_code=503, detail="Stored IFC size or bytes mismatch")

    if native and (summary.get("source_sha256") != sha256(raw).hexdigest() or summary.get("engineering_accuracy_verified") is not False or summary.get("requires_professional_review") is not True):
        raise HTTPException(status_code=409, detail="Generated IFC integrity or provenance mismatch")
    return project_id, raw


class ModelQuery(BaseModel):
    mode: Literal["count", "elements", "properties", "missing_property", "quantity", "storeys", "room_dimensions", "space_boundaries", "door_spaces", "opening_host", "system_members", "port_connections"]
    entity_class: Literal["IfcElement", "IfcWall", "IfcSlab", "IfcDoor", "IfcWindow", "IfcSpace", "IfcColumn", "IfcBeam", "IfcStair", "IfcRoof", "IfcDistributionElement", "IfcPipeSegment", "IfcDuctSegment", "IfcCableCarrierSegment", "IfcFlowTerminal", "IfcFlowFitting"] = "IfcElement"
    storey_guid: str | None = Field(default=None, min_length=22, max_length=22)
    storey_name: str | None = Field(default=None, min_length=1, max_length=160)
    element_guid: str | None = Field(default=None, min_length=22, max_length=22)
    element_name: str | None = Field(default=None, min_length=1, max_length=160)
    set_name: str | None = Field(default=None, min_length=1, max_length=120)
    property_name: str | None = Field(default=None, min_length=1, max_length=120)


def _run_source_query(raw: bytes, request: dict) -> dict:
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="IFC query exceeds the 20 MB source limit")
    if importlib.util.find_spec("ifcopenshell") is None:
        raise HTTPException(status_code=503, detail="IFC query engine unavailable")
    with tempfile.TemporaryDirectory(prefix="krafzen-ifc-query-") as folder:
        path = Path(folder) / "source.ifc"
        path.write_bytes(raw)
        try:
            result = subprocess.run(
                [sys.executable, "-m", "app.services.ifc_source_query", str(path)],
                input=json.dumps(request).encode(), capture_output=True, timeout=60, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(status_code=503, detail="IFC query engine unavailable or timed out") from exc
    if result.returncode != 0 or len(result.stdout) > 1024 * 1024:
        raise HTTPException(status_code=422, detail="IFC query could not be evaluated within supported limits")
    try:
        data = json.loads(result.stdout)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="IFC query returned invalid data") from exc
    if not isinstance(data, dict) or data.get("method") != "ifc_source_query_v1":
        raise HTTPException(status_code=503, detail="IFC query evidence unavailable")
    return data


@router.post("/files/{file_id}/query")
async def query_ifc_source(file_id: UUID, request: ModelQuery, user: dict = Depends(require_auth)):
    if request.storey_guid and request.storey_name is not None:
        raise HTTPException(status_code=422, detail="Select a storey by GlobalId or exact name, not both")
    if request.storey_name is not None and not request.storey_name.strip():
        raise HTTPException(status_code=422, detail="Storey name cannot be blank")
    if (request.storey_guid or request.storey_name is not None) and request.mode in {"properties", "storeys", "room_dimensions", "space_boundaries", "door_spaces", "opening_host", "system_members", "port_connections"}:
        raise HTTPException(status_code=422, detail="Storey filters apply to element and quantity queries")
    if request.mode in {"room_dimensions", "space_boundaries", "door_spaces", "opening_host", "system_members", "port_connections"} and (bool(request.element_name) == bool(request.element_guid) or (request.element_name is not None and not request.element_name.strip())):
        raise HTTPException(status_code=422, detail="Select one entity by exact name or GlobalId")
    if request.mode == "properties" and not request.element_guid:
        raise HTTPException(status_code=422, detail="Select an element GlobalId")
    if request.mode in {"quantity", "missing_property"} and (not (request.set_name or "").strip() or not (request.property_name or "").strip()):
        raise HTTPException(status_code=422, detail="Specify the exact declared set and property or quantity name")
    if _coordination_slot.locked():
        raise HTTPException(status_code=429, detail="Another IFC calculation is running")
    async with _coordination_slot:
        project_id, raw = await _read_verified_ifc(file_id, user)
        result = await run_in_threadpool(_run_source_query, raw, request.model_dump())
    return {"file_id": str(file_id), "project_id": project_id, "source_sha256": sha256(raw).hexdigest(), "result": result}


@router.get("/files/{file_id}/mesh")
async def get_model_mesh(file_id: UUID, user: dict = Depends(require_auth)):
    project_id, raw = await _read_verified_ifc(file_id, user)
    mesh = await run_in_threadpool(_extract_bounded_mesh, raw)
    return {
        "file_id": str(file_id),
        "project_id": project_id,
        "source_sha256": sha256(raw).hexdigest(),
        "mesh": mesh,
    }


def _native_coordination(first: bytes, second: bytes, clearance_m: float) -> dict:
    if len(first) + len(second) > MAX_COORDINATION_PAIR_BYTES:
        raise HTTPException(status_code=413, detail="IFC coordination pair exceeds 20 MB")
    for raw in (first, second):
        if (not raw.lstrip().startswith(b"ISO-10303-21;")
            or b"END-ISO-10303-21;" not in raw[-256:]):
            raise HTTPException(status_code=422, detail="Invalid IFC STEP document")
    if importlib.util.find_spec("ifcopenshell") is None:
        raise HTTPException(status_code=503, detail="Native IFC geometry engine unavailable")
    with tempfile.TemporaryDirectory(prefix="krafzen-coordination-") as folder:
        a, b = Path(folder) / "a.ifc", Path(folder) / "b.ifc"
        a.write_bytes(first)
        b.write_bytes(second)
        try:
            process = subprocess.run(
                [sys.executable, "-m", "app.services.ifc_native_coordination",
                 str(a), str(b), str(clearance_m)],
                capture_output=True, check=False, timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(status_code=503, detail="Native IFC coordination timed out") from exc
    if process.returncode != 0 or len(process.stdout) > MAX_MESH_JSON_BYTES:
        raise HTTPException(status_code=422, detail="Native IFC coordination could not process these models")
    try:
        result = json.loads(process.stdout)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="Native IFC coordination returned invalid data") from exc
    if not isinstance(result, dict) or result.get("method") != "ifcopenshell_native_intersection_clearance_v1":
        raise HTTPException(status_code=503, detail="Native IFC coordination evidence missing")
    return result


def _semantic_revision(first,second):
    if len(first)+len(second)>MAX_COORDINATION_PAIR_BYTES:raise HTTPException(413,"Semantic revision pair exceeds source budget")
    with tempfile.TemporaryDirectory(prefix="krafzen-ifc-semantic-") as folder:
        a,b=Path(folder)/"a.ifc",Path(folder)/"b.ifc";a.write_bytes(first);b.write_bytes(second)
        try:
            process=subprocess.run([sys.executable,"-m","app.services.ifc_semantic_revision",str(a),str(b)],capture_output=True,check=False,timeout=90)
        except (OSError,subprocess.TimeoutExpired) as exc:raise HTTPException(503,"IFC semantic comparison unavailable") from exc
    if process.returncode or len(process.stdout)>3*1024*1024:raise HTTPException(422,"IFC semantic comparison exceeded scope or could not parse")
    try:result=json.loads(process.stdout)
    except (ValueError,UnicodeError) as exc:raise HTTPException(503,"Invalid semantic comparison evidence") from exc
    if not isinstance(result,dict) or result.get("method")!="ifc_occurrence_semantic_revision_v1":raise HTTPException(503,"Semantic comparison evidence missing")
    return result


class SpatialScreenRequest(BaseModel):
    primary_file_id: UUID
    secondary_file_id: UUID
    same_origin_axes_and_scale_confirmed: bool = False
    mode: Literal["broad_phase", "native_coordination", "revision_comparison", "registered_revision"] = "broad_phase"
    clearance_m: float = Field(default=0.05, ge=0.001, le=1, allow_inf_nan=False)
    include_semantic_evidence: bool=False


@router.post("/projects/{project_id}/spatial-screens", status_code=201)
async def screen_project_ifc_spatial_overlap(
    project_id: UUID,
    request: SpatialScreenRequest,
    user: dict = Depends(require_auth),
):
    """Persist selected broad-phase or native geometry review findings.

    Both modes require project-owned scanned IFC sources and asserted alignment.
    Neither certifies physical construction or independent model registration.
    """
    pid = str(project_id)
    a_id = str(request.primary_file_id)
    b_id = str(request.secondary_file_id)
    if a_id == b_id:
        raise HTTPException(status_code=422, detail="Choose two different IFC files")
    if request.mode=="registered_revision" and request.same_origin_axes_and_scale_confirmed:
        raise HTTPException(status_code=422,detail="Choose registration rather than an asserted common origin")
    if request.mode!="registered_revision" and not request.same_origin_axes_and_scale_confirmed:
        raise HTTPException(
            status_code=422,
            detail="Confirm that both IFC files use the same origin, axes and scale",
        )
    project = await get_project(pid, user)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("workspace_id"):
        raise HTTPException(
            status_code=503,
            detail="Regional BIM coordination processing is not verified",
        )

    # Verify BOTH source files belong to the chosen project before spawning
    # costly IFC tessellation and before making any result persistent.
    for file_id in (a_id, b_id):
        file_row = await get_file(file_id, user)
        if not file_row or str(file_row.get("project_id") or "") != pid:
            raise HTTPException(status_code=404, detail="Project IFC source not found")
        if str(file_row.get("file_type") or "").lower() != "ifc":
            raise HTTPException(status_code=415, detail="Only IFC sources can be screened")

    if request.mode == "native_coordination":
        if _coordination_slot.locked():
            raise HTTPException(status_code=429, detail="Another native IFC calculation is running")
        async with _coordination_slot:
            source_pid, source_raw = await _read_verified_ifc(request.primary_file_id, user)
            target_pid, target_raw = await _read_verified_ifc(request.secondary_file_id, user)
            if source_pid != pid or target_pid != pid:
                raise HTTPException(status_code=404, detail="Project IFC source mismatch")
            result = await run_in_threadpool(
                _native_coordination, source_raw, target_raw, request.clearance_m
            )
            result["source_files"] = [
                {"file_id": a_id, "sha256": sha256(source_raw).hexdigest()},
                {"file_id": b_id, "sha256": sha256(target_raw).hexdigest()},
            ]
            for finding in result["candidates"]:
                finding["source"]["file_id"] = a_id
                finding["target"]["file_id"] = b_id
    elif request.mode in ("revision_comparison","registered_revision"):
        if _coordination_slot.locked():
            raise HTTPException(status_code=429, detail="Another IFC calculation is running")
        async with _coordination_slot:
            source = await get_model_mesh(request.primary_file_id, user=user)
            target = await get_model_mesh(request.secondary_file_id, user=user)
            if source["project_id"] != pid or target["project_id"] != pid:
                raise HTTPException(status_code=404, detail="Project IFC source mismatch")
            try:
                result = await run_in_threadpool(compare_ifc_mesh_revisions, source["mesh"], target["mesh"], automatic_registration=request.mode=="registered_revision")
            except ValueError as exc:
                raise HTTPException(status_code=422,detail=str(exc)) from exc
            if request.include_semantic_evidence:
                ap,araw=await _read_verified_ifc(request.primary_file_id,user)
                bp,braw=await _read_verified_ifc(request.secondary_file_id,user)
                if ap!=pid or bp!=pid or sha256(araw).hexdigest()!=source["source_sha256"] or sha256(braw).hexdigest()!=target["source_sha256"]:
                    raise HTTPException(409,"IFC sources changed during revision comparison")
                semantic=await run_in_threadpool(_semantic_revision,araw,braw)
                result["semantic_revision"]=semantic
                result["analysis_partial"]=result["analysis_partial"] or semantic["analysis_partial"]
                result["limitations"]+=" Separate bounded occurrence declaration comparison was performed; see semantic evidence and its limits."
            result["source_files"] = [
                {"file_id": a_id, "sha256": source["source_sha256"]},
                {"file_id": b_id, "sha256": target["source_sha256"]},
            ]
    else:
        source = await get_model_mesh(request.primary_file_id, user=user)
        target = await get_model_mesh(request.secondary_file_id, user=user)
        if source["project_id"] != pid or target["project_id"] != pid:
            raise HTTPException(status_code=404, detail="Project IFC source mismatch")
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    screen_ifc_mesh_overlap,
                    source["mesh"], target["mesh"],
                    primary_file_id=a_id,
                    secondary_file_id=b_id,
                    primary_sha256=source["source_sha256"],
                    secondary_sha256=target["source_sha256"],
                ),
                timeout=15,
            )
        except asyncio.TimeoutError as exc:
            raise HTTPException(status_code=503, detail="IFC screening timed out") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    row = {
        "project_id": pid,
        "primary_file_id": a_id,
        "secondary_file_id": b_id,
        "created_by": str(user["user_id"]),
        "alignment_user_asserted": request.mode!="registered_revision",
        "result": result,
    }
    try:
        persisted = await run_in_threadpool(
            lambda: db.table("bim_spatial_screenings").insert(row).execute()
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="BIM screening could not be saved"
        ) from exc
    if not persisted or not persisted.data:
        raise HTTPException(status_code=503, detail="BIM screening was not persisted")
    return await saved_with_activity(user,persisted.data[0],action="bim.coordination_created",entity_type="bim_coordination",metadata={"primary_file_id":a_id,"secondary_file_id":b_id,"method":result.get("method")})


@router.get("/projects/{project_id}/spatial-screens")
async def list_project_ifc_spatial_screens(
    project_id: UUID,
    user: dict = Depends(require_auth),
):
    pid = str(project_id)
    project = await get_project(pid, user)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("workspace_id"):
        raise HTTPException(
            status_code=503, detail="Regional BIM screening access is not verified"
        )
    try:
        rows = await run_in_threadpool(
            lambda: db.table("bim_spatial_screenings").select("*")
            .eq("project_id", pid)
            .eq("created_by", str(user["user_id"]))
            .order("created_at", desc=True).limit(50).execute()
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="BIM screening history unavailable") from exc
    return rows.data if rows and rows.data else []


def _run_model_validation(raw: bytes) -> dict:
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="IFC model exceeds the 20 MB validation budget")
    if not raw.lstrip().startswith(b"ISO-10303-21;") or b"END-ISO-10303-21;" not in raw[-256:]:
        raise HTTPException(status_code=422, detail="Invalid IFC STEP document")
    if importlib.util.find_spec("ifcopenshell") is None:
        raise HTTPException(status_code=503, detail="IFC validation engine unavailable")
    with tempfile.TemporaryDirectory(prefix="krafzen-ifc-validation-") as folder:
        source = Path(folder) / "source.ifc"
        source.write_bytes(raw)
        try:
            process = subprocess.run(
                [sys.executable, "-m", "app.services.ifc_model_validation", str(source)],
                capture_output=True, check=False, timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(status_code=503, detail="IFC model validation timed out") from exc
    if process.returncode != 0 or len(process.stdout) > MAX_MESH_JSON_BYTES:
        raise HTTPException(status_code=422, detail="IFC validation could not finish within supported limits")
    try:
        result = json.loads(process.stdout)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="IFC validation evidence unreadable") from exc
    if not isinstance(result,dict) or result.get("method") != "ifcopenshell_source_validation_v1":
        raise HTTPException(status_code=503, detail="IFC validation evidence missing")
    return result


@router.post("/files/{file_id}/validations", status_code=201)
async def create_model_validation(file_id: UUID, user: dict = Depends(require_auth)):
    if _coordination_slot.locked():
        raise HTTPException(status_code=429, detail="Another IFC calculation is running")
    async with _coordination_slot:
        project_id, raw = await _read_verified_ifc(file_id, user)
        result = await run_in_threadpool(_run_model_validation, raw)
    row = {
        "project_id": project_id, "file_id": str(file_id),
        "created_by": user["user_id"], "source_sha256": sha256(raw).hexdigest(),
        "result": result,
    }
    try:
        saved = await run_in_threadpool(lambda: db.table("bim_model_validations").insert(row).execute())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Model validation could not be saved") from exc
    if not saved or not saved.data:
        raise HTTPException(status_code=503, detail="Model validation was not persisted")
    return await saved_with_activity(user,saved.data[0],action="bim.validation_created",entity_type="bim_validation",file_id=file_id,metadata={"source_sha256":row["source_sha256"]})


@router.get("/files/{file_id}/validations")
async def list_model_validations(file_id: UUID, user: dict = Depends(require_auth)):
    record = await get_file(str(file_id), user)
    if not record or str(record.get("file_type","")).lower() != "ifc":
        raise HTTPException(status_code=404, detail="IFC model not found")
    pid = str(record.get("project_id") or "")
    project = await get_project(pid,user)
    if not project or project.get("workspace_id"):
        raise HTTPException(status_code=404, detail="Verified project not found")
    try:
        rows = await run_in_threadpool(lambda: db.table("bim_model_validations")
            .select("*").eq("file_id",str(file_id)).eq("project_id",pid)
            .eq("created_by",user["user_id"]).order("created_at",desc=True).limit(5).execute())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Model validation history unavailable") from exc
    return rows.data if rows and rows.data else []


async def _saved_bim_report(table, record_id, project_id, user, kind, file_id=None):
    project = await get_project(project_id, user)
    if not project or project.get("workspace_id"):
        raise HTTPException(status_code=404, detail="Verified project not found")
    try:
        def load():
            query = db.table(table).select("*").eq("id",record_id).eq("project_id",project_id).eq("created_by",str(user["user_id"]))
            if file_id is not None:
                query = query.eq("file_id",file_id)
            return query.limit(2).execute()
        response = await run_in_threadpool(load)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Saved BIM report unavailable") from exc
    rows = response.data if response and response.data else []
    if len(rows) != 1:
        raise HTTPException(status_code=404, detail="Saved BIM report not found")
    record = rows[0]
    try:
        content = await run_in_threadpool(build_saved_bim_pdf,record,kind)
    except (ValueError,TypeError) as exc:
        raise HTTPException(status_code=409, detail="Saved BIM report evidence is incomplete or inconsistent") from exc
    audited = await record_engineering_activity(user,record,action="report.bim_generated",
        entity_type="bim_validation" if kind=="validation" else "bim_coordination",file_id=file_id,
        metadata={"format":"pdf","method":record["result"]["method"]})
    return Response(content=content,media_type="application/pdf",headers={
        "Content-Disposition":f'attachment; filename="krafzen-bim-{kind}-{record_id}.pdf"',
        "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
        "X-Krafzen-Audit-Recorded":str(audited).lower(),
    })


@router.get("/projects/{project_id}/spatial-screens/{screen_id}/report.pdf")
async def download_saved_coordination_pdf(project_id: UUID,screen_id: UUID,user: dict=Depends(require_auth)):
    return await _saved_bim_report("bim_spatial_screenings",str(screen_id),str(project_id),user,"coordination")


@router.get("/files/{file_id}/validations/{validation_id}/report.pdf")
async def download_saved_validation_pdf(file_id: UUID,validation_id: UUID,user: dict=Depends(require_auth)):
    record = await get_file(str(file_id),user)
    if not record or str(record.get("file_type","")).lower()!="ifc":
        raise HTTPException(status_code=404, detail="IFC model not found")
    return await _saved_bim_report("bim_model_validations",str(validation_id),str(record["project_id"]),user,"validation",str(file_id))
