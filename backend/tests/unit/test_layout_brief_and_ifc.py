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


COMPONENT_CLAUSES=[
    "column C1 at x 1 m y 1 m z 0 m width 300 mm length 300 mm height 2.8 m",
    "beam B1 at x 0 m y 1 m z 2.8 m width 4 m length 300 mm height 400 mm",
    "slab S1 at x 0 m y 0 m z -150 mm width 4 m length 4 m height 150 mm",
    "pipe P1 from x 0 m y 1 m z 2 m along +x length 4 m diameter 50 mm wall 2 mm",
    "duct D1 from x 1 m y 0 m z 2.3 m along +y length 3 m width 400 mm height 250 mm wall 2 mm",
]

def test_explicit_structural_and_mep_components_round_trip(tmp_path):
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.shape
    import ifcopenshell.util.placement
    from app.services.ifc_component_authoring import parse_component_clause
    from app.services.ifc_mesh_extraction import extract_ifc_mesh
    specs=[parse_component_clause(c) for c in COMPONENT_CLAUSES]
    raw,meta=build_space_ifc(parse_layout_brief(BRIEF)["spec"],2.8,{},specs)
    model=ifcopenshell.file.from_string(raw.decode())
    expected={"IfcColumn":.3*.3*2.8,"IfcBeam":4*.3*.4,"IfcSlab":4*4*.15,
              "IfcDuctSegment":(.4*.25-.396*.246)*3}
    for kind,volume in expected.items():
        entity,=model.by_type(kind)
        shape=ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(),entity)
        assert ifcopenshell.util.shape.get_volume(shape.geometry)==pytest.approx(volume,rel=1e-4)
    pipe,=model.by_type("IfcPipeSegment")
    solid=pipe.Representation.Representations[0].Items[0]
    assert solid.SweptArea.is_a("IfcCircleHollowProfileDef")
    assert solid.SweptArea.Radius==pytest.approx(.025)
    assert solid.SweptArea.WallThickness==pytest.approx(.002)
    assert solid.Depth==4
    assert len(ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(),pipe).geometry.verts)>0
    assert tuple(ifcopenshell.util.placement.get_local_placement(pipe.ObjectPlacement)[:3,2])==pytest.approx((1,0,0))
    assert {e.Name for r in model.by_type("IfcRelContainedInSpatialStructure") for e in r.RelatedElements} >= {"C1","B1","S1","P1","D1"}
    assert meta["component_count"]==5 and meta["engineering_accuracy_verified"] is False
    path=tmp_path/"components.ifc";path.write_bytes(raw)
    mesh=extract_ifc_mesh(str(path))
    assert {e["ifc_type"] for e in mesh["elements"]} >= set(expected)|{"IfcPipeSegment"}

@pytest.mark.parametrize("clause",[
    COMPONENT_CLAUSES[0].replace("300 mm","0 mm",1),
    COMPONENT_CLAUSES[0].replace("z 0 m ",""),
    COMPONENT_CLAUSES[3].replace("wall 2 mm","wall 30 mm"),
    COMPONENT_CLAUSES[4].replace("wall 2 mm","wall 125 mm"),
    COMPONENT_CLAUSES[3].replace("along +x","along diagonal"),
    COMPONENT_CLAUSES[3].replace("length 4 m","length 4"),
])
def test_incomplete_or_impossible_component_rejected(clause):
    from app.services.ifc_component_authoring import parse_component_clause
    with pytest.raises(ValueError):parse_component_clause(clause)


def test_duplicate_component_name_rejected():
    from app.services.ifc_component_authoring import parse_component_clause,validate_components
    c=parse_component_clause(COMPONENT_CLAUSES[0])
    with pytest.raises(ValueError):validate_components([c,dict(c,name="c1")])


def test_named_room_mesh_bounds_and_declared_quantities(tmp_path):
    from app.services.ifc_source_query import query_file
    spec=parse_layout_brief(BRIEF)["spec"]
    raw,_=build_space_ifc(spec,2.8)
    path=tmp_path/"spaces.ifc";path.write_bytes(raw)
    report=query_file(str(path),{"mode":"room_dimensions","entity_class":"IfcSpace","element_name":"reception"})
    assert report["geometry_status"]=="mesh_local_axis_aligned_bounds"
    assert report["local_geometry_extents_m"]==pytest.approx({"x":4.6,"y":3.6,"z":2.8})
    assert any(q["name"]=="NetFloorArea" and q["value"]==pytest.approx(16.56) for q in report["declared_quantities"])
    assert report["declared_storeys"][0]["name"]=="Concept level"
    assert query_file(str(path),{"mode":"room_dimensions","element_name":"not a room"})["status"]=="not_found_or_ambiguous"
