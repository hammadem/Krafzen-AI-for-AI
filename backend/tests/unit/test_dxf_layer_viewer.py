from io import StringIO
from hashlib import sha256

import ezdxf
import pytest

from app.services.dxf_layer_viewer import inspect_drawing
from app.services.parametric_cad_service import build_room_dxf
from app.services.qa_generation import write_layered_fixture, QA_LAYERS


def test_native_fixture_reports_real_layers_and_omitted_entities(tmp_path):
    path=tmp_path/"fixture.dxf"
    write_layered_fixture(path)
    raw=path.read_bytes()
    result=inspect_drawing(raw)
    layers={l["name"]:l for l in result["layers"]}
    assert set(QA_LAYERS).issubset(layers)
    assert result["source_sha256"]==sha256(raw).hexdigest()
    assert result["insunits"]==6
    assert sum(sum(l["counts"].values()) for l in layers.values())==result["entity_count"]
    assert layers["A-DIMS"]["counts"]["DIMENSION"]==2
    assert layers["A-DIMS"]["omitted_count"]==2
    assert layers["A-DOOR"]["counts"]["ARC"]==2
    assert layers["A-DOOR"]["visible_count"]>=2
    assert layers["A-HATCH"]["omitted_count"]==1
    assert any(s["kind"]=="text" and "NOT FOR CONSTRUCTION" in s["text"] for s in layers["QA-NOTICE"]["shapes"])
    assert result["engineering_accuracy_verified"] is False


def test_native_room_has_wall_geometry_and_declared_dimensions():
    raw,_=build_room_dxf(name="Office",width_m=5,length_m=4,wall_thickness_m=.2,
                          openings=[{"kind":"door","side":"south","offset_m":1,"clear_width_m":.9}])
    result=inspect_drawing(raw)
    layers={l["name"]:l for l in result["layers"]}
    assert layers["WALLS"]["visible_count"]>0
    assert layers["DOORS"]["visible_count"]>0
    assert layers["DIMENSIONS"]["counts"]["DIMENSION"]>=2
    assert result["insunits"]==6


def test_drawing_supplied_text_is_only_data_and_budget_is_bounded(monkeypatch):
    doc=ezdxf.new()
    m=doc.modelspace()
    m.add_line((0,0),(1,1))
    m.add_text("<script>alert(1)</script>",dxfattribs={"insert":(0,0),"height":.1})
    out=StringIO();doc.write(out);raw=out.getvalue().encode()
    report=inspect_drawing(raw)
    assert report["layers"][0]["shapes"][1]["text"]=="<script>alert(1)</script>"
    monkeypatch.setattr("app.services.dxf_layer_viewer.MAX_VERTICES",1)
    with pytest.raises(ValueError,match="vertex budget"):
        inspect_drawing(raw)


@pytest.mark.parametrize("raw",[b"",b"not a DXF",b"abc\x00"])
def test_invalid_drawing_rejected(raw):
    with pytest.raises(ValueError):
        inspect_drawing(raw)
