"""Measured building interpretation and genuine IFC interoperability."""
import pytest
from app.services.layout_brief_service import parse_layout_brief
from app.services.parametric_ifc_service import build_space_ifc
BRIEF="layout Office; room Reception at x 0 m y 0 m width 5000 mm length 400 cm wall 200 mm; room Meeting at x 5 m y 0 m width 4 m length 4 m wall 20 cm"

def test_measured_brief_mixed_units():
    result=parse_layout_brief(BRIEF)
    assert result["room_count"]==2
    assert result["spec"]["rooms"][0]["exterior_width_m"]==5
    assert result["spec"]["rooms"][1]["x_m"]==5
    assert result["interior_clear_area_m2"]==29.52

@pytest.mark.parametrize("command",[BRIEF+"; add stairs",BRIEF.replace("x 5 m","x 4 m"),BRIEF.replace("width 4 m","width 4"),BRIEF+";",BRIEF.replace("room Meeting","room Reception"),BRIEF.replace("wall 20 cm","wall 3 m")])
def test_invalid_or_incomplete_briefs_abstain(command):
    with pytest.raises(ValueError):parse_layout_brief(command)

def test_ifc_spatial_model_has_real_solid_geometry_and_quantities(tmp_path):
    import ifcopenshell
    import ifcopenshell.geom
    spec=parse_layout_brief(BRIEF)["spec"]
    raw,meta=build_space_ifc(spec,2.8)
    model=ifcopenshell.file.from_string(raw.decode())
    assert model.schema=="IFC4"
    assert len(model.by_type("IfcBuildingStorey"))==1
    assert len(model.by_type("IfcSpace"))==2
    assert len(model.by_type("IfcExtrudedAreaSolid"))==2
    assert all(s.Depth==2.8 for s in model.by_type("IfcExtrudedAreaSolid"))
    assert sum(q.AreaValue for q in model.by_type("IfcQuantityArea"))==pytest.approx(29.52)
    assert sum(q.VolumeValue for q in model.by_type("IfcQuantityVolume"))==pytest.approx(82.656)
    for space in model.by_type("IfcSpace"):
        shape=ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(),space)
        assert len(shape.geometry.verts)>=24
    assert meta["engineering_accuracy_verified"] is False
    assert not model.by_type("IfcWall")

@pytest.mark.parametrize("height",[0,float("nan"),21,True])
def test_invalid_ifc_height_rejected(height):
    with pytest.raises(ValueError):build_space_ifc(parse_layout_brief(BRIEF)["spec"],height)


def test_real_ifc_wall_and_opening_void(tmp_path):
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.shape
    spec=parse_layout_brief(BRIEF)["spec"]
    spec["rooms"][0]["openings"]=[{"kind":"door","side":"south","offset_m":1,"clear_width_m":.9},
        {"kind":"window","side":"north","offset_m":2,"clear_width_m":1.2}]
    raw,meta=build_space_ifc(spec,2.8,{"door_height_m":2.1,"window_sill_m":.9,"window_height_m":1.2})
    model=ifcopenshell.file.from_string(raw.decode())
    assert meta["wall_count"]==8 and meta["opening_void_count"]==2
    assert len(model.by_type("IfcRelVoidsElement"))==2
    assert len(model.by_type("IfcWall"))==8
    wall=next(w for w in model.by_type("IfcWall") if w.Name=="Reception south wall")
    shape=ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(),wall)
    assert ifcopenshell.util.shape.get_volume(shape.geometry)==pytest.approx(5*.2*2.8-.9*.2*2.1,abs=1e-5)
    assert not model.by_type("IfcDoor") and not model.by_type("IfcWindow")
    path=tmp_path/"walls.ifc";path.write_bytes(raw)
    from app.services.ifc_mesh_extraction import extract_ifc_mesh
    mesh=extract_ifc_mesh(str(path))
    assert len(mesh["elements"])==10
    assert not any(e["ifc_type"]=="IfcOpeningElement" for e in mesh["elements"])


@pytest.mark.parametrize("options",[{},{"door_height_m":2.9},{"door_height_m":2.1,"window_height_m":2.2,"window_sill_m":.9}])
def test_ifc_openings_require_explicit_compatible_vertical_measurements(options):
    spec=parse_layout_brief(BRIEF)["spec"]
    spec["rooms"][0]["openings"]=[{"kind":"door","side":"south","offset_m":1,"clear_width_m":.9},
        {"kind":"window","side":"north","offset_m":2,"clear_width_m":1.2}]
    with pytest.raises(ValueError):build_space_ifc(spec,2.8,options)


def test_chat_arrangement_and_source_revision():
    from app.services.layout_brief_service import parse_arrangement_brief,revise_layout
    report=parse_arrangement_brief("layout Test envelope width 10 m length 5 m gap 1 m rotation no; room A width 5 m length 4 m wall 200 mm; room B width 4 m length 4 m wall 200 mm")
    spec=report["geometry"]["spec"]
    assert spec["rooms"][1]["x_m"]==6
    updated=revise_layout(spec,"move room 2 to x 5 m y 0 m")
    assert updated["rooms"][1]["x_m"]==5 and spec["rooms"][1]["x_m"]==6
    with pytest.raises(ValueError):
        revise_layout(spec,"move room 2 to x 4 m y 0 m")
    with pytest.raises(ValueError):
        parse_arrangement_brief("layout Test envelope width 10 m length 5 m gap 1 m rotation no; room A width 5 m length 4 m wall 200 mm; door south at 1 m width 900 mm")
