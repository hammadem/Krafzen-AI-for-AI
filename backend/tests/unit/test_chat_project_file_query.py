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


@pytest.mark.parametrize("question,mode,entity,name",[
    ("How many walls are in this model?","count","IfcWall",None),
    ('How many doors are there in "Office.ifc"?',"count","IfcDoor","Office.ifc"),
    ('List spaces in "Office.ifc"',"elements","IfcSpace","Office.ifc"),
    ("What is the total net slab area in this model?","quantity","IfcSlab",None),
    ("Show total gross space area in the model","quantity","IfcSpace",None)
])
def test_natural_model_questions(question,mode,entity,name):
    kind,filename,request=parse_file_question(question)
    assert (kind,filename,request.mode,request.entity_class)==("ifc",name,mode,entity)

def test_natural_declared_quantities_and_drawing_inspection():
    _,_,request=parse_file_question("What is the total net slab area in this model?")
    assert request.set_name=="Qto_SlabBaseQuantities" and request.property_name=="NetArea"
    assert parse_file_question("Extract dimensions from this drawing")==("dxf",None,None)
    assert parse_file_question('Inspect "Plan A.dxf"')==("dxf","Plan A.dxf",None)

def test_ambiguous_area_not_guessed():
    with pytest.raises(ValueError):
        parse_file_question("What is the total slab area?")


def test_named_storey_and_inventory_questions():
    kind,name,req=parse_file_question('How many walls are on floor "Level 1" in "Office.ifc"?')
    assert (kind,name,req.mode,req.entity_class,req.storey_name)==("ifc","Office.ifc","count","IfcWall","Level 1")
    _,_,req=parse_file_question('List spaces on storey "Ground"')
    assert req.mode=="elements" and req.storey_name=="Ground"
    _,name,req=parse_file_question('List floors in "Office.ifc"')
    assert name=="Office.ifc" and req.mode=="storeys"

def test_missing_property_question():
    _,name,req=parse_file_question('Which walls are missing property "FireRating" in set "Pset_WallCommon" in "Office.ifc"?')
    assert (name,req.mode,req.entity_class,req.property_name,req.set_name)==("Office.ifc","missing_property","IfcWall","FireRating","Pset_WallCommon")
    with pytest.raises(ValueError):
        parse_file_question('How many walls on floor "Level 1" in "Office.ifc" other project')


def test_exact_room_and_mep_questions():
    kind,name,req=parse_file_question('What are the dimensions of room "Reception" in "Office.ifc"?')
    assert (kind,name,req.mode,req.element_name)==("ifc","Office.ifc","room_dimensions","Reception")
    _,_,req=parse_file_question('How many pipes are in this model?')
    assert req.entity_class=="IfcPipeSegment" and req.mode=="count"
