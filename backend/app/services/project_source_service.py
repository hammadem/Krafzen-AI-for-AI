"""Resolve internal source containers without exposing job IDs to customers."""
from uuid import UUID

from fastapi import HTTPException

from app.db.queries.job_queries import create_job, get_job
from app.db.queries.project_queries import get_project


async def resolve_project_source(user, *, project_id=None, job_id=None):
    if not project_id and not job_id:
        raise HTTPException(status_code=422, detail="Select a project")
    try:
        project_id = str(UUID(str(project_id))) if project_id else None
        job_id = str(UUID(str(job_id))) if job_id else None
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Invalid project or source identifier") from exc
    if job_id:
        job = await get_job(job_id, user)
        if not job or (project_id and str(job.get("project_id")) != project_id):
            raise HTTPException(status_code=404, detail="Project source not found")
        project_id = str(job["project_id"])
    project = await get_project(project_id, user)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("archived_at"):
        raise HTTPException(status_code=409, detail="Restore the project before adding drawings")
    if project.get("workspace_id"):
        raise HTTPException(status_code=503, detail="Organization processing requires verified regional infrastructure")
    if job_id:
        return job_id
    created = await create_job({"project_id":project_id,"status":"queued",
                                "transcript":None,"error_message":None}, user)
    if not created or not created.get("id") or created.get("error"):
        raise HTTPException(status_code=503, detail="Unable to prepare project drawing storage")
    return str(created["id"])
