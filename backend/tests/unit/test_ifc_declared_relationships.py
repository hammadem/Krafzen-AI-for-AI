import ifcopenshell
import ifcopenshell.guid
from app.services.ifc_source_query import query_file

def test_declared_architecture_and_system_graph(tmp_path):
    f=ifcopenshell.file(schema="IFC4")
    def entity(kind,name,**kwargs):
        return f.create_entity(kind,GlobalId=ifcopenshell.guid.new(),Name=name,**kwargs)
    a=entity("IfcSpace","Office");b=entity("IfcSpace","Hall");c=entity("IfcSpace","Other")
    wall=entity("IfcWall","Partition");opening=entity("IfcOpeningElement","Opening")
    door=entity("IfcDoor","Door A")
    fill=entity("IfcRelFillsElement","Fills",RelatingOpeningElement=opening,RelatedBuildingElement=door)
    void=entity("IfcRelVoidsElement","Voids",RelatingBuildingElement=wall,RelatedOpeningElement=opening)
    one=entity("IfcRelSpaceBoundary","Boundary 1",RelatingSpace=a,RelatedBuildingElement=door,PhysicalOrVirtualBoundary="PHYSICAL",InternalOrExternalBoundary="INTERNAL")
    two=entity("IfcRelSpaceBoundary","Boundary 2",RelatingSpace=b,RelatedBuildingElement=opening,PhysicalOrVirtualBoundary="PHYSICAL",InternalOrExternalBoundary="INTERNAL")
    entity("IfcRelSpaceBoundary","Boundary 3",RelatingSpace=c,RelatedBuildingElement=wall,PhysicalOrVirtualBoundary="PHYSICAL",InternalOrExternalBoundary="INTERNAL")
    p1=entity("IfcPipeSegment","Pipe 1");p2=entity("IfcPipeSegment","Pipe 2");p3=entity("IfcPipeSegment","Pipe 3")
    port1=entity("IfcDistributionPort","Port 1");port2=entity("IfcDistributionPort","Port 2")
    entity("IfcRelNests","Port owner 1",RelatingObject=p1,RelatedObjects=[port1])
    entity("IfcRelConnectsPortToElement","Port owner 2",RelatingPort=port2,RelatedElement=p2)
    link=entity("IfcRelConnectsPorts","Connect",RelatingPort=port1,RelatedPort=port2)
    system=entity("IfcDistributionSystem","Supply")
    group=entity("IfcRelAssignsToGroup","Assign",RelatingGroup=system,RelatedObjects=[p1,p2])
    path=tmp_path/"graph.ifc";f.write(str(path))
    def get(mode,e):return query_file(str(path),{"mode":mode,"element_guid":e.GlobalId})
    ds=get("door_spaces",door)
    assert {x["related"]["guid"] for x in ds["relationships"]}=={a.GlobalId,b.GlobalId}
    assert any(x["via_relation_step_ids"]==[fill.id()] for x in ds["relationships"])
    assert get("space_boundaries",a)["relationships"][0]["relation_step_id"]==one.id()
    host=get("opening_host",door)["relationships"][0]
    assert host["related"]["guid"]==wall.GlobalId and host["relation_step_id"]==void.id()
    assert get("system_members",system)["match_count"]==2
    assert get("port_connections",p1)["relationships"][0]["relation_step_id"]==link.id()
    assert get("port_connections",p3)["status"]=="no_declared_relationships"
    assert "not evidence of physical disconnection" in get("port_connections",p3)["limits"]
    assert query_file(str(path),{"mode":"door_spaces","element_name":"missing"})["status"]=="not_found_or_ambiguous"
