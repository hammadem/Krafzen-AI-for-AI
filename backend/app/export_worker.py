"""Dedicated global export poller, never an HTTP API or sovereign worker.

The operator must use a separate approved database for staging. This guard
binds the process to the intended endpoint; it does not prove isolation.
"""
import asyncio
import os
from urllib.parse import urlsplit


def validate_environment():
    expected = os.getenv("KRAFZEN_WORKER_EXPECTED_SUPABASE_URL", "").rstrip("/")
    actual = os.getenv("SUPABASE_URL", "").rstrip("/")
    if os.getenv("KRAFZEN_DEDICATED_EXPORT_WORKER") != "1":
        raise RuntimeError("Dedicated export worker is not explicitly enabled")
    if not expected or actual != expected:
        raise RuntimeError("Worker database endpoint does not match approved endpoint")
    target = urlsplit(actual)
    if target.username or target.password or target.path or target.query or target.fragment:
        raise RuntimeError("Invalid worker database origin")
    local = target.hostname in {"127.0.0.1", "localhost"}
    if target.scheme != "https" and not (
        local and target.scheme == "http" and os.getenv("ENVIRONMENT") == "test"
    ):
        raise RuntimeError("Worker requires HTTPS or disposable loopback QA")
    if not target.hostname or not os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
        raise RuntimeError("Worker database credentials are missing")
    if os.getenv("CURRENT_REGION_CODE") != "global" or os.getenv("WORKER_POOL_NAME") != "render-default-nodes":
        raise RuntimeError("Dedicated worker supports global exports only")
    if os.getenv("KRAFZEN_EXPORT_WORKER_ENABLED", "").lower() not in {"", "0", "false", "no"}:
        raise RuntimeError("Do not enable the API startup poller in the dedicated worker")


def main():
    validate_environment()
    from app.services.worker_service import _poll_export_jobs

    asyncio.run(_poll_export_jobs())


if __name__ == "__main__":
    main()
