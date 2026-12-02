from io import StringIO
from math import cos,sin,radians
import ezdxf
import pytest
from app.services.asbuilt_service import compare_dxf_bytes
from app.services.asbuilt_pdf_service import generate_asbuilt_comparison_pdf

def drawing(revised=False,wrong=False,sparse=False):
    doc=ezdxf.new("R2010")
    doc.header["$INSUNITS"]=4 if revised else 6
    m=doc.modelspace()
    def pos(x,y):
        return (-1000*y+5000,1000*x-3000) if revised else (x,y)
    for i,(x,y) in enumerate([(0,0),(4,0),(1,3),(5,4),(2,6)][:3 if sparse else 5]):
        if wrong and i==4:x+=1
        m.add_circle(pos(x,y),(.1+i*.1)*(1000 if revised else 1),dxfattribs={"layer":"REFERENCE"})
    if not sparse:m.add_line(pos(0,1),pos(4,1),dxfattribs={"layer":"WALL"})
    if revised:m.add_line(pos(2,2),pos(3,2),dxfattribs={"layer":"WALL"})
    b=StringIO();doc.write(b);return b.getvalue().encode()

def test_real_rotated_mm_dxf_registration_and_pdf():
    result=compare_dxf_bytes(drawing(),drawing(True),automatic_registration=True)
    assert result["method"]=="automatic_circle_registration_entity_diff_v3"
    assert result["unchanged_count"]==6 and result["added_count"]==1 and result["removed_count"]==0
    assert result["alignment"]["rotation_degrees"]==pytest.approx(-90)
    assert result["alignment"]["declared_unit_factor"]==.001
    assert result["alignment"]["max_heldout_residual_m"]<1e-8
    assert result["comparison_complete"] is False
    record={"id":"comparison","project_id":"project","original_file_id":"a","revised_file_id":"b","result":result}
    assert generate_asbuilt_comparison_pdf(record).startswith(b"%PDF-")
    result["alignment"]["max_heldout_residual_m"]=10
    with pytest.raises(ValueError):generate_asbuilt_comparison_pdf(record)

@pytest.mark.parametrize("kwargs",[{"wrong":True},{"sparse":True}])
def test_ambiguous_or_inconsistent_landmarks_abstain(kwargs):
    with pytest.raises(ValueError):
        compare_dxf_bytes(drawing(),drawing(True,**kwargs),automatic_registration=True)


def line_drawing(revised=False,wrong=False,duplicate=False):
    d=ezdxf.new("R2010");d.header["$INSUNITS"]=4 if revised else 6;m=d.modelspace()
    def pos(x,y):return (-1000*y+5000,1000*x-3000) if revised else (x,y)
    for i,(x,y) in enumerate([(0,0),(4,0),(1,3),(5,4),(2,6)]):
        length=1 if duplicate else i+1
        a=(x,y);b=(x+length,y)
        if revised and wrong and i==4:
            a=(x+length/2,y-length/2);b=(x+length/2,y+length/2)
        m.add_line(pos(*a),pos(*b),dxfattribs={"layer":"REFERENCE"})
    if revised:m.add_line(pos(0,8),pos(2,8),dxfattribs={"layer":"NEW"})
    out=StringIO();d.write(out);return out.getvalue().encode()

def test_line_only_registration_and_evidence():
    r=compare_dxf_bytes(line_drawing(),line_drawing(True),automatic_registration=True)
    assert r["method"]=="automatic_geometry_registration_entity_diff_v4"
    assert r["unchanged_count"]==5 and r["added_count"]==1 and r["removed_count"]==0
    assert r["alignment"]["landmark_entity_types"]==["LINE"]
    assert r["alignment"]["max_line_endpoint_residual_m"]<1e-8
    record={"id":"comparison","project_id":"project","original_file_id":"a","revised_file_id":"b","result":r}
    assert generate_asbuilt_comparison_pdf(record).startswith(b"%PDF-")
    r["alignment"]["max_line_endpoint_residual_m"]=10
    with pytest.raises(ValueError):generate_asbuilt_comparison_pdf(record)

def test_line_only_registration_rejects_wrong_orientation_and_repeated_lengths():
    with pytest.raises(ValueError):compare_dxf_bytes(line_drawing(),line_drawing(True,wrong=True),automatic_registration=True)
    with pytest.raises(ValueError):compare_dxf_bytes(line_drawing(duplicate=True),line_drawing(True,duplicate=True),automatic_registration=True)


def test_mixed_landmark_fallback():
    from app.services.dxf_automatic_registration import fit_registration
    from collections import Counter
    old=Counter({("CIRCLE","R",(0,0,0),.1):1,("CIRCLE","R",(4,0,0),.2):1,("CIRCLE","R",(1,3,0),.3):1,("LINE","R",(1,0,0),(3,2,0)):1})
    result=fit_registration(old,old,6,6)
    assert result["landmark_entity_types"]==["CIRCLE","LINE"]
