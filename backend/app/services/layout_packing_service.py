"""Deterministic bounded placement of measured rectangular room envelopes.

A feasibility suggestion, not an architect-designed or compliant plan.
"""
from pydantic import BaseModel, ConfigDict, Field
from app.services.parametric_layout_service import build_layout_dxf

class MeasuredRoom(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    room_name: str=Field(min_length=1,max_length=80)
    exterior_width_m: float=Field(ge=1,le=100,allow_inf_nan=False)
    exterior_length_m: float=Field(ge=1,le=100,allow_inf_nan=False)
    wall_thickness_m: float=Field(ge=.05,le=5,allow_inf_nan=False)

class PackingSpec(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    name:str=Field(min_length=1,max_length=80)
    envelope_width_m:float=Field(ge=1,le=100,allow_inf_nan=False)
    envelope_length_m:float=Field(ge=1,le=100,allow_inf_nan=False)
    gap_m:float=Field(ge=0,le=10,allow_inf_nan=False)
    allow_rotation:bool=False
    rooms:list[MeasuredRoom]=Field(min_length=2,max_length=12)

def propose_packed_layout(raw):
    spec=PackingSpec.model_validate(raw)
    rooms=sorted(enumerate(spec.rooms),key=lambda p:(-p[1].exterior_width_m*p[1].exterior_length_m,p[0]))
    if sum(r.exterior_width_m*r.exterior_length_m for _,r in rooms)>spec.envelope_width_m*spec.envelope_length_m+1e-7:
        raise ValueError("Measured rooms exceed the supplied envelope area")
    placed=[]
    nodes=0
    gap=spec.gap_m
    eps=1e-7
    def search(i):
        nonlocal nodes
        if i==len(rooms):return True
        if nodes>=12000:return False
        idx,r=rooms[i]
        orientations=[(r.exterior_width_m,r.exterior_length_m,False)]
        if spec.allow_rotation and r.exterior_width_m!=r.exterior_length_m:
            orientations.append((r.exterior_length_m,r.exterior_width_m,True))
        xs=sorted({0.0,*[round(p["x_m"]+p["exterior_width_m"]+gap,9) for p in placed]})
        ys=sorted({0.0,*[round(p["y_m"]+p["exterior_length_m"]+gap,9) for p in placed]})
        for y in ys:
            for x in xs:
                for w,l,rotated in orientations:
                    nodes+=1
                    if nodes>12000:return False
                    if x+w>spec.envelope_width_m+eps or y+l>spec.envelope_length_m+eps:continue
                    if any(not (x+w+gap<=p["x_m"]+eps or p["x_m"]+p["exterior_width_m"]+gap<=x+eps or
                        y+l+gap<=p["y_m"]+eps or p["y_m"]+p["exterior_length_m"]+gap<=y+eps) for p in placed):continue
                    placed.append({"room_name":r.room_name,"x_m":x,"y_m":y,"exterior_width_m":w,
                        "exterior_length_m":l,"wall_thickness_m":r.wall_thickness_m,"openings":[],
                        "_index":idx,"_rotated":rotated})
                    if search(i+1):return True
                    placed.pop()
        return False
    if not search(0):
        raise ValueError("No arrangement found within the supplied envelope and bounded search; revise constraints or place rooms manually")
    placed.sort(key=lambda p:p["_index"])
    rotated=[p["room_name"] for p in placed if p.pop("_rotated")]
    for p in placed:p.pop("_index")
    _,geometry=build_layout_dxf({"name":spec.name,"rooms":placed})
    return {"geometry":geometry,"requires_confirmation":True,"placement":{"method":"bounded_bottom_left_v1",
        "envelope_width_m":spec.envelope_width_m,"envelope_length_m":spec.envelope_length_m,
        "gap_m":gap,"rotated_rooms":rotated,"candidate_count":nodes,
        "limitations":"Feasibility only; no entrances, circulation, stairs, openings, accessibility, site or engineering compliance. Add openings and verify room connectivity before use."}}
