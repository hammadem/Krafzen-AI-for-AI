"""Opt-in transactional notification delivery. No project text or identifiers in email."""
import asyncio
import os
from urllib.parse import urlsplit
from uuid import UUID
import httpx
from app.core.config import settings
from app.db.supabase_client import db
from app.services.supabase_service import supabase_service

def configured():
    origin=urlsplit(settings.FRONTEND_URL)
    return bool(settings.NOTIFICATION_EMAIL_ENABLED and settings.RESEND_API_KEY and settings.NOTIFICATION_EMAIL_FROM
        and origin.scheme=="https" and origin.hostname and not origin.username and not origin.password
        and origin.path in ("","/") and not origin.query and not origin.fragment)

async def call(name,params):
    response=await asyncio.to_thread(lambda:db.rpc(name,params).execute())
    if response is None or response.data is None:raise RuntimeError("Notification email database unavailable")
    return response.data

async def deliver(client,row):
    notification=str(UUID(row["notification_id"]))
    uid=str(UUID(row["user_id"]))
    if not configured():return "retry",None
    if await call("krafzen_notification_email_allowed",{"p_user":uid,"p_notification":notification}) is not True:
        return "suppressed",None
    auth_client=supabase_service.client
    if auth_client is None:return "retry",None
    # Fetch current verified address from the Auth admin API, not a user payload.
    result=await asyncio.to_thread(lambda:auth_client.auth.admin.get_user_by_id(uid))
    account=result.user if result else None
    if not account or str(account.id)!=uid or not account.email or not account.email_confirmed_at:
        return "suppressed",None
    if await call("krafzen_notification_email_allowed",{"p_user":uid,"p_notification":notification}) is not True:
        return "suppressed",None
    link=settings.FRONTEND_URL.rstrip("/")+"/workspace/notifications"
    body="You have a new KRAFZEN AI notification. Sign in to view it at "+link+". Manage or disable email alerts in the same page. No project information is included."
    # The idempotency key survives claims/restarts. No email or project content
    # is retained in the outbox or written to logs.
    try:
        response=await client.post("https://api.resend.com/emails",headers={
            "Authorization":"Bearer "+settings.RESEND_API_KEY,
            "Idempotency-Key":"krafzen-notification-"+notification},
            json={"from":settings.NOTIFICATION_EMAIL_FROM,"to":[account.email],
                "subject":"New KRAFZEN AI notification","text":body})
        if response.is_success:
            return "provider_accepted",str(UUID(response.json()["id"]))
        if response.status_code in (408,409,429) or response.status_code>=500:return "retry",None
        return "failed",None
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        return "retry",None

async def run_once(client):
    rows=await call("krafzen_claim_notification_email",{})
    if not rows:return False
    row=rows[0]
    try:state,provider=await deliver(client,row)
    except Exception:state,provider="retry",None
    saved=await call("krafzen_finish_notification_email",{"p_notification":row["notification_id"],"p_claim":row["claim_token"],"p_status":state,"p_provider":provider})
    if not saved:raise RuntimeError("Notification claim expired or changed")
    return True

async def run():
    actual=os.getenv("SUPABASE_URL","").rstrip("/")
    expected=os.getenv("KRAFZEN_EMAIL_WORKER_EXPECTED_SUPABASE_URL","").rstrip("/")
    origin=urlsplit(actual)
    if os.getenv("KRAFZEN_DEDICATED_EMAIL_WORKER")!="1" or not actual or actual!=expected or origin.scheme!="https" or not origin.hostname or origin.username or origin.password or origin.path or origin.query or origin.fragment or not configured():
        raise RuntimeError("Dedicated email worker requires explicitly approved HTTPS database and mail provider")
    async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
        while True:
            try:worked=await run_once(client)
            except Exception:
                # Do not log recipient, API payload or service credentials.
                worked=False
            await asyncio.sleep(1 if worked else 15)

if __name__=="__main__":asyncio.run(run())
