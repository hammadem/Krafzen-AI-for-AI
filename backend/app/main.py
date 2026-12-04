"""FastAPI entry point for KRAFZEN AI backend."""

import asyncio
import logging
import os
import re
import threading
import traceback
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from app.api import health, transcriber
from app.core.config import settings
from app.core.logging_config import init_sentry
from app.routes import (
    activity_routes,
    asbuilt_routes,
    architecture_routes,
    bim_geometry_routes,
    branding_routes,
    cad_generation_routes,
    cad_layout_routes,
    chat_routes,
    compliance_assessment_routes,
    dashboard_routes,
    export_routes,
    export_validation_routes,
    file_routes,
    field_routes,
    invite_routes,
    job_routes,
    notification_routes,
    personal_asset_routes,
    payment_routes,
    project_routes,
    region_routes,
    report_routes,
    review_routes,
    user_routes,
    workspace_routes,
    assignment_routes,
    file_share_routes,
)
from app.middlewares.paid_access import require_paid_subscription
from app.services.worker_service import _poll_export_jobs
from app.utils.error_handler import add_exception_handlers

logger = logging.getLogger(__name__)


def _bootstrap_oda_bundle() -> None:
    """Warm up DWG runtime asynchronously."""
    try:
        from app.services.dwg_converter_service import dwg_converter_service
        from app.services.oda_bundle import warm_dwg_runtime

        if dwg_converter_service.converter_type == "ODA" and settings.DWG_ODA_USE_AUTHORIZED:
            warm_dwg_runtime()
        if dwg_converter_service.is_configured():
            logger.info("DWG: selected converter executable available")
        else:
            logger.warning(
                "DWG: converter not configured after bootstrap "
                "(check R2 credentials or DWG_ODA_DEB_URL)"
            )
    except Exception as oda_err:
        logger.error("DWG: ODA bundle bootstrap failed: %s", oda_err, exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context manager."""
    # 1. Warm OpenAPI cache
    app.openapi_schema = None
    app.openapi()
    logger.info("OpenAPI schema rebuilt successfully — all routes loaded.")

    # 2. Check Supabase JWT environment
    if not (getattr(settings, "SUPABASE_JWT_SECRET", None) or "").strip():
        if (getattr(settings, "SUPABASE_ANON_KEY", None) or "").strip():
            logger.info(
                "Legacy user tokens will be verified by Supabase Auth over HTTPS; "
                "asymmetric sessions use the project's public JWKS."
            )
        else:
            logger.warning(
                "Supabase authentication has neither a legacy JWT secret nor "
                "a public key for HTTPS Auth-server verification. Private API "
                "access will fail closed."
            )
    if not (getattr(settings, "SUPABASE_PROJECT_ID", None) or "").strip():
        logger.warning(
            "SUPABASE_PROJECT_ID is not set. JWT issuer check will fail; authenticated calls may return 401. "
            "Set SUPABASE_PROJECT_ID on Render to match your Supabase project ref."
        )

    # 3. Log route directory
    logger.info("Registered routes:")
    for route in app.routes:
        if hasattr(route, "path"):
            methods = getattr(route, "methods", ["GET"])
            logger.info("  %s [%s]", route.path, ",".join(methods))

    # 4. Bootstrap ODA bundle in worker thread
    threading.Thread(
        target=_bootstrap_oda_bundle, daemon=True, name="oda-bundle-bootstrap"
    ).start()

    # 5. Avoid repeatedly polling a database that has no connection credentials.
    # Environment changes cause a fresh deployment and the worker starts then.
    poll_task = None
    # An HTTP API process must not start destructive background work simply
    # because it has database credentials. Staging may share infrastructure
    # with another environment; only dedicated, explicitly configured workers
    # are permitted to dequeue exports.
    worker_enabled = os.getenv("KRAFZEN_EXPORT_WORKER_ENABLED", "").strip().lower() in {
        "1", "true", "yes"
    }
    from app.services.qa_generation import qa_database_allowed
    qa_worker_allowed = (
        worker_enabled and qa_database_allowed(settings)
        and bool(settings.SUPABASE_SERVICE_ROLE_KEY)
        and os.getenv("CURRENT_REGION_CODE", "") == "global"
        and os.getenv("WORKER_POOL_NAME", "") == "render-default-nodes"
        and os.getenv("KRAFZEN_EXPORT_WORKER_CONCURRENCY", "1") == "1"
    )
    if qa_worker_allowed:
        poll_task = asyncio.create_task(_poll_export_jobs())
        logger.info("[startup] Isolated QA API export worker enabled")
    elif worker_enabled:
        logger.error("[startup] API export poller rejected: only isolated QA global single-job processing is allowed")
    else:
        logger.info("[startup] Export worker disabled by default (safe API-only mode)")
    app.state.qa_export_worker_task = poll_task

    yield

    # Clean shutdown
    if poll_task is not None:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            logger.info("[shutdown] Export job poller cancelled successfully")


app = FastAPI(
    title="KRAFZEN AI Backend",
    description="API for voice/text to DXF conversion MVP",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


class WildcardCORSMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        origin = request.headers.get("origin")
        is_allowed = False

        if origin:
            # 1. Allow local development origins automatically (any port on localhost or 127.0.0.1)
            if re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", origin):
                is_allowed = True
            elif hasattr(settings, "FRONTEND_URL") and settings.FRONTEND_URL == origin:
                is_allowed = True
            elif hasattr(settings, "ALLOWED_ORIGINS_LIST"):
                for allowed_origin in settings.ALLOWED_ORIGINS_LIST:
                    if allowed_origin == origin:
                        is_allowed = True
                        break
                    elif "*" in allowed_origin:
                        pattern = allowed_origin.replace(".", r"\.").replace("*", ".*")
                        if re.match(pattern, origin):
                            is_allowed = True
                            break

        if request.method == "OPTIONS":
            response = Response()
            if is_allowed:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Access-Control-Allow-Methods"] = (
                    "GET, POST, PUT, DELETE, OPTIONS, PATCH"
                )
                response.headers["Access-Control-Allow-Headers"] = (
                    "Authorization, Content-Type, Idempotency-Key, If-Match, Accept, apikey"
                )
                response.headers["Access-Control-Expose-Headers"] = (
                    "Idempotency-Key, ETag, Content-Disposition"
                )
                response.headers["Access-Control-Max-Age"] = "600"
            return response

        try:
            response = await call_next(request)
        except Exception as e:
            traceback.print_exc()
            logger.error("Middleware exception: %s", e, exc_info=True)
            response = JSONResponse(
                status_code=500, content={"detail": "Internal Server Error"}
            )

        if is_allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, DELETE, OPTIONS, PATCH"
            )
            response.headers["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type, Idempotency-Key, If-Match, Accept, apikey"
            )
            response.headers["Access-Control-Expose-Headers"] = (
                "Idempotency-Key, ETag, Content-Disposition"
            )

        return response


app.add_middleware(WildcardCORSMiddleware)

logger.info("Registering API routes")

# Paid-only engineering and workspace APIs. Auth and checkout remain available.
paid_access = [Depends(require_paid_subscription)]

app.include_router(project_routes.router, prefix="/api/v1", tags=["Projects"], dependencies=paid_access)
app.include_router(job_routes.router, prefix="/api/v1", tags=["Jobs"], dependencies=paid_access)
app.include_router(file_routes.router, prefix="/api/v1", tags=["Files"], dependencies=paid_access)
app.include_router(asbuilt_routes.router, prefix="/api/v1", tags=["As-Built"], dependencies=paid_access)
app.include_router(cad_generation_routes.router, prefix="/api/v1", tags=["CAD Generation"], dependencies=paid_access)
app.include_router(cad_layout_routes.router, prefix="/api/v1", dependencies=paid_access)
app.include_router(compliance_assessment_routes.router, prefix="/api/v1", tags=["Measured Compliance"], dependencies=paid_access)
app.include_router(bim_geometry_routes.router, prefix="/api/v1", tags=["IFC 3D Geometry"], dependencies=paid_access)
app.include_router(review_routes.router, prefix="/api/v1", tags=["Reviews and Redlines"], dependencies=paid_access)
app.include_router(field_routes.router, prefix="/api/v1", tags=["Field Inspections"], dependencies=paid_access)
app.include_router(chat_routes.router, prefix="/api/v1", tags=["Chat"], dependencies=paid_access)
app.include_router(payment_routes.router, prefix="/api/v1", tags=["Payments"])
app.include_router(user_routes.router, prefix="/api/v1", tags=["Users"])
app.include_router(architecture_routes.router, prefix="/api/v1", tags=["Architecture Contracts"])
app.include_router(health.router, prefix="/health", tags=["Health"])
app.include_router(transcriber.router, prefix="/api/v1", tags=["Transcriber"], dependencies=paid_access)
app.include_router(dashboard_routes.router, prefix="/api/v1", tags=["Dashboard"], dependencies=paid_access)
app.include_router(workspace_routes.router, prefix="/api/v1", tags=["Workspaces"], dependencies=paid_access)
app.include_router(assignment_routes.router, prefix="/api/v1", tags=["Project assignments"], dependencies=paid_access)
app.include_router(file_share_routes.router,prefix="/api/v1",dependencies=paid_access)
app.include_router(activity_routes.router, prefix="/api/v1", tags=["Activity"], dependencies=paid_access)
app.include_router(notification_routes.router, prefix="/api/v1", tags=["Notifications"], dependencies=paid_access)
app.include_router(personal_asset_routes.router, prefix="/api/v1", dependencies=paid_access)
app.include_router(export_validation_routes.router, prefix="/api/v1", tags=["Export Validation"], dependencies=paid_access)
app.include_router(invite_routes.router, prefix="/api/v1", tags=["Invites"], dependencies=paid_access)
app.include_router(export_routes.router, prefix="/api/v1", tags=["Exports"], dependencies=paid_access)

app.include_router(region_routes.router, prefix="/api/v1", dependencies=paid_access)
app.include_router(branding_routes.router, prefix="/api/v1", dependencies=paid_access)
app.include_router(report_routes.router, prefix="/api/v1", dependencies=paid_access)

# DXF Generator Router
try:
    logger.info("Attempting to import DXF generator module")
    from app.api import dxf_generator

    app.include_router(
        dxf_generator.router, prefix="/api/v1/dxf", tags=["DXF Generator"], dependencies=paid_access
    )
    logger.info("DXF generator router registered successfully")
except Exception as e:
    logger.error(
        "Failed to import/register DXF generator module: %s", e, exc_info=True
    )


@app.get("/")
async def root():
    return {
        "message": "KRAFZEN AI API",
        "version": "0.1.0",
        "status": "running",
    }


# Initialize Sentry and error handlers
init_sentry(settings.SENTRY_DSN)
add_exception_handlers(app)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)