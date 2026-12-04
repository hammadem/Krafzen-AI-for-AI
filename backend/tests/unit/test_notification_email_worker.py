from types import SimpleNamespace
from unittest.mock import AsyncMock,MagicMock,patch
from uuid import uuid4
import httpx
import pytest
from app import notification_email_worker as worker
@pytest.mark.asyncio
async def test_provider_contract_contains_only_generic_notification():
    uid,nid,provider=map(str,(uuid4(),uuid4(),uuid4()))
    account=SimpleNamespace(id=uid,email="recipient@example.test",email_confirmed_at="2026-12-01")
    auth=MagicMock();auth.auth.admin.get_user_by_id.return_value=SimpleNamespace(user=account)
    captured=[]
    def response(request):
        import json
        assert request.url.host=="api.resend.com"
        assert request.headers["idempotency-key"]=="krafzen-notification-"+nid
        payload=json.loads(request.content);captured.append(payload)
        assert payload["to"]==[account.email] and nid not in payload["text"] and uid not in payload["text"]
        return httpx.Response(200,json={"id":provider})
    with patch.object(worker,"configured",return_value=True),patch.object(worker,"call",AsyncMock(return_value=True)),patch.object(worker.supabase_service,"client",auth),patch.object(worker.settings,"RESEND_API_KEY","test-key"),patch.object(worker.settings,"NOTIFICATION_EMAIL_FROM","noreply@example.test"),patch.object(worker.settings,"FRONTEND_URL","https://example.test"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            assert await worker.deliver(client,{"notification_id":nid,"user_id":uid})==("provider_accepted",provider)
    assert len(captured)==1
@pytest.mark.asyncio
async def test_opt_out_never_contacts_provider():
    with patch.object(worker,"configured",return_value=True),patch.object(worker,"call",AsyncMock(return_value=False)):
        client=MagicMock()
        assert await worker.deliver(client,{"notification_id":str(uuid4()),"user_id":str(uuid4())})==("suppressed",None)
        client.post.assert_not_called()
