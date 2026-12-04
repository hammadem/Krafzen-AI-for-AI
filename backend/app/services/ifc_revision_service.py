"""Compare real world-space IFC mesh evidence by stable GlobalId.

This is not semantic revision reconciliation or a model federation tool.
Changes in triangulation can change the fingerprint even for equivalent solids.
"""
import hashlib
import json
from collections import Counter
from math import isfinite

# Source meshes are rounded to 10 micrometres. Report a conservative 0.1 mm
# significance threshold, not a construction tolerance or acceptance limit.
DIMENSION_EVIDENCE_THRESHOLD_M = 0.0001


def _bounds(element):
    values = element['vertices']
    if not values or len(values) % 3 or not all(isfinite(v) and abs(v) <= 1e9 for v in values):
        raise ValueError('Invalid source mesh coordinates')
    lower = [min(values[i::3]) for i in range(3)]
    upper = [max(values[i::3]) for i in range(3)]
    return {'min_m': lower, 'max_m': upper,
            'extent_m': [round(b-a, 5) for a,b in zip(lower,upper)],
            'center_m': [round((a+b)/2, 6) for a,b in zip(lower,upper)]}


def _dimensional_evidence(before, after):
    a, b = _bounds(before), _bounds(after)
    delta = [round(y-x, 5) for x,y in zip(a['extent_m'],b['extent_m'])]
    center_shift = [round(y-x, 6) for x,y in zip(a['center_m'],b['center_m'])]
    return {'original_bounds': a, 'revised_bounds': b,
            'axis_extent_delta_m': delta, 'bounding_box_center_shift_m': center_shift,
            'extent_change_detected': any(abs(v) >= DIMENSION_EVIDENCE_THRESHOLD_M for v in delta),
            'center_shift_detected': any(abs(v) >= DIMENSION_EVIDENCE_THRESHOLD_M for v in center_shift),
            'threshold_m': DIMENSION_EVIDENCE_THRESHOLD_M,
            'scope': 'World-axis bounding box; not intrinsic dimensions, rigid translation or a verified construction deviation.'}



def _fingerprint(element: dict) -> str:
    vertices = element["vertices"]
    faces = element["triangles"]
    # IEEE signed zero can vary with BLAS/SVD ordering while describing
    # exactly the same point. Canonicalize the numeric representation before
    # hashing; do not loosen geometric precision or ignore actual movement.
    points = [tuple(0.0 if v == 0 else float(v) for v in vertices[i:i+3])
              for i in range(0, len(vertices), 3)]
    # Invariant under face order, vertex index order and triangle winding;
    # deliberately not invariant under a different tessellation of a surface.
    triangles = sorted(tuple(sorted(points[faces[i+j]] for j in range(3)))
                       for i in range(0, len(faces), 3))
    return hashlib.sha256(json.dumps(triangles, separators=(",", ":")).encode()).hexdigest()


def compare_ifc_mesh_revisions(before: dict, after: dict, automatic_registration: bool=False) -> dict:
    for model in (before, after):
        if model.get("type") != "ifc_true_mesh" or not model.get("elements"):
            raise ValueError("Real IFC tessellation is required")
    def index(model):
        counts = Counter(str(x.get("guid") or "") for x in model["elements"])
        duplicates = sorted(g for g, n in counts.items() if g and n > 1)
        items = {str(x["guid"]): x for x in model["elements"]
                 if x.get("guid") and counts[str(x["guid"])] == 1}
        return items, set(duplicates), counts.get("", 0)
    a, da, ma = index(before)
    b, db, mb = index(after)
    blocked = da | db
    for key in blocked:
        a.pop(key, None)
        b.pop(key, None)
    registration=None
    if automatic_registration:
        from app.services.ifc_rigid_registration import register_models,transform_element
        if before.get("length_unit")!="m" or after.get("length_unit")!="m":
            raise ValueError("Registration requires source meshes normalized to metres")
        registration=register_models(a,b)
        b={guid:transform_element(element,registration) for guid,element in b.items()}
    # Absence from a partial mesh is not proof of an added/removed IFC product.
    partial_a = bool(before.get("partial_model")) or bool(da or ma)
    partial_b = bool(after.get("partial_model")) or bool(db or mb)
    rows = []
    def add(guid, status, element, original=None):
        row = {"guid": guid, "change": status, "ifc_type": element["ifc_type"], "name": element["name"]}
        if original is not None:
            row["dimensional_evidence"] = _dimensional_evidence(original, element)
        else:
            row["observed_bounds"] = _bounds(element)
        rows.append(row)
    for guid in sorted(a.keys() - b.keys()):
        add(guid, "not_observed_in_revised" if partial_b else "removed_from_mesh", a[guid])
    for guid in sorted(b.keys() - a.keys()):
        add(guid, "not_observed_in_original" if partial_a else "added_to_mesh", b[guid])
    unchanged = 0
    for guid in sorted(a.keys() & b.keys()):
        if _fingerprint(a[guid]) != _fingerprint(b[guid]):
            add(guid, "tessellation_or_placement_changed", b[guid], a[guid])
        elif (a[guid]["ifc_type"], a[guid]["name"]) != (b[guid]["ifc_type"], b[guid]["name"]):
            add(guid, "name_or_type_changed", b[guid], a[guid])
        else:
            unchanged += 1
    return {
        "method": "ifc_guid_rigid_registered_revision_v1" if registration else "ifc_guid_mesh_revision_v1",
        **({"registration":registration} if registration else {}),
        "candidate_count": len(rows),
        "length_unit": "m",
        "candidates": [],
        "analysis_partial": partial_a or partial_b,
        "candidate_list_truncated": False,
        "hard_clashes_confirmed": 0,
        "coordinate_alignment": "candidate_rigid_guid_registration_not_survey_verified" if registration else "user_asserted_same_origin_axes_and_scale_not_verified",
        "revision": {
            "counts": dict(sorted(Counter(r["change"] for r in rows).items())),
            "unchanged_mesh_and_identity_count": unchanged,
            "axis_extent_changed_count": sum(r.get("dimensional_evidence", {}).get("extent_change_detected", False) for r in rows),
            "bounding_box_center_shift_count": sum(r.get("dimensional_evidence", {}).get("center_shift_detected", False) for r in rows),
            "ambiguous_duplicate_guids": sorted(blocked),
            "missing_guid_count": ma + mb,
            "changes": rows[:500],
            "changes_truncated": len(rows) > 500,
        },
        "requires_professional_review": True,
        "limitations": ("Automatic registration aligns stable product centroids; it can absorb actual common model movement and exact mesh fingerprints can overreport tiny tessellation changes. Excluded landmark GUIDs remain comparison candidates. No physical control, fitted scale or semantic model equivalence. " if registration else "")+"Comparison of bounded world-space tessellated representations by stable GlobalId. Added/removed refers to observed mesh products, not verified construction. Different mesh triangulation can produce a change without a physical change. Unobserved products in partial geometry remain uncertain. World-axis bounding extents and center shifts are calculated in metres; rotation can change both and they are not intrinsic dimensions or proof of translation. Properties, relationships, nonrepresented products and full IFC semantic equivalence are not compared.",
    }
