"""Source-bound native DXF revisions with bounded 2D entity operations."""
from hashlib import sha256
from io import StringIO
from math import hypot, isfinite
import json
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

import ezdxf
from app.services.dxf_layer_viewer import inspect_drawing, MAX_BYTES, MAX_ENTITIES

EDITABLE={"LINE","LWPOLYLINE","CIRCLE","ARC","TEXT"}


class EditOperation(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    action: Literal["move","copy","delete","layer","add_line","add_circle","add_text","rotate","scale","add_arc","add_rectangle","add_polyline","set_line","offset_line","replace_text"]
    handle: str|None=Field(default=None,pattern=r"^[0-9A-Fa-f]{1,16}$")
    dx: float|None=Field(default=None,ge=-1e6,le=1e6,allow_inf_nan=False)
    dy: float|None=Field(default=None,ge=-1e6,le=1e6,allow_inf_nan=False)
    x1: float|None=Field(default=None,ge=-1e8,le=1e8,allow_inf_nan=False)
    y1: float|None=Field(default=None,ge=-1e8,le=1e8,allow_inf_nan=False)
    x2: float|None=Field(default=None,ge=-1e8,le=1e8,allow_inf_nan=False)
    y2: float|None=Field(default=None,ge=-1e8,le=1e8,allow_inf_nan=False)
    radius: float|None=Field(default=None,gt=0,le=1e6,allow_inf_nan=False)
    text: str|None=Field(default=None,min_length=1,max_length=240)
    height: float|None=Field(default=None,gt=0,le=1e5,allow_inf_nan=False)
    angle_deg: float|None=Field(default=None,ge=-360,le=360,allow_inf_nan=False)
    factor: float|None=Field(default=None,gt=0,le=100,allow_inf_nan=False)
    layer: str|None=Field(default=None,min_length=1,max_length=80)
    start_angle_deg: float|None=Field(default=None,ge=0,le=360,allow_inf_nan=False)
    end_angle_deg: float|None=Field(default=None,ge=0,le=360,allow_inf_nan=False)
    points: list[list[float]]|None=Field(default=None,min_length=2,max_length=100)
    closed: bool|None=None
    offset: float|None=Field(default=None,ge=-1e6,le=1e6,allow_inf_nan=False)


def edit_dxf(raw, operation):
    original=inspect_drawing(raw)
    op=EditOperation.model_validate(operation)
    data=op.model_dump(exclude_none=True)
    expected={
        "move":{"action","handle","dx","dy"},
        "copy":{"action","handle","dx","dy"},
        "delete":{"action","handle"},
        "layer":{"action","handle","layer"},
        "add_line":{"action","x1","y1","x2","y2","layer"},
        "add_circle":{"action","x1","y1","radius","layer"},
        "add_text":{"action","x1","y1","height","text","layer"},
        "rotate":{"action","handle","angle_deg","x1","y1"},
        "scale":{"action","handle","factor","x1","y1"},
        "add_arc":{"action","x1","y1","radius","start_angle_deg","end_angle_deg","layer"},
        "add_rectangle":{"action","x1","y1","x2","y2","layer"},
        "add_polyline":{"action","points","closed","layer"},
        "set_line":{"action","handle","x1","y1","x2","y2"},
        "offset_line":{"action","handle","offset"},
        "replace_text":{"action","handle","text"}
    }[op.action]
    if set(data)!=expected:
        raise ValueError("Complete exactly the selected editing operation")
    try:
        try: text=raw.decode("utf-8-sig")
        except UnicodeDecodeError: text=raw.decode("cp1252")
        doc=ezdxf.read(StringIO(text))
    except Exception as exc:
        raise ValueError("Unable to open source drawing") from exc
    if doc.dxfversion < "AC1021":
        raise ValueError("Save the source as DXF 2007 or newer before native editing")
    m=doc.modelspace()
    if op.layer:
        if not re.fullmatch(r"[A-Za-z0-9_ .-]{1,80}",op.layer) or not op.layer.strip():
            raise ValueError("Use a valid layer name")
        if not doc.layers.has_entry(op.layer):
            doc.layers.new(op.layer)
    if op.text is not None and (any(ord(c)<32 for c in op.text) or "\\" in op.text or "%%" in op.text):
        raise ValueError("Use plain single-line annotation text")
    if op.action=="add_arc":
        if (op.end_angle_deg-op.start_angle_deg)%360==0:
            raise ValueError("Arc sweep must be nonzero and less than a full circle")
        m.add_arc((op.x1,op.y1),op.radius,op.start_angle_deg%360,op.end_angle_deg%360,dxfattribs={"layer":op.layer})
    elif op.action=="add_rectangle":
        if op.x1==op.x2 or op.y1==op.y2:
            raise ValueError("Rectangle must have positive width and height")
        m.add_lwpolyline([(op.x1,op.y1),(op.x2,op.y1),(op.x2,op.y2),(op.x1,op.y2)],close=True,dxfattribs={"layer":op.layer})
    elif op.action=="add_polyline":
        if any(len(p)!=2 or any(not isfinite(v) or abs(v)>1e8 for v in p) for p in op.points):
            raise ValueError("Polyline requires bounded XY vertices")
        if op.closed and len(op.points)<3:
            raise ValueError("Closed polyline requires at least three vertices")
        if any(a==b for a,b in zip(op.points,op.points[1:])) or (op.closed and op.points[0]==op.points[-1]):
            raise ValueError("Polyline has duplicate consecutive vertices or an explicit duplicate closing vertex")
        m.add_lwpolyline(op.points,format="xy",close=op.closed,dxfattribs={"layer":op.layer})
    elif op.action=="add_line":
        if (op.x1,op.y1)==(op.x2,op.y2):
            raise ValueError("A line must have two distinct endpoints")
        m.add_line((op.x1,op.y1),(op.x2,op.y2),dxfattribs={"layer":op.layer})
    elif op.action=="add_circle":
        m.add_circle((op.x1,op.y1),op.radius,dxfattribs={"layer":op.layer})
    elif op.action=="add_text":
        m.add_text(op.text,dxfattribs={"layer":op.layer,"height":op.height,"insert":(op.x1,op.y1)})
    else:
        entity=next((e for e in m if str(e.dxf.handle).upper()==op.handle.upper()),None)
        if entity is None or entity.dxftype() not in EDITABLE:
            raise ValueError("Select an editable modelspace entity")
        normal=entity.dxf.get("extrusion",(0,0,1)) if entity.dxf.is_supported("extrusion") else (0,0,1)
        if tuple(normal)!=(0,0,1):
            raise ValueError("Non-XY entity editing is unsupported")
        if op.action in ("set_line","offset_line"):
            if entity.dxftype()!="LINE":
                raise ValueError("Select a LINE for endpoint or offset editing")
            a,b=entity.dxf.start,entity.dxf.end
            if abs(a.z-b.z)>1e-9:
                raise ValueError("Line editing requires a planar XY segment")
            if op.action=="set_line":
                if (op.x1,op.y1)==(op.x2,op.y2):
                    raise ValueError("A line must have two distinct endpoints")
                entity.dxf.start=(op.x1,op.y1,a.z)
                entity.dxf.end=(op.x2,op.y2,a.z)
            else:
                length=hypot(b.x-a.x,b.y-a.y)
                if not length or not op.offset:
                    raise ValueError("Offset requires a nonzero distance and segment length")
                # Positive offset is left of the directed segment; preserve source.
                dx=-(b.y-a.y)/length*op.offset
                dy=(b.x-a.x)/length*op.offset
                copied=entity.copy()
                copied.translate(dx,dy,0)
                m.add_entity(copied)
        elif op.action=="replace_text":
            if entity.dxftype()!="TEXT":
                raise ValueError("Select a TEXT entity to replace its annotation")
            entity.dxf.text=op.text
        elif op.action=="delete":
            m.delete_entity(entity)
        elif op.action=="layer":
            entity.dxf.layer=op.layer
        elif op.action in ("rotate","scale"):
            from ezdxf.math import Matrix44
            from math import radians
            if op.action=="rotate" and op.angle_deg==0 or op.action=="scale" and op.factor==1:
                raise ValueError("Specify a nontrivial transformation")
            transform=Matrix44.z_rotate(radians(op.angle_deg)) if op.action=="rotate" else Matrix44.scale(op.factor,op.factor,op.factor)
            entity.transform(Matrix44.chain(Matrix44.translate(-op.x1,-op.y1,0),transform,Matrix44.translate(op.x1,op.y1,0)))
        else:
            if op.dx==0 and op.dy==0:
                raise ValueError("Enter a nonzero displacement")
            if op.action=="copy":
                entity=entity.copy()
                m.add_entity(entity)
            entity.translate(op.dx,op.dy,0)
    if len(m)>MAX_ENTITIES:
        raise ValueError("Edited drawing exceeds modelspace entity limit")
    audit=doc.audit()
    if audit.errors or audit.fixes:
        raise ValueError("Edited DXF needs repairs; original retained")
    out=StringIO()
    doc.write(out)
    result=out.getvalue().encode("utf-8")
    if len(result)>MAX_BYTES:
        raise ValueError("Edited DXF exceeds file limit")
    preview=inspect_drawing(result)
    if preview["insunits"]!=original["insunits"]:
        raise RuntimeError("DXF units changed during editing")
    digest=sha256(json.dumps({"source_sha256":original["source_sha256"],"operation":data},
        sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    return result,preview,digest
