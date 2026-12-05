"""
Dashboard endpoints — activity feed + workspace summary.
Owner: Tazwar (queue_owner). Feeds Sunny's UI shells (Step 4/5).
"""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from httpx import HTTPError
from postgrest.exceptions import APIError
from pydantic import BaseModel, Field

from app.db.queries.job_queries import get_jobs
from app.db.queries.project_queries import get_projects
from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.schemas.export_contracts import ExportStatus
from app.services.notification_service import get_notification_page, mark_as_read, set_read_state
from app.utils.logger import logger
from app.utils.queue_monitor import get_customer_queue_health

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


class ActivityEvent(BaseModel):
    id: str
    job_id: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    status: str | None = None
    occurred_at: datetime | None = None
    event_type: str
    event_name: str | None = None
    category: str
    actor_user_id: str | None = None
    actor_name: str | None = None
    message: str
    event_id: str | None = None
    action: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    metadata: dict = Field(default_factory=dict)


class ActivityFeedResponse(BaseModel):
    events: list[ActivityEvent]
    total: int
    has_more: bool = False


class WorkspaceSummary(BaseModel):
    total_projects: int
    total_jobs: int
    jobs_by_status: dict   # { "queued": 2, "completed": 5, ... }
    active_jobs: int        # queued + processing + validating + requires_review
    requires_attention: int # requires_review + failed


# Status → human label for the notification message
_STATUS_LABELS = {
    ExportStatus.QUEUED:          "Job queued and waiting to process",
    ExportStatus.PROCESSING:      "Job is being processed",
    ExportStatus.VALIDATING:      "Job is running compliance validation",
    ExportStatus.REQUIRES_REVIEW: "Job requires your review",
    ExportStatus.COMPLETED:       "Job completed successfully",
    ExportStatus.FAILED:          "Job failed — available to retry",
    ExportStatus.CANCELLED:       "Job was cancelled — available to retry",
}

_ACTIVE_STATES = {
    ExportStatus.QUEUED,
    ExportStatus.PROCESSING,
    ExportStatus.VALIDATING,
    ExportStatus.REQUIRES_REVIEW,
}

_ATTENTION_STATES = {
    ExportStatus.REQUIRES_REVIEW,
    ExportStatus.FAILED,
}


@router.get("/activity", response_model=ActivityFeedResponse)
async def get_activity_feed(
    project_id: str | None = Query(None, description="Filter to a specific project"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10_000),
    user=Depends(require_auth),
):
    """
    Recent project and workspace events visible to the authenticated user.
    Ordered by most recent first.
    """
    try:
        page_window = offset + limit + 1
        projects = await get_projects(user, limit=250)
        project_by_id = {str(project["id"]): project for project in projects}
        if project_id and project_id not in project_by_id:
            return ActivityFeedResponse(events=[], total=0, has_more=False)
        visible_projects = (
            [project_by_id[project_id]] if project_id else projects
        )
        project_ids = [str(project["id"]) for project in visible_projects]

        job_limit = asyncio.Semaphore(8)

        async def jobs_for_project(owned_project_id: str) -> list[dict]:
            async with job_limit:
                return await get_jobs(owned_project_id, user, limit=page_window)

        job_groups = await asyncio.gather(
            *(jobs_for_project(owned_project_id) for owned_project_id in project_ids)
        )
        raw_jobs = [job for group in job_groups for job in group]

        workspace_ids = await _get_user_workspace_ids(user["user_id"])
        activity_rows = await _get_activity_rows(project_ids, workspace_ids, page_window)

        events: list[ActivityEvent] = []
        recorded_job_statuses = {
            (str(row.get("job_id")), row.get("event_name") or row.get("action"))
            for row in activity_rows
            if row.get("job_id") and (row.get("event_name") or row.get("action"))
        }

        for row in activity_rows:
            event_name = row.get("event_name") or row.get("action") or "activity.updated"
            row_project_id = row.get("project_id")
            if row_project_id and str(row_project_id) not in project_by_id:
                continue  # workspace membership alone is not project authorization
            if project_id and str(row_project_id or "") != project_id:
                continue
            project = project_by_id.get(str(row_project_id)) if row_project_id else None
            metadata = row.get("metadata") or {}
            actor_user_id = row.get("actor_user_id")
            events.append(ActivityEvent(
                id=str(row.get("id") or row.get("event_id") or f"{event_name}-{row.get('created_at', '')}"),
                job_id=str(row["job_id"]) if row.get("job_id") else None,
                project_id=str(row_project_id) if row_project_id else None,
                project_name=_project_display_name(project),
                occurred_at=row.get("created_at") or row.get("timestamp"),
                event_type=event_name,
                event_name=event_name,
                category=_activity_category(event_name),
                actor_user_id=str(actor_user_id) if actor_user_id else None,
                actor_name=None,
                event_id=str(row.get("event_id") or row.get("id"))
                if row.get("event_id") or row.get("id")
                else None,
                action=row.get("action") or event_name,
                entity_type=row.get("entity_type"),
                entity_id=str(row["entity_id"]) if row.get("entity_id") else None,
                message=_activity_message(
                    event_name,
                    metadata,
                    None,
                    {},
                    row.get("message"),
                ),
                metadata=metadata,
            ))

        for job in raw_jobs:
            try:
                status = ExportStatus(job["status"])
            except ValueError:
                continue  # skip any non-contract rows (pre-migration)
            job_id = str(job["id"])
            if (job_id, f"export.{status.value}") in recorded_job_statuses:
                continue
            project = project_by_id.get(str(job["project_id"]))
            actor_user_id = project.get("user_id") if project else None
            events.append(ActivityEvent(
                id=job_id,
                job_id=job_id,
                project_id=str(job["project_id"]),
                project_name=_project_display_name(project),
                status=status.value,
                occurred_at=job.get("updated_at") or job.get("created_at"),
                event_type="status_change",
                event_name=f"export.{status.value}",
                category="exports",
                actor_user_id=str(actor_user_id) if actor_user_id else None,
                actor_name=None,
                message=_STATUS_LABELS.get(status, status.value),
                metadata={},
            ))

        events.sort(key=_event_time_sort_key, reverse=True)
        has_more = len(events) > offset + limit
        page_events = events[offset:offset + limit]
        actor_names = await _get_actor_names(
            [
                {"actor_user_id": event.actor_user_id, "metadata": event.metadata}
                for event in page_events
            ],
            visible_projects,
        )
        for event in page_events:
            event.actor_name = (
                actor_names.get(str(event.actor_user_id))
                if event.actor_user_id
                else None
            )
            event.message = _activity_message(
                event.event_name or event.event_type,
                event.metadata,
                event.actor_name,
                actor_names,
                event.message,
            )
        return ActivityFeedResponse(
            events=page_events,
            total=len(page_events),
            has_more=has_more,
        )

    except HTTPException:
        raise
    except (APIError, HTTPError, KeyError, TypeError, ValueError) as e:
        logger.error(f"Error occurred while fetching activity feed: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve activity feed.",
        ) from e


async def _get_user_workspace_ids(user_id: str) -> list[str]:
    owned, memberships = await asyncio.gather(
        run_in_threadpool(
            lambda: db.table("workspaces").select("id").eq("owner_id", user_id).execute()
        ),
        run_in_threadpool(
            lambda: db.table("workspace_members").select("workspace_id")
                .eq("user_id", user_id).execute()
        ),
    )
    return list({
        str(row["id"]) for row in (owned.data or [])
    } | {
        str(row["workspace_id"]) for row in (memberships.data or [])
    })


async def _get_activity_rows(
    project_ids: list[str],
    workspace_ids: list[str],
    fetch_limit: int,
) -> list[dict]:
    queries = []
    if project_ids:
        queries.append(
            run_in_threadpool(
                lambda: db.table("activity_events").select("*")
                    .in_("project_id", project_ids)
                    .order("created_at", desc=True)
                    .order("id", desc=True)
                    .range(0, fetch_limit - 1)
                    .execute()
            )
        )
    if workspace_ids:
        # organization_id is the legacy column; include it so rows written
        # before migration 016 synchronized the identifiers are still returned.
        for column in ("workspace_id", "organization_id"):
            queries.append(
                run_in_threadpool(
                    lambda column=column: db.table("activity_events").select("*")
                        .in_(column, workspace_ids)
                        .order("created_at", desc=True)
                        .order("id", desc=True)
                        .range(0, fetch_limit - 1)
                        .execute()
                )
            )
    responses = await asyncio.gather(*queries) if queries else []
    deduplicated = {
        str(row.get("id") or row.get("event_id")): row
        for response in responses
        for row in (response.data or [])
    }
    return list(deduplicated.values())


async def _get_actor_names(
    activity_rows: list[dict],
    projects: list[dict],
) -> dict[str, str]:
    actor_ids = {
        str(row["actor_user_id"])
        for row in activity_rows
        if row.get("actor_user_id")
    }
    for row in activity_rows:
        target_user_id = (row.get("metadata") or {}).get("target_user_id")
        if target_user_id:
            actor_ids.add(str(target_user_id))
    actor_ids.update(
        str(project["user_id"])
        for project in projects
        if project.get("user_id")
    )

    semaphore = asyncio.Semaphore(10)

    async def get_name(actor_id: str) -> tuple[str, str | None]:
        async with semaphore:
            try:
                response = await run_in_threadpool(
                    lambda: db.auth.admin.get_user_by_id(actor_id)
                )
                auth_user = response.user if response else None
                metadata = auth_user.user_metadata if auth_user else {}
                full_name = metadata.get("full_name") or metadata.get("name")
                if not full_name:
                    full_name = " ".join(
                        part for part in (
                            metadata.get("firstname") or metadata.get("first_name"),
                            metadata.get("lastname") or metadata.get("last_name"),
                        ) if part
                    )
                return actor_id, full_name or (auth_user.email if auth_user else None)
            except (APIError, HTTPError, KeyError, TypeError, ValueError) as e:
                logger.warning(
                    "Could not load activity actor name",
                    actor_user_id=actor_id,
                    error=str(e),
                )
                return actor_id, None

    names = await asyncio.gather(*(get_name(actor_id) for actor_id in actor_ids))
    return {actor_id: name for actor_id, name in names if name}


def _project_display_name(project: dict | None) -> str | None:
    if not project:
        return None
    name = project.get("name") or project.get("project_name") or project.get("input_text")
    if isinstance(name, str) and len(name) > 72:
        return f"{name[:69]}..."
    return name


def _event_time_sort_key(event: ActivityEvent) -> tuple[float, str]:
    timestamp = event.occurred_at
    if timestamp is None:
        return float("-inf"), event.id
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp.timestamp(), event.id


def _activity_category(event_name: str) -> str:
    if event_name.startswith(("file.", "upload.")):
        return "files"
    if event_name.startswith("ai."):
        return "ai"
    if event_name.startswith("revision."):
        return "revisions"
    if event_name.startswith(("team.", "member.")):
        return "team"
    if event_name.startswith(("permissions.", "permission.")):
        return "permissions"
    if event_name.startswith("export."):
        return "exports"
    return "all"


def _activity_message(
    event_name: str,
    metadata: dict,
    actor_name: str | None = None,
    actor_names: dict[str, str] | None = None,
    fallback: str | None = None,
) -> str:
    target_user_id = metadata.get("target_user_id")
    target = (
        (actor_names or {}).get(str(target_user_id))
        or metadata.get("target_user_name")
        or metadata.get("target_email")
    )
    if event_name == "team.role_changed":
        target = target or "member"
        old_role = metadata.get("from_role", "previous role")
        new_role = metadata.get("to_role", "new role")
        actor = actor_name or "A team member"
        return f"{actor} changed {target}'s role from {old_role.title()} to {new_role.title()}"
    if event_name == "team.member_removed":
        actor = actor_name or "A team member"
        return f"{actor} removed {target or 'a member'} from the workspace"
    if event_name == "team.member_invited":
        actor = actor_name or "A team member"
        return f"{actor} invited {target or 'a new member'} to the workspace"
    if event_name == "team.member_joined":
        return f"{actor_name or target or 'A team member'} joined the workspace"
    if event_name == "permissions.permission_changed" and target:
        old_role = metadata.get("from_role", "previous role")
        new_role = metadata.get("to_role", "new role")
        actor = actor_name or "A team member"
        return f"{actor} changed {target}'s permissions from {old_role.title()} to {new_role.title()}"
    if event_name == "permissions.access_granted":
        return f"Workspace access granted to {target or 'a member'}"
    if event_name == "permissions.access_revoked":
        return f"Workspace access revoked for {target or 'a member'}"
    return fallback or event_name.replace(".", " ").replace("_", " ").capitalize()


@router.get("/workspace-summary", response_model=WorkspaceSummary)
async def get_workspace_summary(user=Depends(require_auth)):
    """
    Aggregate workspace stats for the authenticated user.
    Used by Sunny's workspace summary panel (Step 5).
    """
    try:
        projects = await get_projects(user)
        total_projects = len(projects)

        all_jobs = []
        for p in projects:
            jobs = await get_jobs(p["id"], user)
            all_jobs.extend(jobs)

        jobs_by_status: dict = {s.value: 0 for s in ExportStatus}
        for job in all_jobs:
            try:
                s = ExportStatus(job["status"])
                jobs_by_status[s.value] += 1
            except ValueError:
                pass  # skip pre-migration rows

        active = sum(jobs_by_status[s.value] for s in _ACTIVE_STATES)
        attention = sum(jobs_by_status[s.value] for s in _ATTENTION_STATES)

        return WorkspaceSummary(
            total_projects=total_projects,
            total_jobs=len(all_jobs),
            jobs_by_status=jobs_by_status,
            active_jobs=active,
            requires_attention=attention,
        )

    except (APIError, HTTPError, KeyError, TypeError, ValueError) as e:
        logger.error(f"Error occurred while fetching workspace summary: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── Notifications ────────────────────────────────────────────────────────────

# The dashboard and direct notification routes share the persisted inbox.
_NOTIFICATION_TYPES = {
    "export_completed": ("Export completed", "success"),
    "export_failed": ("Export failed", "error"),
    "export_requires_review": ("Review required", "warning"),
    "validation_update": ("Validation update", "info"),
    "import_completed": ("Import completed", "success"),
    "project_invitation": ("Project invitation", "info"),
    "member_joined": ("Member joined", "info"),
    "project_assignment": ("Project assignment", "info"),
    "field_update": ("Field observation", "info"),
    "review_update": ("Drawing review", "info"),
    "compliance_update": ("Compliance screening saved", "warning"),
    "bim_validation": ("IFC validation saved", "info"),
    "billing_update": ("Subscription update", "info"),
    "revision_update": ("Drawing revision", "info"),
    "review_completed": ("Drawing screen completed", "info"),
    "import_failed": ("Import failed", "error"),
}


class NotificationItem(BaseModel):
    id: str
    title: str
    message: str
    read: bool
    created_at: datetime | None
    type: str


class NotificationsResponse(BaseModel):
    notifications: list[NotificationItem]
    total: int


@router.get("/notifications", response_model=NotificationsResponse)
async def get_notifications(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    unread_only: bool = Query(False, description="Return only unread notifications"),
    user=Depends(require_auth),
):
    rows, total = await get_notification_page(user["user_id"], unread_only, limit, offset)
    notifications = []
    for row in rows:
        kind = row["type"]
        title, severity = _NOTIFICATION_TYPES.get(kind, (kind.replace("_", " ").capitalize(), "info"))
        notifications.append(NotificationItem(
            id=row["id"], title=title, message=row["message"],
            read=row["is_read"], created_at=row.get("created_at"), type=severity,
        ))
    return NotificationsResponse(notifications=notifications, total=total)


@router.patch("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: UUID, user=Depends(require_auth)):
    if not await mark_as_read(str(notification_id), user["user_id"]):
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"id": str(notification_id), "read": True}


@router.patch("/notifications/{notification_id}/unread")
async def mark_notification_unread(notification_id: UUID, user=Depends(require_auth)):
    if not await set_read_state(str(notification_id), user["user_id"], False):
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"id": str(notification_id), "read": False}


# ── Members list ─────────────────────────────────────────────────────────────

class MemberItem(BaseModel):
    user_id: str
    email: str | None = None
    display_name: str | None = None
    role: str = "member"       # "owner" | "member" — extend when roles table exists


class MembersResponse(BaseModel):
    members: list[MemberItem]
    total: int


@router.get("/members", response_model=MembersResponse)
async def get_workspace_members(user=Depends(require_auth)):
    """
    Workspace members list for the authenticated user's workspace.
    Step 6 — Sunny's members UI shell.
    Currently returns the authenticated user only (single-user workspaces in Week 1).
    Extend when a workspace_members table is added.
    Response: { members: [{ user_id, email, display_name, role }], total }
    """
    try:
        # Week 1: workspaces are single-user (no members table yet).
        # Return the authed user as owner. Sunny can wire the shape now;
        # we extend this when multi-user workspace support lands.
        member = MemberItem(
            user_id=user["user_id"],
            email=user.get("email"),
            display_name=user.get("user_metadata", {}).get("full_name")
                         or user.get("email"),
            role="owner",
        )
        return MembersResponse(members=[member], total=1)

    except (APIError, HTTPError, KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=500, detail=str(e))


class QueueHealthResponse(BaseModel):
    counts_by_status: dict
    stuck_jobs: int
    stuck_job_ids: list[str]
    unknown_status_rows: int
    threshold_minutes: int
    assessed_at: str
    error: str | None = None


@router.get("/queue-health", response_model=QueueHealthResponse)
async def queue_health_endpoint(user=Depends(require_auth)):
    """
    Live queue health snapshot.
    Returns counts by status, stuck job count, and unknown-status rows
    (non-zero unknown rows means the contract migration hasn't run).
    Week 3 will expand with avg processing time, failure rate, retry frequency.
    Owner: Tazwar — monitoring foundation per Week 1 Step 6.
    """
    try:
        return await get_customer_queue_health(user["user_id"])
    except (APIError, HTTPError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        logger.error("Customer queue snapshot unavailable")
        raise HTTPException(status_code=503, detail="Queue health temporarily unavailable") from exc