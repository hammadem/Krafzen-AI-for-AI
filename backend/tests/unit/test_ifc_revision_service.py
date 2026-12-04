from pathlib import Path
import ifcopenshell
import pytest
from app.services.ifc_mesh_extraction import extract_ifc_mesh
from app.services.ifc_revision_service import compare_ifc_mesh_revisions
from tests.unit.test_ifc_native_coordination import create_real_solid


def test_actual_ifc_revision_changed_geometry(tmp_path: Path):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    _, guid = create_real_solid(a)
    create_real_solid(b, offset=(1.0, 0.0, 0.0))
    model = ifcopenshell.open(str(b))
    model.by_type("IfcWall")[0].GlobalId = guid
    model.write(str(b))
    result = compare_ifc_mesh_revisions(extract_ifc_mesh(str(a)), extract_ifc_mesh(str(b)))
    assert result["revision"]["counts"] == {"tessellation_or_placement_changed": 1}
    assert result["revision"]["changes"][0]["guid"] == guid
    assert result["analysis_partial"] is False
    evidence = result["revision"]["changes"][0]["dimensional_evidence"]
    assert evidence["axis_extent_delta_m"] == pytest.approx([0,0,0])
    assert evidence["bounding_box_center_shift_m"] == pytest.approx([1,0,0])
    assert evidence["center_shift_detected"] is True
    assert evidence["extent_change_detected"] is False


def test_missing_from_partial_mesh_is_uncertain(tmp_path: Path):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    create_real_solid(a)
    create_real_solid(b)
    original, revised = extract_ifc_mesh(str(a)), extract_ifc_mesh(str(b))
    revised["partial_model"] = True
    result = compare_ifc_mesh_revisions(original, revised)
    assert result["revision"]["counts"]["not_observed_in_revised"] == 1
    assert "removed_from_mesh" not in result["revision"]["counts"]


def test_real_ifc_revision_resize_and_unit_normalization(tmp_path):
    a,b = tmp_path/"a.ifc",tmp_path/"b.ifc"
    _,guid=create_real_solid(a,dims=(2.0,.2,3.0))
    create_real_solid(b,dims=(3000.,200.,3000.))
    model=ifcopenshell.open(str(b))
    model.by_type("IfcWall")[0].GlobalId=guid
    model.by_type("IfcSIUnit")[0].Prefix="MILLI"
    model.write(str(b))
    before,after=extract_ifc_mesh(str(a)),extract_ifc_mesh(str(b))
    assert before["length_unit"]==after["length_unit"]=="m"
    result=compare_ifc_mesh_revisions(before,after)
    e=result["revision"]["changes"][0]["dimensional_evidence"]
    assert e["original_bounds"]["extent_m"]==pytest.approx([2,.2,3])
    assert e["revised_bounds"]["extent_m"]==pytest.approx([3,.2,3])
    assert e["axis_extent_delta_m"]==pytest.approx([1,0,0])
    assert result["revision"]["axis_extent_changed_count"]==1
    assert result["requires_professional_review"] is True


def test_native_ifc_rigid_registration_with_real_changed_product(tmp_path):
    import numpy as np
    a,b=tmp_path/"base.ifc",tmp_path/"registered.ifc"
    create_real_solid(a)
    original=ifcopenshell.open(str(a))
    wall=original.by_type("IfcWall")[0]
    points=[(0.,0.,0.),(4.,0.,0.),(0.,4.,0.),(0.,0.,4.),(5.,2.,1.),(2.,5.,3.),(3.,1.,5.),(6.,6.,6.)]
    for idx,point in enumerate(points):
        pos=original.create_entity("IfcAxis2Placement3D",Location=original.create_entity("IfcCartesianPoint",Coordinates=point))
        placement=original.create_entity("IfcLocalPlacement",RelativePlacement=pos)
        if idx==0:wall.ObjectPlacement=placement
        else:original.create_entity("IfcWall",GlobalId=ifcopenshell.guid.new(),Name=f"Landmark {idx}",ObjectPlacement=placement,Representation=wall.Representation)
    original.write(str(a)); revised=ifcopenshell.open(str(a))
    for idx,item in enumerate(revised.by_type("IfcWall")):
        placement=item.ObjectPlacement.RelativePlacement
        x,y,z=placement.Location.Coordinates
        placement.Location.Coordinates=(-y+15.,x-8.,z+3.+(1. if idx==7 else 0.))
        placement.RefDirection=revised.create_entity("IfcDirection",DirectionRatios=(0.,1.,0.))
    revised.write(str(b))
    result=compare_ifc_mesh_revisions(extract_ifc_mesh(str(a)),extract_ifc_mesh(str(b)),True)
    assert result["method"]=="ifc_guid_rigid_registered_revision_v1"
    assert result["registration"]["inlier_count"]==7
    assert result["registration"]["max_heldout_residual_m"]<1e-8
    assert result["revision"]["unchanged_mesh_and_identity_count"]==7
    assert result["revision"]["counts"]=={"tessellation_or_placement_changed":1}
    assert result["registration"]["physical_reference_verified"] is False
    from app.services.bim_pdf_service import build_saved_bim_pdf
    result["source_files"]=[{"file_id":"a","sha256":"a"*64},{"file_id":"b","sha256":"b"*64}]
    assert build_saved_bim_pdf({"id":"revision","project_id":"project","created_by":"owner","primary_file_id":"a","secondary_file_id":"b","alignment_user_asserted":False,"result":result},"coordination").startswith(b"%PDF-")
    with pytest.raises(ValueError):
        compare_ifc_mesh_revisions(extract_ifc_mesh(str(a)),{"type":"ifc_true_mesh","elements":extract_ifc_mesh(str(b))["elements"][:2],"length_unit":"m"},True)


def test_mesh_fingerprint_ignores_signed_zero_not_real_coordinate_change():
    from app.services.ifc_revision_service import _fingerprint
    a={"vertices":[0.,0.,0.,1.,0.,0.,0.,1.,0.],"triangles":[0,1,2]}
    b={"vertices":[-0.,0.,-0.,1.,-0.,0.,-0.,1.,-0.],"triangles":[0,1,2]}
    assert _fingerprint(a)==_fingerprint(b)
    b["vertices"][0]=0.00001
    assert _fingerprint(a)!=_fingerprint(b)
