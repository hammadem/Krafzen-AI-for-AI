"""Held-out-style deterministic paraphrases and provider source-grounding regressions.

These authored cases measure bounded grammar and rejection, not general LLM accuracy.
"""
import copy
import pytest
from app.services.room_interpretation import parse_explicit_room,verify_grounded_candidate

@pytest.mark.parametrize("text,name,width,length,wall",[
    ("Create a room called Kitchen, width 5 m, length 4 m, wall thickness 200 mm","Kitchen",5,4,.2),
    ("Design a room named Reception with an exterior width of 600 cm and an exterior length of 5 m and wall thickness of 250 mm","Reception",6,5,.25),
    ("Make a room called Workroom with width of 16 ft, length of 12 ft, wall thickness of 8 in","Workroom",4.8768,3.6576,.2032),
    ("room Lounge width 7 m length 3500 mm wall 15 cm","Lounge",7,3.5,.15),
    ("Create a room called Nursery, width 4 m, length 3 m, wall thickness 150 mm; add a door on the south wall at an offset of 1 m with a clear width of 900 mm","Nursery",4,3,.15),
    ("Design a room named Store with width 3 m, length 3 m and wall thickness 20 cm; include a window on the north wall at 1 m with width 80 cm","Store",3,3,.2)
])
def test_measured_paraphrases(text,name,width,length,wall):
    spec,_=parse_explicit_room(text)
    assert spec["room_name"]==name
    assert spec["exterior_width_m"]==pytest.approx(width)
    assert spec["exterior_length_m"]==pytest.approx(length)
    assert spec["wall_thickness_m"]==pytest.approx(wall)


PROMPT="Create a room called Office, width 5 m, length 4 m, wall thickness 200 mm; add a door on the south wall at 1 m with width 900 mm"
def payload():
    return {"spec":{"room_name":"Office","exterior_width_m":5.0,"exterior_length_m":4.0,
                    "wall_thickness_m":.2,"openings":[{"kind":"door","side":"south","offset_m":1.0,"clear_width_m":.9}]},
            "evidence":{"room_name":"Office","exterior_width_m":"width 5 m","exterior_length_m":"length 4 m","wall_thickness_m":"wall thickness 200 mm",
                "openings":[{"kind_side":"add a door on the south wall at 1 m with width 900 mm","offset_m":"at 1 m","clear_width_m":"width 900 mm"}]}}

def test_exact_grounded_provider_candidate():
    spec,_=verify_grounded_candidate(PROMPT,payload())
    assert spec==parse_explicit_room(PROMPT)[0]

@pytest.mark.parametrize("mutation",["invented","swapped","fabricated_quote","missing_opening","wrong_side","extra_requirement","negative"])
def test_provider_rejects_ungrounded_measurements(mutation):
    data=payload();text=PROMPT
    if mutation=="invented":data["spec"]["exterior_width_m"]=6.0
    elif mutation=="swapped":
        data["spec"]["exterior_width_m"],data["spec"]["exterior_length_m"]=4.0,5.0
        data["evidence"]["exterior_width_m"],data["evidence"]["exterior_length_m"]="length 4 m","width 5 m"
    elif mutation=="fabricated_quote":data["evidence"]["wall_thickness_m"]="wall 0.2 m"
    elif mutation=="missing_opening":data["spec"]["openings"]=[];data["evidence"]["openings"]=[]
    elif mutation=="wrong_side":data["spec"]["openings"][0]["side"]="north"
    elif mutation=="extra_requirement":text+="; additional height 3 m"
    elif mutation=="negative":text=text.replace("width 5 m","width -5 m")
    with pytest.raises(ValueError):verify_grounded_candidate(text,data)


def test_transcribed_spoken_measurements_are_converted():
    command="Create a 12 by 10 foot kitchen with wall thickness 200 millimeters; add a door on the south wall at 1 meter with a clear width of 900 millimeters."
    spec,_=parse_explicit_room(command)
    assert spec["room_name"]=="kitchen"
    assert spec["exterior_width_m"]==pytest.approx(3.6576)
    assert spec["exterior_length_m"]==pytest.approx(3.048)
    assert spec["wall_thickness_m"]==.2 and spec["openings"][0]["clear_width_m"]==.9

def test_missing_spoken_requirements_never_invented():
    with pytest.raises(ValueError):
        parse_explicit_room("Create a 12 by 10 foot kitchen with a door on the south wall and a window on the east wall.")
