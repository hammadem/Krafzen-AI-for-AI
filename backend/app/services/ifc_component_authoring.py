"""Explicitly positioned concept IFC components, never calculated engineering designs."""
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.services.cad_command_service import VALUE, metre

COORDINATE = r"(-?\d{1,5}(?:\.\d{1,6})?)\s*(mm|cm|m|ft|in)"
MAX_COMPONENTS = 40
IFC_CLASSES = {"column":"IfcColumn","beam":"IfcBeam","slab":"IfcSlab","pipe":"IfcPipeSegment","duct":"IfcDuctSegment"}


class ComponentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["column","beam","slab","pipe","duct"]
    name: str = Field(min_length=1,max_length=80,pattern=r"^[A-Za-z0-9_. -]+$")
    x_m: float = Field(ge=-10000,le=10000,allow_inf_nan=False)
    y_m: float = Field(ge=-10000,le=10000,allow_inf_nan=False)
    z_m: float = Field(ge=-10000,le=10000,allow_inf_nan=False)
    width_m: float | None = Field(default=None,ge=.001,le=1000,allow_inf_nan=False)
    length_m: float = Field(ge=.001,le=1000,allow_inf_nan=False)
    height_m: float | None = Field(default=None,ge=.001,le=1000,allow_inf_nan=False)
    diameter_m: float | None = Field(default=None,ge=.001,le=1000,allow_inf_nan=False)
    wall_m: float | None = Field(default=None,gt=0,le=100,allow_inf_nan=False)
    axis: Literal["+x","-x","+y","-y","+z","-z"] | None = None

    @model_validator(mode="after")
    def validate_profile(self):
        if not self.name.strip():
            raise ValueError("Component name is required")
        actual={k for k,v in self.model_dump().items() if v is not None}
        common={"kind","name","x_m","y_m","z_m","length_m"}
        fields=({"width_m","height_m"} if self.kind in {"column","beam","slab"} else
                {"diameter_m","wall_m","axis"} if self.kind=="pipe" else {"width_m","height_m","wall_m","axis"})
        if actual != common | fields:
            raise ValueError("Specify exactly the required component dimensions and placement")
        if self.kind=="pipe" and 2*self.wall_m>=self.diameter_m:
            raise ValueError("Pipe wall must leave a positive internal diameter")
        if self.kind=="duct" and 2*self.wall_m>=min(self.width_m,self.height_m):
            raise ValueError("Duct wall must leave a positive internal cross section")
        return self


def parse_component_clause(clause):
    prefix=r"(column|beam|slab) ([A-Za-z0-9_. -]{1,80}) at x "+COORDINATE+r" y "+COORDINATE+r" z "+COORDINATE
    m=re.fullmatch(prefix+r" width "+VALUE+r" length "+VALUE+r" height "+VALUE,clause,re.I)
    if m:
        data=dict(kind=m[1].lower(),name=m[2].strip(),x_m=metre(m[3],m[4]),y_m=metre(m[5],m[6]),z_m=metre(m[7],m[8]),
                  width_m=metre(m[9],m[10]),length_m=metre(m[11],m[12]),height_m=metre(m[13],m[14]))
    else:
        prefix=r"(pipe|duct) ([A-Za-z0-9_. -]{1,80}) from x "+COORDINATE+r" y "+COORDINATE+r" z "+COORDINATE+r" along ([+-][xyz]) length "+VALUE
        m=re.fullmatch(prefix+r" diameter "+VALUE+r" wall "+VALUE,clause,re.I)
        if m and m[1].lower()=="pipe":
            data=dict(kind="pipe",name=m[2].strip(),x_m=metre(m[3],m[4]),y_m=metre(m[5],m[6]),z_m=metre(m[7],m[8]),
                      axis=m[9].lower(),length_m=metre(m[10],m[11]),diameter_m=metre(m[12],m[13]),wall_m=metre(m[14],m[15]))
        else:
            m=re.fullmatch(prefix+r" width "+VALUE+r" height "+VALUE+r" wall "+VALUE,clause,re.I)
            if not m or m[1].lower()!="duct":
                raise ValueError("Specify component type, name, all coordinates, explicit units and all dimensions")
            data=dict(kind="duct",name=m[2].strip(),x_m=metre(m[3],m[4]),y_m=metre(m[5],m[6]),z_m=metre(m[7],m[8]),
                      axis=m[9].lower(),length_m=metre(m[10],m[11]),width_m=metre(m[12],m[13]),height_m=metre(m[14],m[15]),wall_m=metre(m[16],m[17]))
    return ComponentSpec.model_validate(data).model_dump(exclude_none=True)


def validate_components(raw):
    if raw is None:
        return []
    if not isinstance(raw,list) or len(raw)>MAX_COMPONENTS:
        raise ValueError("At most 40 explicit components per concept model")
    components=[ComponentSpec.model_validate(x) for x in raw]
    names=[x.name.strip().casefold() for x in components]
    if len(names)!=len(set(names)):
        raise ValueError("Component names must be unique")
    return components


AXES={
    "+x":((1.,0.,0.),(0.,1.,0.)), "-x":((-1.,0.,0.),(0.,-1.,0.)),
    "+y":((0.,1.,0.),(-1.,0.,0.)), "-y":((0.,-1.,0.),(1.,0.,0.)),
    "+z":((0.,0.,1.),(1.,0.,0.)), "-z":((0.,0.,-1.),(1.,0.,0.)),
}


def author_components(f, storey, body, components, guid, point, axis, placement, rectangle_solid):
    """Return actual IFC products. Boxes use minimum XYZ corner; MEP uses centerline start."""
    products=[]
    for c in components:
        if c.kind in {"column","beam","slab"}:
            position=placement(storey.ObjectPlacement,c.x_m+c.width_m/2,c.y_m+c.length_m/2,c.z_m)
            shape=rectangle_solid(c.width_m,c.length_m,c.height_m)
            description="Explicit rectangular concept envelope; no material, load, reinforcement or capacity calculation"
        else:
            z,x=AXES[c.axis]
            relative=f.create_entity("IfcAxis2Placement3D",Location=point(c.x_m,c.y_m,c.z_m),
                                    Axis=f.create_entity("IfcDirection",DirectionRatios=z),
                                    RefDirection=f.create_entity("IfcDirection",DirectionRatios=x))
            position=f.create_entity("IfcLocalPlacement",PlacementRelTo=storey.ObjectPlacement,RelativePlacement=relative)
            section_position=f.create_entity("IfcAxis2Placement2D",Location=f.create_entity("IfcCartesianPoint",Coordinates=(0.,0.)))
            if c.kind=="pipe":
                profile=f.create_entity("IfcCircleHollowProfileDef",ProfileType="AREA",Position=section_position,
                                        Radius=c.diameter_m/2,WallThickness=c.wall_m)
            else:
                profile=f.create_entity("IfcRectangleHollowProfileDef",ProfileType="AREA",Position=section_position,
                                        XDim=c.width_m,YDim=c.height_m,WallThickness=c.wall_m)
            solid=f.create_entity("IfcExtrudedAreaSolid",SweptArea=profile,Position=axis(),
                                  ExtrudedDirection=f.create_entity("IfcDirection",DirectionRatios=(0.,0.,1.)),Depth=c.length_m)
            representation=f.create_entity("IfcShapeRepresentation",ContextOfItems=body,RepresentationIdentifier="Body",RepresentationType="SweptSolid",Items=[solid])
            shape=f.create_entity("IfcProductDefinitionShape",Representations=[representation])
            description="Explicit straight hollow concept segment; no system, fittings, flow, sizing, slope, pressure or load validation"
        product=f.create_entity(IFC_CLASSES[c.kind],GlobalId=guid(),Name=c.name,
                                Description=description,ObjectPlacement=position,Representation=shape,PredefinedType="NOTDEFINED")
        products.append(product)
    return products
