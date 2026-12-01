"""Explicit, bounded multi-room brief parsing. No guessed sizes or positions."""
import re
from app.services.cad_command_service import VALUE, metre
from app.services.parametric_layout_service import build_layout_dxf

def parse_layout_brief(command):
    if not isinstance(command,str) or not 1<=len(command)<=8000:
        raise ValueError("Enter a measured layout brief of at most 8000 characters")
    clauses=[c.strip() for c in command.strip().split(";")]
    header=re.fullmatch(r"layout ([^;\r\n]{1,80})",clauses[0],re.I)
    if not header:
        raise ValueError("Start with layout NAME; then give each room and explicit units")
    rooms=[]
    for clause in clauses[1:]:
        room=re.fullmatch(r"room ([^;\r\n]{1,80}) at x "+VALUE+r" y "+VALUE+r" width "+VALUE+r" length "+VALUE+r" wall "+VALUE,clause,re.I)
        if room:
            rooms.append({"room_name":room[1].strip(),"x_m":metre(room[2],room[3]),"y_m":metre(room[4],room[5]),"exterior_width_m":metre(room[6],room[7]),"exterior_length_m":metre(room[8],room[9]),"wall_thickness_m":metre(room[10],room[11]),"openings":[]})
            continue
        opening=re.fullmatch(r"(door|window) (north|south|east|west) at "+VALUE+r" width "+VALUE,clause,re.I)
        if not opening or not rooms:
            raise ValueError("Every clause must specify a measured room or its explicit opening")
        rooms[-1]["openings"].append({"kind":opening[1].lower(),"side":opening[2].lower(),"offset_m":metre(opening[3],opening[4]),"clear_width_m":metre(opening[5],opening[6])})
    _,geometry=build_layout_dxf({"name":header[1].strip(),"rooms":rooms})
    return geometry


def parse_arrangement_brief(command):
    """Only explicit envelope, gap, rotation decision and room sizes."""
    from app.services.layout_packing_service import propose_packed_layout
    if not isinstance(command,str) or not 1<=len(command)<=8000:
        raise ValueError("Enter a bounded measured arrangement brief")
    clauses=[c.strip() for c in command.split(";")]
    match=re.fullmatch(r"layout ([^;\r\n]{1,80}) envelope width "+VALUE+r" length "+VALUE+r" gap "+VALUE+r" rotation (yes|no)",clauses[0],re.I)
    if not match:
        raise ValueError("Specify layout name, envelope width/length, gap and rotation yes/no")
    data={"name":match[1].strip(),"envelope_width_m":metre(match[2],match[3]),
          "envelope_length_m":metre(match[4],match[5]),"gap_m":metre(match[6],match[7]),
          "allow_rotation":match[8].lower()=="yes","rooms":[]}
    for clause in clauses[1:]:
        room=re.fullmatch(r"room ([^;\r\n]{1,80}) width "+VALUE+r" length "+VALUE+r" wall "+VALUE,clause,re.I)
        if not room:
            raise ValueError("Specify every measured room without openings; add openings after placement")
        data["rooms"].append({"room_name":room[1].strip(),"exterior_width_m":metre(room[2],room[3]),
            "exterior_length_m":metre(room[4],room[5]),"wall_thickness_m":metre(room[6],room[7])})
    return propose_packed_layout(data)


def revise_layout(raw_spec,command):
    from app.services.parametric_layout_service import LayoutSpec
    from app.services.cad_command_service import propose_room_edit
    spec=LayoutSpec.model_validate(raw_spec).model_dump()
    if not isinstance(command,str) or not 1<=len(command)<=500:
        raise ValueError("Enter one measured layout edit")
    m=re.fullmatch(r"move room (\d{1,2}) to x "+VALUE+r" y "+VALUE,command.strip(),re.I)
    if m:
        index=int(m[1])-1
        if not 0<=index<len(spec["rooms"]):raise ValueError("Room does not exist")
        spec["rooms"][index].update(x_m=metre(m[2],m[3]),y_m=metre(m[4],m[5]))
    else:
        m=re.fullmatch(r"room (\d{1,2}): (.{1,450})",command.strip(),re.I)
        if not m:raise ValueError("Use move room 1 to x 0 m y 0 m or room 1: set width to 5 m")
        index=int(m[1])-1
        if not 0<=index<len(spec["rooms"]):raise ValueError("Room does not exist")
        room=spec["rooms"][index]
        revised,_=propose_room_edit({**room,"generation_method":"parametric_room_v1"},m[2])
        room.update(revised)
    _,geometry=build_layout_dxf(spec)
    return geometry["spec"]
