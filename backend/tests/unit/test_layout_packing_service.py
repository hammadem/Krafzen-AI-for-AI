import pytest
from app.services.layout_packing_service import propose_packed_layout

def room(name,w,l):return {"room_name":name,"exterior_width_m":w,"exterior_length_m":l,"wall_thickness_m":.2}

def test_arrangement_with_explicit_gap_and_no_overlap():
    raw={"name":"Measured plan","envelope_width_m":10,"envelope_length_m":5,"gap_m":1,"allow_rotation":False,"rooms":[room("A",5,4),room("B",4,4)]}
    data=propose_packed_layout(raw)
    assert data["requires_confirmation"]
    a,b=data["geometry"]["spec"]["rooms"]
    assert (a["x_m"],a["y_m"],b["x_m"],b["y_m"])==(0,0,6,0)
    assert data["geometry"]["engineering_accuracy_verified"] is False
    assert propose_packed_layout(raw)["geometry"]["spec_sha256"]==data["geometry"]["spec_sha256"]

def test_explicit_rotation_is_required_for_rotated_fit():
    raw={"name":"Rotated plan","envelope_width_m":4,"envelope_length_m":8,"gap_m":0,"allow_rotation":False,"rooms":[room("A",5,3),room("B",2,2)]}
    with pytest.raises(ValueError):propose_packed_layout(raw)
    raw["allow_rotation"]=True
    assert "A" in propose_packed_layout(raw)["placement"]["rotated_rooms"]

@pytest.mark.parametrize("overrides",[{"envelope_width_m":2},{"gap_m":-1},{"gap_m":4},{"rooms":[room("A",4,4),room("A",4,4)]}])
def test_infeasible_or_invalid_arrangements_rejected(overrides):
    raw={"name":"Measured plan","envelope_width_m":10,"envelope_length_m":5,"gap_m":1,"rooms":[room("A",5,4),room("B",4,4)]}
    with pytest.raises(ValueError):propose_packed_layout({**raw,**overrides})
