from io import BytesIO
from reportlab.pdfgen import canvas
from pypdf import PdfReader
import pytest
from app.services.asbuilt_pdf_visual_service import compare_pdf_bytes
from app.services.asbuilt_pdf_service import generate_asbuilt_comparison_pdf

def pdf(labels):
    out=BytesIO()
    c=canvas.Canvas(out,pagesize=(200,200))
    for label in labels:
        c.drawString(20,150,label)
        c.showPage()
    c.save()
    return out.getvalue()

def test_actual_rendered_page_changes_and_report():
    a,b=pdf(["original","unchanged"]),pdf(["revised","unchanged","added"])
    result=compare_pdf_bytes(a,b)
    assert result["changed_count"]==result["unchanged_count"]==result["added_count"]==1
    assert result["pages"][0]["changed_pixels"]>0
    assert result["pages"][0]["difference_bbox_pixels"]
    assert result["pages"][1]["changed_pixels"]==0
    assert result["comparison_complete"] is False
    record={"id":"c","project_id":"p","original_file_id":"a","revised_file_id":"b","result":result}
    report=generate_asbuilt_comparison_pdf(record)
    assert "PDF PAGE DIFFERENCE REPORT" in PdfReader(BytesIO(report)).pages[0].extract_text()
    result["changed_count"]=99
    with pytest.raises(ValueError):
        generate_asbuilt_comparison_pdf(record)

def test_invalid_pdf_rejected():
    with pytest.raises(ValueError):
        compare_pdf_bytes(b"%PDF-invalid",pdf(["valid"]))
