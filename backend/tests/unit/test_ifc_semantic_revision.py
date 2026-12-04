import ifcopenshell
from app.services.ifc_semantic_revision import compare_semantics
from tests.unit.test_ifc_native_coordination import create_real_solid

def test_real_ifc_property_change_without_geometry_change(tmp_path):
    a,b=tmp_path/"a.ifc",tmp_path/"b.ifc"
    create_real_solid(a)
    m=ifcopenshell.open(str(a));wall=m.by_type("IfcWall")[0];g=wall.GlobalId
    prop=m.create_entity("IfcPropertySingleValue",Name="Reference",NominalValue=m.create_entity("IfcLabel","old"))
    pset=m.create_entity("IfcPropertySet",GlobalId=ifcopenshell.guid.new(),Name="QA_Properties",HasProperties=[prop])
    m.create_entity("IfcRelDefinesByProperties",GlobalId=ifcopenshell.guid.new(),RelatedObjects=[wall],RelatingPropertyDefinition=pset)
    m.write(str(a))
    prop.NominalValue=m.create_entity("IfcLabel","revised");m.write(str(b))
    result=compare_semantics(str(a),str(b))
    rows=[r for r in result["changes"] if r.get("category")=="property"]
    assert len(rows)==1 and rows[0]["guid"]==g
    assert rows[0]["original"]["nominal"]["value"]=="old" and rows[0]["revised"]["nominal"]["value"]=="revised"
    assert result["full_semantic_equivalence_verified"] is False
    same=compare_semantics(str(a),str(a))
    assert same["changes"]==[] and same["matched_product_count"]>0
