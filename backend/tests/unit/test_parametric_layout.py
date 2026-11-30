"""Native room envelope, shared opening and exact DXF geometry regression."""
import copy
from io import StringIO

import ezdxf
import pytest

from app.services.parametric_layout_service import build_layout_dxf


def fixture():
    return {"name":"Measured layout","rooms":[
        {"room_name":"Office","x_m":0,"y_m":0,"exterior_width_m":5,"exterior_length_m":4,"wall_thickness_m":.2,
         "openings":[{"kind":"door","side":"east","offset_m":1,"clear_width_m":.9},{"kind":"window","side":"north","offset_m":2,"clear_width_m":1.2}]},
        {"room_name":"Meeting","x_m":5,"y_m":0,"exterior_width_m":4,"exterior_length_m":4,"wall_thickness_m":.2,
         "openings":[{"kind":"door","side":"west","offset_m":1,"clear_width_m":.9},{"kind":"door","side":"south","offset_m":1,"clear_width_m":.9}]}
    ]}


def test_native_multiroom_geometry():
    data=fixture()
    raw,geometry=build_layout_dxf(data)
    doc=ezdxf.read(StringIO(raw.decode()))
    m=doc.modelspace()
    assert doc.units==6
    assert len(m.query("DIMENSION"))==4
    assert sorted(round(e.get_measurement(),3) for e in m.query("DIMENSION"))==[4,4,4,5]
    assert {"WALLS","DOORS","WINDOWS","JAMBS","DIMENSIONS","NOTES"}.issubset({e.dxf.layer for e in m})
    assert not doc.audit().errors
    assert geometry["room_count"]==2
    assert geometry["interior_clear_area_m2"]==29.52
    assert geometry["adjacencies"][0]["paired_door_count"]==1
    assert geometry["adjacencies"][0]["combined_wall_thickness_m"]==.4
    assert geometry["engineering_accuracy_verified"] is False
    # No WALLS line along the common outer edge may cross the door gap.
    for line in m.query("LINE"):
        if line.dxf.layer=="WALLS" and line.dxf.start.x==line.dxf.end.x==5:
            lo,hi=sorted((line.dxf.start.y,line.dxf.end.y))
            assert min(hi,1.9)-max(lo,1)<=1e-7
    assert build_layout_dxf(copy.deepcopy(data))[1]["spec_sha256"]==geometry["spec_sha256"]


@pytest.mark.parametrize("change",["overlap","missing_pair","unequal_pair","shared_window","duplicate_name","outside","missing_unit_value","crossing"])
def test_invalid_layouts_reject(change):
    data=fixture()
    a,b=data["rooms"]
    if change=="overlap": b["x_m"]=4
    elif change=="missing_pair": b["openings"].pop(0)
    elif change=="unequal_pair": b["openings"][0]["clear_width_m"]=1.1
    elif change=="shared_window": b["openings"][0]["kind"]="window"
    elif change=="duplicate_name": b["room_name"]="office"
    elif change=="outside": b["x_m"]=99
    elif change=="missing_unit_value": a["exterior_width_m"]="5"
    elif change=="crossing": b["y_m"]=1.5
    with pytest.raises(ValueError):
        build_layout_dxf(data)
