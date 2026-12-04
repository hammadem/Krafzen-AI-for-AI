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


def test_extended_commands_write_native_geometry_without_source_mutation():
    doc=ezdxf.new("R2010");doc.units=4
    line=doc.modelspace().add_line((0,0),(4,0));handle=line.dxf.handle
    annotation=doc.modelspace().add_text("Old",dxfattribs={"insert":(1,1),"height":0.2})
    text_handle=annotation.dxf.handle
    stream=StringIO();doc.write(stream);raw=stream.getvalue().encode()
    result=raw
    for command in (
        'arc at 2 2 radius 1 from 45 to 135 degrees drawing units layer "ARCS"',
        'rectangle from 0 0 to 4 3 drawing units layer "RECTANGLES"',
        'polyline closed from 0 0 to 3 0 to 1 2 drawing units layer "POLY"',
        f'offset line {handle} by 0.5 drawing units',
        f'set line {handle} from 0 0 to 5 0 drawing units',
        f'replace text {text_handle} with "Revised"',
    ):
        result,report,digest=edit_dxf(result,parse_entity_command(command))
        assert report["insunits"]==4 and len(digest)==64
    revised=ezdxf.read(StringIO(result.decode()))
    assert len(revised.modelspace().query("ARC"))==1
    arc=revised.modelspace().query("ARC")[0]
    assert (arc.dxf.radius,arc.dxf.start_angle,arc.dxf.end_angle)==(1,45,135)
    assert all(p.closed for p in revised.modelspace().query("LWPOLYLINE"))
    assert len(revised.modelspace().query("LWPOLYLINE"))==2
    assert tuple(revised.entitydb[handle].dxf.end)==(5,0,0)
    offset=next(e for e in revised.modelspace().query("LINE") if e.dxf.handle!=handle)
    assert tuple(offset.dxf.start)==(0,0.5,0) and tuple(offset.dxf.end)==(4,0.5,0)
    assert revised.entitydb[text_handle].dxf.text=="Revised"
    assert doc.entitydb[text_handle].dxf.text=="Old" and len(doc.modelspace())==2
    assert not revised.audit().errors


@pytest.mark.parametrize("command",[
    'arc at 0 0 radius 1 from 0 to 360 degrees drawing units layer "ARCS"',
    'rectangle from 0 0 to 0 2 drawing units layer "RECT"',
    'polyline closed from 0 0 to 1 1 drawing units layer "POLY"',
    'polyline open from 0 0 to 0 0 drawing units layer "POLY"',
])
def test_degenerate_new_geometry_rejected(command):
    doc=ezdxf.new("R2010");doc.modelspace().add_line((0,0),(1,0))
    stream=StringIO();doc.write(stream)
    with pytest.raises(ValueError):edit_dxf(stream.getvalue().encode(),parse_entity_command(command))
