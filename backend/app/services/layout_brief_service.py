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
