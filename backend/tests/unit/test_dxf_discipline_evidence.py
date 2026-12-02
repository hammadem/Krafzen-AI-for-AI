from io import StringIO,BytesIO
import ezdxf
import pytest
from pypdf import PdfReader
from app.services.dxf_discipline_evidence import inspect_inventory
from app.services.dxf_review_findings import inspect_dxf_review
from app.services.review_pdf_service import build_review_pdf

def drawing():
    d=ezdxf.new("R2010");d.header["$INSUNITS"]=4
    m=d.modelspace()
    m.add_line((0,0),(3000,0),dxfattribs={"layer":"A-WALL"})
    m.add_line((0,10),(3000,10),dxfattribs={"layer":"S-BEAM"})
    m.add_line((0,20),(3000,20),dxfattribs={"layer":"M-DUCT"})
    m.add_text("Declared circuit note",dxfattribs={"layer":"E-POWER"})
    dim=m.add_aligned_dim(p1=(0,0),p2=(3000,0),distance=100, dxfattribs={"layer":"A-DIMS","text":"3005"})
    dim.render()
    block=d.blocks.new("VALVE_REFERENCE");block.add_circle((0,0),10)
    m.add_blockref("VALVE_REFERENCE",(20,20),dxfattribs={"layer":"P-PIPE"})
    buf=StringIO();d.write(buf);return buf.getvalue().encode()

def test_real_drawing_inventory_and_report():
    raw=drawing()
    e=inspect_inventory(raw)
    assert set(e["discipline_entity_counts"])=={"architecture","structural","mechanical","electrical","plumbing"}
    assert e["dimension_count"]==1
    dim=e["dimensions"][0]
    assert dim["measurement"]==pytest.approx(3000)
    assert dim["measurement_m"]==pytest.approx(3)
    assert dim["text_override_present"]
    assert dim["dimension_text"]=="3005"
    assert e["notes"][0]["text"]=="Declared circuit note"
    assert e["symbols"][0]["block_name"]=="VALVE_REFERENCE"
    assert e["semantic_interpretation_complete"] is False
    report=inspect_dxf_review(raw)
    assert report["discipline_inventory"]["dimensions"]==e["dimensions"]
    content=build_review_pdf(raw,{"id":"drawing","project_id":"project","version":1},[])
    extracted=" ".join(page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages)
    assert "Native drawing evidence" in extracted and "Declared circuit note" in extracted and "VALVE_REFERENCE" in extracted
