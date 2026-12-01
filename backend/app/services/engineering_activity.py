"""Existing project activity service integration for saved engineering work.

Audit only identifiers and status/count evidence, never customer content.
A storage/DB operation already committed by its route must not be replayed
just because the subsequent audit insert failed. Return the audit outcome
explicitly and log failures for operators.
"""
from app.services.activity_service import record_audit_event
from app.utils.logger import logger

async def record_engineering_activity(user,record,*,action,entity_type,file_id=None,metadata=None,project_id=None):
    try:
        actor=str(user["user_id"])
        entity_id=str(record["id"])
        project_id=str(project_id or record["project_id"])
        if not actor or not entity_id or not project_id:
            raise ValueError("Missing activity identifiers")
        await record_audit_event(action=action,entity_type=entity_type,entity_id=entity_id,
            actor_user_id=actor,project_id=project_id,file_id=str(file_id) if file_id else None,
            metadata=metadata or {})
        return True
    except Exception:
        logger.exception("Engineering activity insert failed",action=action,entity_type=entity_type)
        return False


async def saved_with_activity(user,record,**kwargs):
    recorded=await record_engineering_activity(user,record,**kwargs)
    return {**record,"audit_recorded":recorded}
