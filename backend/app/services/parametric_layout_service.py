"""Native positioned rectangular room layouts; no inferred geometry.

Coordinates and dimensions are supplied by the caller in metres. Adjacent
outer envelopes may meet; their explicit wall thicknesses are retained.
Shared openings must be paired doors on both sides with identical global
intervals. This is a 2D concept, not a construction or structural model.
"""
from collections import defaultdict
from hashlib import sha256
from io import StringIO
import json
from typing import Literal

import ezdxf
from pydantic import BaseModel, ConfigDict, Field

from app.services.parametric_cad_service import build_room_dxf

EPS = 1e-7


class LayoutOpening(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["door", "window"]
    side: Literal["north", "south", "east", "west"]
    offset_m: float = Field(gt=0, allow_inf_nan=False)
    clear_width_m: float = Field(gt=0, allow_inf_nan=False)


class PlacedRoom(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    room_name: str = Field(min_length=1, max_length=80)
    x_m: float = Field(ge=0, le=100, allow_inf_nan=False)
    y_m: float = Field(ge=0, le=100, allow_inf_nan=False)
    exterior_width_m: float = Field(ge=1, le=100, allow_inf_nan=False)
    exterior_length_m: float = Field(ge=1, le=100, allow_inf_nan=False)
    wall_thickness_m: float = Field(ge=.05, le=5, allow_inf_nan=False)
    openings: list[LayoutOpening] = Field(max_length=20)


class LayoutSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=80)
    rooms: list[PlacedRoom] = Field(min_length=2, max_length=12)


def _round(value):
    return round(float(value), 9)


def _shared_openings(a, b, side_a, side_b, lo, hi, axis):
    def intervals(room, side):
        start = room.x_m if axis == "x" else room.y_m
        out = []
        for opening in room.openings:
            if opening.side != side:
                continue
            low = _round(start + opening.offset_m)
            high = _round(low + opening.clear_width_m)
            if min(high, hi) - max(low, lo) <= EPS:
                continue
            if low < lo - EPS or high > hi + EPS:
                raise ValueError("Opening crosses a shared wall boundary")
            if opening.kind != "door":
                raise ValueError("Windows cannot face an adjacent room envelope")
            out.append((low, high))
        return sorted(out)

    left, right = intervals(a, side_a), intervals(b, side_b)
    if len(left) != len(right) or any(
        abs(x-u)>EPS or abs(y-v)>EPS for (x,y),(u,v) in zip(left,right)
    ):
        raise ValueError("Shared doors must have matching openings in both rooms")
    return len(left)


def _adjacencies(rooms):
    records = []
    for i,a in enumerate(rooms):
        ax, ay = a.x_m+a.exterior_width_m, a.y_m+a.exterior_length_m
        for b in rooms[i+1:]:
            bx, by = b.x_m+b.exterior_width_m, b.y_m+b.exterior_length_m
            xlo, xhi = max(a.x_m,b.x_m), min(ax,bx)
            ylo, yhi = max(a.y_m,b.y_m), min(ay,by)
            if xhi-xlo>EPS and yhi-ylo>EPS:
                raise ValueError("Room exterior envelopes overlap")
            edge = None
            if yhi-ylo>EPS and abs(ax-b.x_m)<=EPS:
                edge=("east","west",ylo,yhi,"y")
            elif yhi-ylo>EPS and abs(bx-a.x_m)<=EPS:
                edge=("west","east",ylo,yhi,"y")
            elif xhi-xlo>EPS and abs(ay-b.y_m)<=EPS:
                edge=("north","south",xlo,xhi,"x")
            elif xhi-xlo>EPS and abs(by-a.y_m)<=EPS:
                edge=("south","north",xlo,xhi,"x")
            if edge:
                sa,sb,lo,hi,axis=edge
                count=_shared_openings(a,b,sa,sb,lo,hi,axis)
                records.append({"room_a":a.room_name,"room_b":b.room_name,
                    "side_a":sa,"side_b":sb,"shared_span_m":_round(hi-lo),
                    "paired_door_count":count,
                    "combined_wall_thickness_m":_round(a.wall_thickness_m+b.wall_thickness_m)})
    return records


def build_layout_dxf(raw_spec):
    spec=LayoutSpec.model_validate(raw_spec)
    names=[room.room_name.strip().casefold() for room in spec.rooms]
    if len(set(names)) != len(names):
        raise ValueError("Room names must be unique")
    if not spec.name.strip() or any(ord(c)<32 for c in spec.name):
        raise ValueError("Invalid layout name")
    if any(room.x_m+room.exterior_width_m>100 or room.y_m+room.exterior_length_m>100 for room in spec.rooms):
        raise ValueError("Layout must fit the 100 m by 100 m concept boundary")
    normalized=spec.model_dump()
    digest=sha256(json.dumps(normalized,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    adjacency=_adjacencies(spec.rooms)
    doc=ezdxf.new("R2010",setup=True)
    doc.units=6
    doc.header["$MEASUREMENT"]=1
    colors={"WALLS":7,"DOORS":2,"WINDOWS":4,"JAMBS":8,"DIMENSIONS":6,"NOTES":7}
    for layer,color in colors.items():
        if not doc.layers.has_entry(layer):
            doc.layers.new(layer,dxfattribs={"color":color})
    m=doc.modelspace()
    segments=defaultdict(list)
    details=[]
    for room in spec.rooms:
        raw,geometry=build_room_dxf(name=room.room_name,
            width_m=room.exterior_width_m,length_m=room.exterior_length_m,
            wall_thickness_m=room.wall_thickness_m,
            openings=[o.model_dump() for o in room.openings])
        source=ezdxf.read(StringIO(raw.decode("utf-8")))
        dx,dy=room.x_m,room.y_m
        for e in source.modelspace():
            layer=e.dxf.layer
            if e.dxftype()=="LINE":
                a=(_round(e.dxf.start.x+dx),_round(e.dxf.start.y+dy))
                b=(_round(e.dxf.end.x+dx),_round(e.dxf.end.y+dy))
                if layer=="WALLS":
                    if abs(a[1]-b[1])<=EPS:
                        segments[("h",a[1])].append(sorted((a[0],b[0])))
                    elif abs(a[0]-b[0])<=EPS:
                        segments[("v",a[0])].append(sorted((a[1],b[1])))
                    else:
                        raise ValueError("Unexpected nonorthogonal wall")
                else:
                    m.add_line(a,b,dxfattribs={"layer":layer})
            elif e.dxftype()=="TEXT":
                p=e.dxf.insert
                m.add_text(e.dxf.text,dxfattribs={"layer":layer,"height":e.dxf.height,
                    "insert":(p.x+dx,p.y+dy)})
        w,l=room.exterior_width_m,room.exterior_length_m
        for p1,p2,base,angle in [
            ((dx,dy),(dx+w,dy),(dx+w/2,dy-.35),0),
            ((dx,dy),(dx,dy+l),(dx-.35,dy+l/2),90)]:
            m.add_linear_dim(base=base,p1=p1,p2=p2,angle=angle,
                dimstyle="EZDXF",dxfattribs={"layer":"DIMENSIONS"},
                override={"dimtxt":.10,"dimasz":.08,"dimdec":3}).render()
        details.append({"room_name":room.room_name,"x_m":dx,"y_m":dy,
            "exterior_width_m":w,"exterior_length_m":l,
            "interior_clear_area_m2":geometry["interior_clear_area_m2"]})
    # Union collinear wall intervals so coincident adjacent outer edges are
    # not doubled. A paired opening remains a gap on both shared faces.
    for (axis,coord),intervals in segments.items():
        merged=[]
        for low,high in sorted(intervals):
            if merged and low <= merged[-1][1]+EPS:
                merged[-1][1]=max(merged[-1][1],high)
            else:
                merged.append([low,high])
        for low,high in merged:
            if high-low>EPS:
                a,b=((low,coord),(high,coord)) if axis=="h" else ((coord,low),(coord,high))
                m.add_line(a,b,dxfattribs={"layer":"WALLS"})
    top=max(room.y_m+room.exterior_length_m for room in spec.rooms)
    m.add_text(spec.name.strip()+" | 2D CONCEPT - PROFESSIONAL REVIEW REQUIRED",
        dxfattribs={"layer":"NOTES","height":.18,"insert":(0,top+.6)})
    audit=doc.audit()
    if audit.errors:
        raise RuntimeError("Native layout failed DXF integrity checks")
    out=StringIO()
    doc.write(out)
    result={"type":"cad","generation_method":"parametric_layout_v1",
        "spec":normalized,"spec_sha256":digest,"room_count":len(spec.rooms),
        "rooms":details,"adjacencies":adjacency,"units":"metres","autocad_insunits":6,
        "interior_clear_area_m2":round(sum(d["interior_clear_area_m2"] for d in details),6),
        "engineering_accuracy_verified":False,"requires_professional_review":True,
        "limitations":"Explicit rectangular envelopes only. Adjacent rooms retain combined wall thickness; no automatic egress, structural, MEP, site, accessibility or building code verification. No automatic room placement."}
    return out.getvalue().encode("utf-8"),result
