from io import StringIO
import ezdxf
import pytest
from app.services.dxf_entity_editor import edit_dxf

def source():
    doc=ezdxf.new("R2010")
    doc.units=6
    m=doc.modelspace()
    line=m.add_line((0,0),(5,0))
    m.add_circle((3,3),.5)
    stream=StringIO();doc.write(stream)
    return stream.getvalue().encode(),line.dxf.handle

@pytest.mark.parametrize("action",["move","copy","delete","layer","add_line","add_circle"])
def test_native_operations_preserve_units_and_source(action):
    raw,handle=source()
    operation={"action":action}
    if action in ("move","copy"):operation.update(handle=handle,dx=1,dy=2)
    elif action=="delete":operation.update(handle=handle)
    elif action=="layer":operation.update(handle=handle,layer="A-EDIT")
    elif action=="add_line":operation.update(x1=1,y1=2,x2=3,y2=4,layer="A-EDIT")
    else:operation.update(x1=1,y1=2,radius=.4,layer="A-EDIT")
    revised,report,digest=edit_dxf(raw,operation)
    original=ezdxf.read(StringIO(raw.decode()))
    doc=ezdxf.read(StringIO(revised.decode()))
    assert doc.units==original.units==6
    assert len(original.modelspace())==2
    assert len(doc.modelspace())=={"move":2,"copy":3,"delete":1,"layer":2,"add_line":3,"add_circle":3}[action]
    assert not doc.audit().errors
    assert report["engineering_accuracy_verified"] is False
    assert digest==edit_dxf(raw,operation)[2]
    if action=="move":
        assert tuple(doc.entitydb[handle].dxf.start)==(1,2,0)
    if action=="layer":
        assert doc.entitydb[handle].dxf.layer=="A-EDIT"

@pytest.mark.parametrize("op",[{"action":"delete","handle":"FFFF"},{"action":"move","handle":"1","dx":0,"dy":0},{"action":"add_line","x1":0,"x2":0,"y1":0,"y2":0,"layer":"A"},{"action":"add_circle","x1":0,"y1":0,"radius":0,"layer":"A"},{"action":"add_circle","x1":0,"y1":0,"radius":1,"layer":"<bad>"},{"action":"delete","handle":"1","dx":2}])
def test_invalid_edits_reject(op):
    with pytest.raises(ValueError):edit_dxf(source()[0],op)
