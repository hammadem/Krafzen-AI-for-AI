from io import BytesIO
from hashlib import sha256

import pytest
from pypdf import PdfReader
from app.services.bim_pdf_service import build_saved_bim_pdf
from app.services.ifc_model_validation import analyze_ifc
from app.services.ifc_native_coordination import coordinate_ifc_models
from tests.unit.test_ifc_native_coordination import create_real_solid


def text(raw):
    assert raw.startswith(b"%PDF-")
    return " ".join(page.extract_text() or "" for page in PdfReader(BytesIO(raw)).pages)


def test_validation_pdf_uses_actual_ifc_saved_evidence(tmp_path):
    path=tmp_path/"a.ifc"
    data,guid=create_real_solid(path)
    record={"id":"saved-validation","project_id":"project-a","created_by":"user-a","file_id":"file-a",
            "source_sha256":sha256(data).hexdigest(),"result":analyze_ifc(str(path))}
    rendered=text(build_saved_bim_pdf(record,"validation"))
    assert "saved-validation" in rendered and "project-a" in rendered
    assert record["source_sha256"] in rendered
    assert "ifcopenshell_source_validation_v1" in rendered
    assert "PROFESSIONAL REVIEW REQUIRED" in rendered
    assert "complete_model_validity_determined: false" in rendered
    with pytest.raises(ValueError):
        build_saved_bim_pdf({**record,"source_sha256":"invalid"},"validation")
    with pytest.raises(ValueError):
        build_saved_bim_pdf(record,"coordination")


def test_native_coordination_pdf_checks_pair_provenance(tmp_path):
    a,b=tmp_path/"a.ifc",tmp_path/"b.ifc"
    ar,ag=create_real_solid(a)
    br,bg=create_real_solid(b,offset=(0.2,0.02,0.5),dims=(0.8,0.08,1.0))
    result=coordinate_ifc_models(str(a),str(b),0.05)
    result["source_files"]=[{"file_id":"file-a","sha256":sha256(ar).hexdigest()},
                            {"file_id":"file-b","sha256":sha256(br).hexdigest()}]
    record={"id":"saved-coordination","project_id":"project-a","created_by":"user-a",
            "primary_file_id":"file-a","secondary_file_id":"file-b","alignment_user_asserted":True,"result":result}
    rendered=text(build_saved_bim_pdf(record,"coordination"))
    assert "saved-coordination" in rendered
    assert "hard_clashes_confirmed: 1" in rendered
    assert sha256(ar).hexdigest() in rendered and sha256(br).hexdigest() in rendered
    assert "PROFESSIONAL REVIEW REQUIRED" in rendered
    with pytest.raises(ValueError):
        build_saved_bim_pdf({**record,"secondary_file_id":"unrelated-file"},"coordination")
    with pytest.raises(ValueError):
        build_saved_bim_pdf({**record,"alignment_user_asserted":False},"coordination")


def test_pdf_discloses_truncated_rows():
    result={"method":"ifcopenshell_source_validation_v1","requires_professional_review":True,
            "limitations":"Bounded source evidence","analysis_partial":True,
            "findings":[{"message":"Observed source diagnostic"}]*201,
            "findings_truncated":True,"element_inventory":[],"inventory_truncated":False}
    record={"id":"saved","project_id":"project","created_by":"actor","file_id":"file","source_sha256":"a"*64,"result":result}
    rendered=text(build_saved_bim_pdf(record,"validation"))
    assert "PDF includes 200 of 201 stored rows." in rendered
    assert "Original analysis also recorded a truncated list." in rendered
    assert "Coverage: PARTIAL" in rendered
