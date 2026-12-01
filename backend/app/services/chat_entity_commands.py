"""Exact commands for opening imported CAD and editing actual entity handles.

Coordinates are always explicit drawing units; no conversion or guessing.
"""
import json
import re
from app.services.dxf_entity_editor import EditOperation

NUMBER=r"(-?\d{1,8}(?:\.\d{1,6})?)"
HANDLE=r"([0-9A-Fa-f]{1,16})"
QUOTED=r'("(?:[^"\\\r\n]|\\["\\]){1,240}")'

def parse_open(command):
    match=re.fullmatch(QUOTED,command.strip())
    if not match:raise ValueError('Use /open "saved drawing.dxf"')
    return json.loads(match[1])

def parse_entity_command(command):
    if not isinstance(command,str) or len(command)>1000:
        raise ValueError("Enter a bounded entity command")
    s=command.strip()
    if m:=re.fullmatch(r"(move|copy) "+HANDLE+r" by "+NUMBER+r" "+NUMBER+r" drawing units",s,re.I):
        data={"action":m[1].lower(),"handle":m[2],"dx":float(m[3]),"dy":float(m[4])}
    elif m:=re.fullmatch(r"delete "+HANDLE,s,re.I):
        data={"action":"delete","handle":m[1]}
    elif m:=re.fullmatch(r"layer "+HANDLE+r" to "+QUOTED,s,re.I):
        data={"action":"layer","handle":m[1],"layer":json.loads(m[2])}
    elif m:=re.fullmatch(r"line from "+NUMBER+r" "+NUMBER+r" to "+NUMBER+r" "+NUMBER+r" drawing units layer "+QUOTED,s,re.I):
        data={"action":"add_line","x1":float(m[1]),"y1":float(m[2]),"x2":float(m[3]),"y2":float(m[4]),"layer":json.loads(m[5])}
    elif m:=re.fullmatch(r"circle at "+NUMBER+r" "+NUMBER+r" radius "+NUMBER+r" drawing units layer "+QUOTED,s,re.I):
        data={"action":"add_circle","x1":float(m[1]),"y1":float(m[2]),"radius":float(m[3]),"layer":json.loads(m[4])}
    elif m:=re.fullmatch(r"text "+QUOTED+r" at "+NUMBER+r" "+NUMBER+r" height "+NUMBER+r" drawing units layer "+QUOTED,s,re.I):
        data={"action":"add_text","text":json.loads(m[1]),"x1":float(m[2]),"y1":float(m[3]),"height":float(m[4]),"layer":json.loads(m[5])}
    elif m:=re.fullmatch(r"rotate "+HANDLE+r" by "+NUMBER+r" degrees about "+NUMBER+r" "+NUMBER+r" drawing units",s,re.I):
        data={"action":"rotate","handle":m[1],"angle_deg":float(m[2]),"x1":float(m[3]),"y1":float(m[4])}
    elif m:=re.fullmatch(r"scale "+HANDLE+r" by "+NUMBER+r" about "+NUMBER+r" "+NUMBER+r" drawing units",s,re.I):
        data={"action":"scale","handle":m[1],"factor":float(m[2]),"x1":float(m[3]),"y1":float(m[4])}
    elif m:=re.fullmatch(r"arc at "+NUMBER+r" "+NUMBER+r" radius "+NUMBER+r" from "+NUMBER+r" to "+NUMBER+r" degrees drawing units layer "+QUOTED,s,re.I):
        data={"action":"add_arc","x1":float(m[1]),"y1":float(m[2]),"radius":float(m[3]),"start_angle_deg":float(m[4]),"end_angle_deg":float(m[5]),"layer":json.loads(m[6])}
    elif m:=re.fullmatch(r"rectangle from "+NUMBER+r" "+NUMBER+r" to "+NUMBER+r" "+NUMBER+r" drawing units layer "+QUOTED,s,re.I):
        data={"action":"add_rectangle","x1":float(m[1]),"y1":float(m[2]),"x2":float(m[3]),"y2":float(m[4]),"layer":json.loads(m[5])}
    elif m:=re.fullmatch(r"polyline (open|closed) from (.+) drawing units layer "+QUOTED,s,re.I):
        vertices=re.split(r" to ",m[2],flags=re.I)
        if not 2<=len(vertices)<=100:
            raise ValueError("Enter two to 100 explicit XY vertices")
        points=[]
        for vertex in vertices:
            pair=re.fullmatch(NUMBER+r" "+NUMBER,vertex)
            if not pair:
                raise ValueError("Each polyline vertex requires two explicit coordinates")
            points.append([float(pair[1]),float(pair[2])])
        data={"action":"add_polyline","points":points,"closed":m[1].lower()=="closed","layer":json.loads(m[3])}
    elif m:=re.fullmatch(r"set line "+HANDLE+r" from "+NUMBER+r" "+NUMBER+r" to "+NUMBER+r" "+NUMBER+r" drawing units",s,re.I):
        data={"action":"set_line","handle":m[1],"x1":float(m[2]),"y1":float(m[3]),"x2":float(m[4]),"y2":float(m[5])}
    elif m:=re.fullmatch(r"offset line "+HANDLE+r" by "+NUMBER+r" drawing units",s,re.I):
        data={"action":"offset_line","handle":m[1],"offset":float(m[2])}
    elif m:=re.fullmatch(r"replace text "+HANDLE+r" with "+QUOTED,s,re.I):
        data={"action":"replace_text","handle":m[1],"text":json.loads(m[2])}
    else:
        raise ValueError("Use an explicit handle, operation and drawing units")
    return EditOperation.model_validate(data).model_dump(exclude_none=True)
