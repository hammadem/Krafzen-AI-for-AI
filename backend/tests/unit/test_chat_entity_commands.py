from io import StringIO
import ezdxf
import pytest
from app.services.chat_entity_commands import parse_entity_command,parse_open
from app.services.dxf_entity_editor import edit_dxf

def test_open_exact_name():
    assert parse_open('"Building A.dxf"')=="Building A.dxf"
    with pytest.raises(ValueError):parse_open('"Building A.dxf" other project')

def test_actual_rotate_scale_and_annotation():
    doc=ezdxf.new("R2010");doc.units=6
    line=doc.modelspace().add_line((1,0),(2,0))
    handle=line.dxf.handle
    stream=StringIO();doc.write(stream);raw=stream.getvalue().encode()
    rotated,_,_=edit_dxf(raw,parse_entity_command(f"rotate {handle} by 90 degrees about 0 0 drawing units"))
    rev=ezdxf.read(StringIO(rotated.decode()))
    assert tuple(rev.entitydb[handle].dxf.start)==pytest.approx((0,1,0))
    scaled,_,_=edit_dxf(rotated,parse_entity_command(f"scale {handle} by 2 about 0 0 drawing units"))
    rev=ezdxf.read(StringIO(scaled.decode()))
    assert tuple(rev.entitydb[handle].dxf.end)==pytest.approx((0,4,0))
    annotated,_,_=edit_dxf(scaled,parse_entity_command('text "Review required" at 1 1 height 0.2 drawing units layer "NOTES"'))
    rev=ezdxf.read(StringIO(annotated.decode()))
    assert rev.units==6
    assert rev.modelspace().query("TEXT")[0].dxf.text=="Review required"
    assert len(doc.modelspace())==1
    assert not rev.audit().errors

@pytest.mark.parametrize("command",["move A by 1 2","scale A by -1 about 0 0 drawing units","rotate A by 999 degrees about 0 0 drawing units",'text "Review" at 1 1 height 0 drawing units layer "NOTES"'])
def test_invalid_commands(command):
    with pytest.raises(ValueError):parse_entity_command(command)
