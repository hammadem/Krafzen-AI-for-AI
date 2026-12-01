from unittest.mock import AsyncMock
import pytest
from app.services import engineering_activity

@pytest.mark.asyncio
async def test_record_status_change_is_bound_to_actor_and_source(monkeypatch):
    writer=AsyncMock(return_value={"id":"event"})
    monkeypatch.setattr(engineering_activity,"record_audit_event",writer)
    row={"id":"redline","project_id":"project","comment":"private annotation","status":"resolved"}
    saved=await engineering_activity.saved_with_activity({"user_id":"owner"},row,
        action="redline.status_changed",entity_type="redline",file_id="drawing",
        metadata={"previous_status":"open","updated_status":"resolved"})
    assert saved["audit_recorded"] is True
    assert saved["comment"]=="private annotation" and "audit_recorded" not in row
    writer.assert_awaited_once_with(action="redline.status_changed",entity_type="redline",
        entity_id="redline",actor_user_id="owner",project_id="project",file_id="drawing",
        metadata={"previous_status":"open","updated_status":"resolved"})

@pytest.mark.asyncio
async def test_committed_record_is_not_retried_on_audit_failure(monkeypatch):
    writer=AsyncMock(side_effect=RuntimeError("audit unavailable"))
    monkeypatch.setattr(engineering_activity,"record_audit_event",writer)
    row={"id":"comparison","project_id":"project"}
    result=await engineering_activity.saved_with_activity({"user_id":"owner"},row,
        action="asbuilt.comparison_created",entity_type="asbuilt_comparison")
    assert result=={**row,"audit_recorded":False}
    assert writer.await_count==1


@pytest.mark.asyncio
async def test_nested_field_note_uses_authorized_parent_project(monkeypatch):
    writer=AsyncMock(return_value={"id":"event"})
    monkeypatch.setattr(engineering_activity,"record_audit_event",writer)
    row={"id":"note","inspection_id":"inspection","body":"private observation"}
    saved=await engineering_activity.saved_with_activity({"user_id":"owner"},row,
        action="field.note_created",entity_type="field_note",project_id="parent-project",
        metadata={"inspection_id":"inspection"})
    assert saved=={**row,"audit_recorded":True}
    writer.assert_awaited_once_with(action="field.note_created",entity_type="field_note",
        entity_id="note",actor_user_id="owner",project_id="parent-project",file_id=None,
        metadata={"inspection_id":"inspection"})
