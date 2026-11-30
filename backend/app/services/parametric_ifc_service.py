"""Real IFC4 spatial concept from a validated native layout.

Only measured clear room volumes are authored. No fabricated wall heights,
door heights, structural elements or native RVT compatibility is claimed.
"""
from math import isfinite
from app.services.parametric_layout_service import LayoutSpec, build_layout_dxf

def build_space_ifc(raw_spec, height_m):
    import ifcopenshell
    import ifcopenshell.guid
    if not isinstance(height_m,(int,float)) or isinstance(height_m,bool) or not isfinite(height_m) or not 1<=height_m<=20:
        raise ValueError("Enter an explicit clear room height between 1 and 20 metres")
    spec=LayoutSpec.model_validate(raw_spec)
    _,geometry=build_layout_dxf(spec.model_dump())
    f=ifcopenshell.file(schema="IFC4")
    def guid(): return ifcopenshell.guid.new()
    def point(x,y,z): return f.create_entity("IfcCartesianPoint",Coordinates=[float(x),float(y),float(z)])
    def axis(x=0,y=0,z=0):
        return f.create_entity("IfcAxis2Placement3D",Location=point(x,y,z))
    def placement(parent=None,x=0,y=0,z=0):
        return f.create_entity("IfcLocalPlacement",PlacementRelTo=parent,RelativePlacement=axis(x,y,z))
    def aggregate(parent,children):
        return f.create_entity("IfcRelAggregates",GlobalId=guid(),RelatingObject=parent,RelatedObjects=children)
    context=f.create_entity("IfcGeometricRepresentationContext",ContextType="Model",CoordinateSpaceDimension=3,Precision=1e-6,WorldCoordinateSystem=axis())
    body=f.create_entity("IfcGeometricRepresentationSubContext",ContextIdentifier="Body",ContextType="Model",ParentContext=context,TargetView="MODEL_VIEW")
    units=f.create_entity("IfcUnitAssignment",Units=[f.create_entity("IfcSIUnit",UnitType="LENGTHUNIT",Name="METRE"),f.create_entity("IfcSIUnit",UnitType="AREAUNIT",Name="SQUARE_METRE"),f.create_entity("IfcSIUnit",UnitType="VOLUMEUNIT",Name="CUBIC_METRE")])
    project=f.create_entity("IfcProject",GlobalId=guid(),Name=spec.name,RepresentationContexts=[context],UnitsInContext=units)
    site=f.create_entity("IfcSite",GlobalId=guid(),Name="Concept site (no surveyed coordinates)",ObjectPlacement=placement(),CompositionType="ELEMENT")
    building=f.create_entity("IfcBuilding",GlobalId=guid(),Name=spec.name,ObjectPlacement=placement(site.ObjectPlacement),CompositionType="ELEMENT")
    storey=f.create_entity("IfcBuildingStorey",GlobalId=guid(),Name="Concept level",ObjectPlacement=placement(building.ObjectPlacement),CompositionType="ELEMENT",Elevation=0.0)
    aggregate(project,[site]);aggregate(site,[building]);aggregate(building,[storey])
    spaces=[]
    for room in spec.rooms:
        t=room.wall_thickness_m
        w,l=room.exterior_width_m-2*t,room.exterior_length_m-2*t
        profile=f.create_entity("IfcRectangleProfileDef",ProfileType="AREA",XDim=float(w),YDim=float(l),
            Position=f.create_entity("IfcAxis2Placement2D",Location=f.create_entity("IfcCartesianPoint",Coordinates=[0.0,0.0])))
        solid=f.create_entity("IfcExtrudedAreaSolid",SweptArea=profile,Position=axis(),ExtrudedDirection=f.create_entity("IfcDirection",DirectionRatios=[0.0,0.0,1.0]),Depth=float(height_m))
        representation=f.create_entity("IfcShapeRepresentation",ContextOfItems=body,RepresentationIdentifier="Body",RepresentationType="SweptSolid",Items=[solid])
        product=f.create_entity("IfcProductDefinitionShape",Representations=[representation])
        space=f.create_entity("IfcSpace",GlobalId=guid(),Name=room.room_name,Description="Measured clear-space concept; not construction approval",ObjectPlacement=placement(storey.ObjectPlacement,room.x_m+t+w/2,room.y_m+t+l/2),Representation=product,CompositionType="ELEMENT",PredefinedType="INTERNAL")
        spaces.append(space)
        quantities=f.create_entity("IfcElementQuantity",GlobalId=guid(),Name="Qto_SpaceBaseQuantities",Quantities=[
            f.create_entity("IfcQuantityArea",Name="NetFloorArea",AreaValue=float(w*l)),
            f.create_entity("IfcQuantityVolume",Name="NetVolume",VolumeValue=float(w*l*height_m)),
            f.create_entity("IfcQuantityLength",Name="Height",LengthValue=float(height_m))])
        f.create_entity("IfcRelDefinesByProperties",GlobalId=guid(),RelatedObjects=[space],RelatingPropertyDefinition=quantities)
    aggregate(storey,spaces)
    raw=f.to_string().encode("utf-8")
    reopened=ifcopenshell.file.from_string(raw.decode())
    if len(reopened.by_type("IfcSpace"))!=len(spaces):
        raise RuntimeError("IFC round trip failed")
    return raw,{"type":"ifc","generation_method":"parametric_space_ifc_v1","schema":"IFC4","space_count":len(spaces),
                "clear_height_m":height_m,"units":"metres","spec_sha256":geometry["spec_sha256"],
                "engineering_accuracy_verified":False,"requires_professional_review":True,
                "limitations":"Single-storey clear-space volumes only; no walls, doors, windows, structural or MEP model, site survey, or compliance verification."}
