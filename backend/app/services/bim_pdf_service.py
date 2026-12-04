"""Paginated technical reports of existing IFC evidence; no new engineering claims."""
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
import re
from textwrap import wrap

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

MAX_ROWS = 200
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
VALIDATION = "ifcopenshell_source_validation_v1"
COORDINATION_METHODS = {
    "ifc_world_coordinate_aabb_broad_phase_v1",
    "ifcopenshell_native_intersection_clearance_v1",
    "ifc_guid_mesh_revision_v1",
    "ifc_guid_rigid_registered_revision_v1",
}


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value)


def _identity(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and bool(value.strip())


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def build_saved_bim_pdf(record, kind):
    if not isinstance(record, dict) or not all(_identity(record.get(k)) for k in ("id", "project_id", "created_by")):
        raise ValueError("Saved project and report identifiers are required")
    result = record.get("result")
    if not isinstance(result, dict) or result.get("requires_professional_review") is not True:
        raise ValueError("Saved source evidence and review warning are required")
    method = result.get("method")
    if not isinstance(result.get("limitations"), str) or not result["limitations"].strip():
        raise ValueError("Saved report limitations are missing")
    if type(result.get("analysis_partial")) is not bool:
        raise ValueError("Saved analysis coverage is missing")
    if kind == "validation" and method == VALIDATION:
        if not _identity(record.get("file_id")) or not _hash(record.get("source_sha256")):
            raise ValueError("Validation source identity or hash is missing")
        sources = [(record["file_id"], record["source_sha256"])]
        groups = [("Saved diagnostic observations", result.get("findings"), result.get("findings_truncated")),
                  ("Saved element inventory (bounded excerpt)", result.get("element_inventory"), result.get("inventory_truncated"))]
        keys = ("schema","schema_attribute_validation_performed","express_where_rules_performed",
                "independent_spf_syntax_validation_performed","finding_count","finding_counts","element_count",
                "physical_class_counts","represented_count","geometry_checked_count","geometry_failed_count",
                "declared_port_count","declared_connected_port_count","port_relationship_count",
                "complete_model_validity_determined")
        heading = "IFC MODEL VALIDATION"
    elif kind == "coordination" and method in COORDINATION_METHODS:
        expected = [record.get("primary_file_id"), record.get("secondary_file_id")]
        items = result.get("source_files")
        if (not all(_identity(x) for x in expected) or expected[0] == expected[1]
                or not isinstance(items, list) or len(items) != 2
                or not all(isinstance(x, dict) and _hash(x.get("sha256")) for x in items)
                or [x.get("file_id") for x in items] != expected
                or record.get("alignment_user_asserted") is not (method!="ifc_guid_rigid_registered_revision_v1")):
            raise ValueError("Saved pair provenance or alignment assertion is inconsistent")
        if method=="ifc_guid_rigid_registered_revision_v1":
            registration=result.get("registration")
            if not isinstance(registration,dict) or registration.get("kind")!="ifc_guid_rigid_registration" or registration.get("physical_reference_verified") is not False or registration.get("scale_fitted") is not False:
                raise ValueError("Invalid saved registration evidence")
        sources = [(x["file_id"], x["sha256"]) for x in items]
        groups = [("Saved coordination candidates", result.get("candidates"), result.get("candidate_list_truncated"))]
        if "identity_findings" in result:
            groups.append(("Saved identifier observations", result["identity_findings"], None))
        revision = result.get("revision")
        if method in ("ifc_guid_mesh_revision_v1","ifc_guid_rigid_registered_revision_v1"):
            if not isinstance(revision, dict):
                raise ValueError("Saved revision evidence is missing")
            groups.append(("Saved revision changes", revision.get("changes"), revision.get("changes_truncated")))
            semantic=result.get("semantic_revision")
            if semantic is not None:
                if not isinstance(semantic,dict) or semantic.get("method")!="ifc_occurrence_semantic_revision_v1":raise ValueError("Invalid semantic evidence")
                groups.append(("Saved occurrence declaration changes",semantic.get("changes"),semantic.get("changes_truncated")))
        keys = ("geometry_source","geometry_engine","coordinate_alignment","length_unit","intersection_tolerance_m",
                "clearance_threshold_m","source_models","candidate_count","hard_clashes_confirmed",
                "surface_conflict_count","clearance_conflict_count","shared_global_id_count",
                "full_federation_or_clearance_checks_performed")
        heading = "IFC REVISION COMPARISON" if method in ("ifc_guid_mesh_revision_v1","ifc_guid_rigid_registered_revision_v1") else "IFC COORDINATION"
    else:
        raise ValueError("Unsupported saved BIM report")
    evidence = _canonical(record).encode("ascii")
    if len(evidence) > MAX_EVIDENCE_BYTES:
        raise ValueError("Saved BIM report exceeds evidence size budget")
    for _, rows, truncated in groups:
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("Saved report observations are malformed")
        if truncated is not None and type(truncated) is not bool:
            raise ValueError("Invalid source truncation state")
    out = BytesIO()
    pdf = canvas.Canvas(out, pagesize=letter, pageCompression=1)
    pdf.setTitle("KRAFZEN " + heading + " - Professional review required")
    pdf.setAuthor("KRAFZEN AI")
    page = 1
    y = 746

    def footer():
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawString(36, 32, "SOURCE MODEL EVIDENCE ONLY - PROFESSIONAL REVIEW REQUIRED")
        pdf.drawRightString(576, 32, str(page))

    def line(value, bold=False):
        nonlocal y, page
        text = " ".join(str(value).split()).encode("latin-1", errors="replace").decode("latin-1")
        for part in wrap(text, width=95, break_long_words=True, break_on_hyphens=False) or [""]:
            if y < 55:
                footer()
                pdf.showPage()
                page += 1
                y = 746
            pdf.setFont("Courier-Bold" if bold else "Courier", 9)
            pdf.drawString(36, y, part)
            y -= 12

    line("KRAFZEN AI | " + heading, True)
    line("Saved report: " + record["id"])
    line("Project: " + record["project_id"])
    line("Created by: " + record["created_by"])
    line("Saved at: " + str(record.get("created_at") or "not supplied"))
    line("Generated UTC: " + datetime.now(UTC).isoformat())
    line("Method: " + method)
    line("Saved record SHA-256: " + sha256(evidence).hexdigest())
    for i, (file_id, digest) in enumerate(sources, 1):
        line(f"Source {i} file ID: {file_id}")
        line(f"Source {i} SHA-256: {digest}")
    line("Coverage: " + ("PARTIAL" if result["analysis_partial"] else "Within recorded analysis scope"))
    line("Limitations", True)
    line(result["limitations"])
    line("Summary of saved evidence", True)
    for key in keys:
        if key in result:
            line(key + ": " + _canonical(result[key]))
    if method=="ifc_guid_rigid_registered_revision_v1":
        line("Candidate registration: "+_canonical(result["registration"]))
    if method in ("ifc_guid_mesh_revision_v1","ifc_guid_rigid_registered_revision_v1"):
        for key in ("counts", "unchanged_mesh_and_identity_count", "axis_extent_changed_count", "bounding_box_center_shift_count", "ambiguous_duplicate_guids", "missing_guid_count"):
            if key in revision:
                line(key + ": " + _canonical(revision[key]))
    if method in ("ifc_guid_mesh_revision_v1","ifc_guid_rigid_registered_revision_v1") and result.get("semantic_revision"):
        semantic=result["semantic_revision"]
        for key in ("counts","matched_product_count","unchanged_product_declaration_count","original_unsupported","revised_unsupported","limits"):
            line("Semantic "+key+": "+_canonical(semantic.get(key)))
    for title, rows, truncated in groups:
        line(title, True)
        line(f"PDF includes {min(len(rows), MAX_ROWS)} of {len(rows)} stored rows.")
        if truncated:
            line("Original analysis also recorded a truncated list.")
        for n, row in enumerate(rows[:MAX_ROWS], 1):
            row_text = _canonical(row)
            if len(row_text) > 1800:
                row_text = row_text[:1800] + " [PDF excerpt truncated; see saved JSON evidence]"
            line(f"{n}. {row_text}")
    line("For full stored details download the JSON evidence. Model evidence is not field verification or code approval.")
    footer()
    pdf.save()
    payload = out.getvalue()
    if not payload.startswith(b"%PDF-") or not 0 < len(payload) <= MAX_PDF_BYTES:
        raise ValueError("Report exceeds PDF size budget")
    return payload
