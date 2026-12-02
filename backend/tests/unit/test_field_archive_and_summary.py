from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pypdf import PdfReader

from app.routes.field_routes import _writable_project, create_field_inspection, NewFieldInspection
from app.services.field_evidence_service import generate_field_report_pdf

@pytest.mark.asyncio
async def test_archived_field_project_blocks_mutation():
    pid=str(uuid4())
    user={"user_id":str(uuid4())}
    with patch("app.routes.field_routes._owned_project",new_callable=AsyncMock,return_value={"id":pid,"archived_at":"2026-12-01"}) as owned, patch("app.routes.field_routes.db", new=MagicMock()) as database:
        with pytest.raises(HTTPException) as err:
            await create_field_inspection(NewFieldInspection(project_id=pid,title="Inspection",description="Recorded observation"),user)
        assert err.value.status_code==409
        database.table.assert_not_called()
        owned.assert_awaited_once_with(pid,user)

@pytest.mark.asyncio
async def test_active_field_project_is_writable():
    pid=str(uuid4())
    user={"user_id":str(uuid4())}
    with patch("app.routes.field_routes._owned_project",new_callable=AsyncMock,return_value={"id":pid,"archived_at":None}):
        assert (await _writable_project(pid,user))["id"]==pid

def test_actual_pdf_summary_tracks_unresolved_and_review():
    rows=[{"id":"record-a","status":"open","severity":"critical","title":"Observed issue"},{"id":"record-b","status":"resolved","severity":"medium","title":"Recheck","report_photos":[{"id":"photo-a"}]},{"id":"record-c","status":"verified","severity":"low","title":"User checked"}]
    content=generate_field_report_pdf("project-id",rows)
    text=" ".join(page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages)
    assert "Unresolved observations: 1" in text
    assert "Awaiting verification: 1" in text
    assert "User-marked verified: 1" in text
    assert "Unresolved high or critical observations: 1" in text
    assert "Records without stored photo references: 2" in text
    assert "Record ID: record-a" in text
