"""Source-bound native DXF revisions with bounded 2D entity operations."""
from hashlib import sha256
from io import StringIO
import json
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

import ezdxf
from app.services.dxf_layer_viewer import inspect_drawing, MAX_BYTES, MAX_ENTITIES

EDITABLE={"LINE","LWPOLYLINE","CIRCLE","ARC","TEXT"}


class EditOperation(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    action: Literal["move","copy","delete","layer","add_line","add_circle","add_text","rotate","scale"]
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
        "scale":{"action","handle","factor","x1","y1"}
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
    if op.action=="add_line":
        if (op.x1,op.y1)==(op.x2,op.y2):
            raise ValueError("A line must have two distinct endpoints")
        m.add_line((op.x1,op.y1),(op.x2,op.y2),dxfattribs={"layer":op.layer})
    elif op.action=="add_circle":
        m.add_circle((op.x1,op.y1),op.radius,dxfattribs={"layer":op.layer})
    elif op.action=="add_text":
        if any(ord(c)<32 for c in op.text) or "\\" in op.text or "%%" in op.text:
            raise ValueError("Use plain single-line annotation text")
        m.add_text(op.text,dxfattribs={"layer":op.layer,"height":op.height,"insert":(op.x1,op.y1)})
    else:
        entity=next((e for e in m if str(e.dxf.handle).upper()==op.handle.upper()),None)
        if entity is None or entity.dxftype() not in EDITABLE:
            raise ValueError("Select an editable modelspace entity")
        normal=entity.dxf.get("extrusion",(0,0,1)) if entity.dxf.is_supported("extrusion") else (0,0,1)
        if tuple(normal)!=(0,0,1):
            raise ValueError("Non-XY entity editing is unsupported")
        if op.action=="delete":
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
