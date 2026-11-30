"""Bounded, read-only DXF modelspace layer inspection for the design workspace.

Geometry is returned as data, never as executable drawing-supplied markup.
A viewer is not a CAD authoring engine or a dimensional compliance check.
"""
from collections import Counter, defaultdict
from io import StringIO
from math import cos, sin, pi, isfinite
from hashlib import sha256

import ezdxf

from app.services.dxf_preview_service import MAX_BYTES, MAX_ENTITIES

MAX_VERTICES = 100000


def inspect_drawing(raw: bytes):
    if not isinstance(raw, bytes) or not raw or len(raw)>MAX_BYTES or b"\x00" in raw[:128]:
        raise ValueError("Unsupported or oversized DXF source")
    try:
        try:
            text=raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text=raw.decode("cp1252")
        doc=ezdxf.read(StringIO(text))
    except Exception as exc:
        raise ValueError("Drawing could not be parsed") from exc
    points=[]
    layers=defaultdict(lambda: {"counts":Counter(), "visible_count":0, "omitted_count":0, "shapes":[]})
    total=0

    def point(x,y):
        x,y=float(x),float(y)
        if not all(isfinite(v) and abs(v)<1e10 for v in (x,y)):
            raise ValueError("Invalid or excessive drawing coordinates")
        return [x,y]

    def append(layer, shape, bounds):
        if len(points)+len(bounds)>MAX_VERTICES:
            raise ValueError("Drawing preview exceeds vertex budget")
        points.extend(bounds)
        layer["shapes"].append(shape)

    def render(e, layer):
        kind=e.dxftype()
        # This is an XY modelspace projection; non-default OCS normals require
        # a full CAD renderer and are omitted rather than projected incorrectly.
        normal=e.dxf.get("extrusion",(0,0,1)) if e.dxf.is_supported("extrusion") else (0,0,1)
        if tuple(normal)!=(0,0,1):
            return False
        if kind=="LINE":
            a,b=point(*tuple(e.dxf.start)[:2]),point(*tuple(e.dxf.end)[:2])
            append(layer,{"kind":"poly","points":[a,b],"closed":False},[a,b])
        elif kind=="LWPOLYLINE":
            if len(e)>MAX_VERTICES-len(points):
                raise ValueError("Drawing preview exceeds vertex budget")
            vs=list(e.get_points("xyb"))
            if len(vs)<2 or any(abs(float(v[2]))>1e-12 for v in vs):
                return False
            p=[point(v[0],v[1]) for v in vs]
            append(layer,{"kind":"poly","points":p,"closed":bool(e.closed)},p)
        elif kind in ("CIRCLE","ARC"):
            x,y=point(*tuple(e.dxf.center)[:2]); radius=float(e.dxf.radius)
            if not isfinite(radius) or radius<=0 or radius>=1e10:
                raise ValueError("Invalid drawing radius")
            if kind=="CIRCLE":
                append(layer,{"kind":"circle","center":[x,y],"radius":radius},
                       [point(x-radius,y-radius),point(x+radius,y+radius)])
            else:
                start,end=float(e.dxf.start_angle),float(e.dxf.end_angle)
                if not all(isfinite(v) for v in (start,end)):
                    raise ValueError("Invalid arc angle")
                sweep=(end-start)%360
                if sweep==0:
                    return False
                n=max(2,int(sweep/5)+1)
                p=[point(x+radius*cos((start+sweep*i/n)*pi/180),
                         y+radius*sin((start+sweep*i/n)*pi/180)) for i in range(n+1)]
                append(layer,{"kind":"poly","points":p,"closed":False},p)
        elif kind=="TEXT":
            p=point(*tuple(e.dxf.insert)[:2]); height=float(e.dxf.height)
            rotation=float(e.dxf.get("rotation",0))
            if not isfinite(height) or height<=0 or height>=1e9 or not isfinite(rotation):
                return False
            if e.dxf.get("halign",0) or e.dxf.get("valign",0):
                return False
            value=str(e.dxf.text)[:240]
            if not value:
                return False
            append(layer,{"kind":"text","point":p,"height":height,"rotation":rotation,"text":value},[p])
        else:
            return False
        return True

    for total,e in enumerate(doc.modelspace(),1):
        if total>MAX_ENTITIES:
            raise ValueError("Drawing preview exceeds 10,000 entities")
        name=str(e.dxf.layer)
        if len(name)>255:
            raise ValueError("Excessive layer name")
        layer=layers[name]
        layer["counts"][e.dxftype()]+=1
        if render(e,layer):
            layer["shapes"][-1]["handle"]=str(e.dxf.handle)
            layer["shapes"][-1]["entity_type"]=e.dxftype()
            layer["visible_count"]+=1
        else:
            layer["omitted_count"]+=1
    if not points:
        raise ValueError("Drawing has no supported preview geometry")
    xs,ys=zip(*points)
    minx,maxx,miny,maxy=min(xs),max(xs),min(ys),max(ys)
    extent=max(maxx-minx,maxy-miny,1e-6)
    pad=extent*.06
    return {"source_sha256":sha256(raw).hexdigest(),"insunits":int(doc.header.get("$INSUNITS",0)),
            "entity_count":total,"bounds":[minx-pad,miny-pad,maxx+pad,maxy+pad],
            "layers":[{"name":name,**layer,"counts":dict(layer["counts"])} for name,layer in sorted(layers.items())],
            "engineering_accuracy_verified":False,
            "limitations":"XY inspection only. Arcs are sampled for display. Unsupported entities (including dimensions, hatches, blocks and aligned text) are counted but not drawn. The original DXF is unchanged."}
