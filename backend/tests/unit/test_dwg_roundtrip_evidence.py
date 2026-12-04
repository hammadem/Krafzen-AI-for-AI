from app.services.dwg_roundtrip_evidence import compare_roundtrip
import ezdxf
import pytest

def drawing(path,*,length=1000,units=4,layer="A-WALL",extra=False):
    d=ezdxf.new("R2000");d.units=units;d.layers.new(layer)
    m=d.modelspace();m.add_line((0,0),(length,0),dxfattribs={"layer":layer});m.add_circle((50,100),30)
    if extra:m.add_point((2,3))
    d.saveas(path)
@pytest.mark.parametrize("change",[{"length":1001},{"units":6},{"layer":"A-OTHER"},{"extra":True}])
def test_reject_native_roundtrip_loss(tmp_path,change):
    a,b=tmp_path/"a.dxf",tmp_path/"b.dxf";drawing(a);drawing(b,**change)
    assert compare_roundtrip(a,b)["supported_geometry_match"] is False
def test_actual_identical_geometry_passes_without_full_fidelity_claim(tmp_path):
    a,b=tmp_path/"a.dxf",tmp_path/"b.dxf";drawing(a);drawing(b)
    e=compare_roundtrip(a,b)
    assert e["supported_geometry_match"] and e["units_match"] and not e["full_fidelity_verified"]
