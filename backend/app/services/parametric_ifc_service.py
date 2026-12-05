"""Real IFC4 spatial concept from a validated native layout.

Measured spaces, optional nonstructural walls, and explicit structural/MEP concept geometry.
No engineered sizing, load/flow calculation or native RVT compatibility is claimed.
"""
from math import isfinite
from collections import Counter
from app.services.ifc_component_authoring import validate_components, author_components
from pydantic import BaseModel, ConfigDict, Field
from app.services.parametric_layout_service import LayoutSpec, build_layout_dxf

class WallModelOptions(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    door_height_m: float|None=Field(default=None,ge=.3,le=20,allow_inf_nan=False)
    window_sill_m: float|None=Field(default=None,ge=0,le=20,allow_inf_nan=False)
    window_height_m: float|None=Field(default=None,ge=.3,le=20,allow_inf_nan=False)


def build_space_ifc(raw_spec, height_m, wall_options=None, component_specs=None):
    import ifcopenshell
    import ifcopenshell.guid
    if not isinstance(height_m,(int,float)) or isinstance(height_m,bool) or not isfinite(height_m) or not 1<=height_m<=20:
        raise ValueError("Enter an explicit clear room height between 1 and 20 metres")
    spec=LayoutSpec.model_validate(raw_spec)
    _,geometry=build_layout_dxf(spec.model_dump())
    options=WallModelOptions.model_validate(wall_options) if wall_options is not None else None
    components=validate_components(component_specs)
    if options is not None:
        kinds={o.kind for room in spec.rooms for o in room.openings}
        if "door" in kinds and (options.door_height_m is None or options.door_height_m>=height_m):
            raise ValueError("Supply door clear height below wall height")
        if "window" in kinds and (options.window_sill_m is None or options.window_height_m is None or options.window_sill_m+options.window_height_m>=height_m):
            raise ValueError("Supply window sill and height below wall height")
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
    def rectangle_solid(w,l,h):
        profile=f.create_entity("IfcRectangleProfileDef",ProfileType="AREA",XDim=float(w),YDim=float(l),
            Position=f.create_entity("IfcAxis2Placement2D",Location=f.create_entity("IfcCartesianPoint",Coordinates=[0.0,0.0])))
        solid=f.create_entity("IfcExtrudedAreaSolid",SweptArea=profile,Position=axis(),ExtrudedDirection=f.create_entity("IfcDirection",DirectionRatios=[0.0,0.0,1.0]),Depth=float(h))
        representation=f.create_entity("IfcShapeRepresentation",ContextOfItems=body,RepresentationIdentifier="Body",RepresentationType="SweptSolid",Items=[solid])
        return f.create_entity("IfcProductDefinitionShape",Representations=[representation])

    spaces=[]
    walls=[]
    voids=[]
    for room in spec.rooms:
        t=room.wall_thickness_m
        w,l=room.exterior_width_m-2*t,room.exterior_length_m-2*t
        product=rectangle_solid(w,l,height_m)
        space=f.create_entity("IfcSpace",GlobalId=guid(),Name=room.room_name,Description="Measured clear-space concept; not construction approval",ObjectPlacement=placement(storey.ObjectPlacement,room.x_m+t+w/2,room.y_m+t+l/2),Representation=product,CompositionType="ELEMENT",PredefinedType="INTERNAL")
        spaces.append(space)
        quantities=f.create_entity("IfcElementQuantity",GlobalId=guid(),Name="Qto_SpaceBaseQuantities",Quantities=[
            f.create_entity("IfcQuantityArea",Name="NetFloorArea",AreaValue=float(w*l)),
            f.create_entity("IfcQuantityVolume",Name="NetVolume",VolumeValue=float(w*l*height_m)),
            f.create_entity("IfcQuantityLength",Name="Height",LengthValue=float(height_m))])
        f.create_entity("IfcRelDefinesByProperties",GlobalId=guid(),RelatedObjects=[space],RelatingPropertyDefinition=quantities)
        if options is not None:
            x,y=room.x_m,room.y_m
            W,L=room.exterior_width_m,room.exterior_length_m
            # Disjoint wall rectangles: N/S include the corners, E/W exclude
            # them. Neighboring envelopes retain their combined wall leaves.
            sides={"south":(x+W/2,y+t/2,W,t),"north":(x+W/2,y+L-t/2,W,t),
                   "west":(x+t/2,y+L/2,t,L-2*t),"east":(x+W-t/2,y+L/2,t,L-2*t)}
            for side,(cx,cy,wx,wy) in sides.items():
                wall=f.create_entity("IfcWall",GlobalId=guid(),Name=room.room_name+" "+side+" wall",
                    Description="Nonstructural concept wall; adjacent rooms retain individual wall leaves",
                    ObjectPlacement=placement(storey.ObjectPlacement,cx,cy,0),
                    Representation=rectangle_solid(wx,wy,height_m),PredefinedType="NOTDEFINED")
                walls.append(wall)
                for opening in room.openings:
                    if opening.side!=side:continue
                    center=opening.offset_m+opening.clear_width_m/2
                    z=0.0 if opening.kind=="door" else options.window_sill_m
                    h=options.door_height_m if opening.kind=="door" else options.window_height_m
                    # Extend through wall thickness only; no invented leaf,
                    # frame, lintel or manufacturer object is inserted.
                    if side in ("north","south"):
                        ox,oy=x+center-cx,0
                        ow,ol=opening.clear_width_m,t+.002
                    else:
                        ox,oy=0,y+center-cy
                        ow,ol=t+.002,opening.clear_width_m
                    opening_entity=f.create_entity("IfcOpeningElement",GlobalId=guid(),
                        Name=room.room_name+" "+side+" "+opening.kind+" clear opening",
                        Description="Concept opening void only; no door leaf or window frame specified",
                        ObjectPlacement=placement(wall.ObjectPlacement,ox,oy,z),
                        Representation=rectangle_solid(ow,ol,h),PredefinedType="OPENING")
                    f.create_entity("IfcRelVoidsElement",GlobalId=guid(),RelatingBuildingElement=wall,RelatedOpeningElement=opening_entity)
                    voids.append(opening_entity)
    aggregate(storey,spaces)
    component_products=author_components(f,storey,body,components,guid,point,axis,placement,rectangle_solid)
    if walls or component_products:
        f.create_entity("IfcRelContainedInSpatialStructure",GlobalId=guid(),RelatedElements=walls+component_products,RelatingStructure=storey)
    raw=f.to_string().encode("utf-8")
    reopened=ifcopenshell.file.from_string(raw.decode())
    if len(reopened.by_type("IfcSpace"))!=len(spaces) or len(reopened.by_type("IfcWall"))!=len(walls) or len(reopened.by_type("IfcOpeningElement"))!=len(voids):
        raise RuntimeError("IFC round trip failed")
    component_counts=dict(sorted(Counter(e.is_a() for e in component_products).items()))
    if any(len(reopened.by_type(kind))!=count for kind,count in component_counts.items()):
        raise RuntimeError("IFC component round trip failed")
    limitations=("Single-storey concept spaces, nonstructural wall solids and opening voids; shared walls retain two leaves. No door leaves, window frames or site/compliance verification." if options is not None else "Single-storey clear-space volumes; no walls, doors, windows, site survey or compliance verification.")
    if components:
        limitations+=" Explicitly placed structural boxes and straight hollow MEP segments only. No load-bearing design, materials, reinforcement, fittings, system connectivity, flow or capacity calculations, automatic clash clearance or construction approval."
    else:
        limitations+=" No structural or MEP model."
    return raw,{"type":"ifc","generation_method":"parametric_space_ifc_v1","schema":"IFC4","space_count":len(spaces),
                "clear_height_m":height_m,"wall_count":len(walls),"opening_void_count":len(voids),"wall_options":options.model_dump() if options else None,"units":"metres","spec_sha256":geometry["spec_sha256"],
                "engineering_accuracy_verified":False,"requires_professional_review":True,
                "component_count":len(components),"component_counts":component_counts,
                "component_specs":[c.model_dump(exclude_none=True) for c in components],"limitations":limitations}
