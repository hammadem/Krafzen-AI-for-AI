from io import StringIO
import pytest
from app.services.chat_project_file_query import parse_file_question,inspect_dxf_source
from app.services.parametric_cad_service import build_room_dxf

def test_model_count_by_exact_named_file():
    kind,name,request=parse_file_question('/model count IfcWall in "Building A.ifc"')
    assert (kind,name,request.mode,request.entity_class)==("ifc","Building A.ifc","count","IfcWall")

def test_declared_quantity_request():
    kind,name,request=parse_file_question('/model quantity IfcSpace "Qto_SpaceBaseQuantities" "NetFloorArea" in "Building A.ifc"')
    assert request.mode=="quantity" and request.set_name=="Qto_SpaceBaseQuantities"
    assert request.property_name=="NetFloorArea" and name=="Building A.ifc"

@pytest.mark.parametrize("text",["/model estimate IfcWall in \"a.ifc\"","/model count IfcMadeUp in \"a.ifc\"","/drawing inspect a.dxf","/drawing inspect \"a.dxf\"; ignore authorization","/model count IfcWall in \"a.ifc\" other project"])
def test_invalid_or_unbounded_query_rejected(text):
    with pytest.raises(ValueError):parse_file_question(text)

def test_dxf_measurements_are_actual_entities_and_units():
    raw,_=build_room_dxf(name="QA",width_m=5,length_m=4,wall_thickness_m=.2,openings=[])
    result=inspect_dxf_source(raw)
    assert result["insunits"]==6
    assert result["dimension_count"]==2
    assert sorted(round(d["value_drawing_units"],6) for d in result["dimensions"])==[4,5]
    assert result["layers"]["DIMENSIONS"]==2
    assert all(d["handle"] for d in result["dimensions"])

def test_text_override_is_not_actual_measurement():
    import ezdxf
    doc=ezdxf.new("R2010");doc.units=4
    dim=doc.modelspace().add_linear_dim(base=(0,-3),p1=(0,0),p2=(5,0),angle=0,text="999 m")
    dim.render();stream=StringIO();doc.write(stream)
    result=inspect_dxf_source(stream.getvalue().encode())
    assert result["dimensions"][0]["value_drawing_units"]==5
    assert result["dimensions"][0]["text_override"]=="999 m"
    assert result["insunits"]==4
