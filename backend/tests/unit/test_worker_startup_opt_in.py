"""Staging/API processes must not consume export jobs on startup by default."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app import main as main_module


@pytest.mark.asyncio
async def test_http_api_does_not_start_worker_when_database_is_configured():
    with (
        patch.dict("os.environ", {}, clear=False),
        patch.object(main_module.settings, "SUPABASE_URL", "https://db.invalid"),
        patch.object(main_module.settings, "SUPABASE_SERVICE_ROLE_KEY", "staging-secret"),
        patch.object(main_module, "_poll_export_jobs", new_callable=AsyncMock) as poll,
        patch.object(main_module.threading.Thread, "start"),
        patch("os.getenv", side_effect=lambda key, default="": (
            "" if key == "KRAFZEN_EXPORT_WORKER_ENABLED" else default
        )),
    ):
        async with main_module.lifespan(main_module.app):
            pass

    poll.assert_not_called()


@pytest.mark.asyncio
async def test_isolated_qa_api_worker_requires_explicit_flag_and_credentials():
    entered = asyncio.Event()

    async def idle_worker():
        entered.set()
        await asyncio.Event().wait()

    with (
        patch.dict("os.environ", {"KRAFZEN_EXPORT_WORKER_ENABLED": "true","CURRENT_REGION_CODE":"global","WORKER_POOL_NAME":"render-default-nodes","KRAFZEN_EXPORT_WORKER_CONCURRENCY":"1"}),
        patch.object(main_module.settings, "ENVIRONMENT", "staging"),
        patch.object(main_module.settings, "SUPABASE_PROJECT_ID", "nykzdyzbjbigapnmohsn"),
        patch.object(main_module.settings, "SUPABASE_URL", "https://nykzdyzbjbigapnmohsn.supabase.co"),
        patch.object(main_module.settings, "SUPABASE_SERVICE_ROLE_KEY", "staging-secret"),
        patch.object(main_module, "_poll_export_jobs", side_effect=idle_worker) as poll,
        patch.object(main_module.threading.Thread, "start"),
    ):
        async with main_module.lifespan(main_module.app):
            await asyncio.wait_for(entered.wait(), timeout=1)

    poll.assert_called_once()


@pytest.mark.asyncio
async def test_opted_in_worker_does_not_start_without_database_keys():
    with (
        patch.dict("os.environ", {"KRAFZEN_EXPORT_WORKER_ENABLED": "1"}),
        patch.object(main_module.settings, "SUPABASE_URL", ""),
        patch.object(main_module.settings, "SUPABASE_SERVICE_ROLE_KEY", ""),
        patch.object(main_module, "_poll_export_jobs", new_callable=AsyncMock) as poll,
        patch.object(main_module.threading.Thread, "start"),
    ):
        async with main_module.lifespan(main_module.app):
            pass

    poll.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("environment,project,url,region,pool,concurrency",[
    ("production","nykzdyzbjbigapnmohsn","https://nykzdyzbjbigapnmohsn.supabase.co","global","render-default-nodes","1"),
    ("staging","wrong-project","https://wrong-project.supabase.co","global","render-default-nodes","1"),
    ("staging","nykzdyzbjbigapnmohsn","https://wrong-project.supabase.co","global","render-default-nodes","1"),
    ("staging","nykzdyzbjbigapnmohsn","https://nykzdyzbjbigapnmohsn.supabase.co","us","render-default-nodes","1"),
    ("staging","nykzdyzbjbigapnmohsn","https://nykzdyzbjbigapnmohsn.supabase.co","global","another-pool","1"),
    ("staging","nykzdyzbjbigapnmohsn","https://nykzdyzbjbigapnmohsn.supabase.co","global","render-default-nodes","2"),
])
async def test_opt_in_api_worker_cannot_run_outside_isolated_qa(environment,project,url,region,pool,concurrency):
    with (
        patch.dict("os.environ",{"KRAFZEN_EXPORT_WORKER_ENABLED":"true","CURRENT_REGION_CODE":region,
                                 "WORKER_POOL_NAME":pool,"KRAFZEN_EXPORT_WORKER_CONCURRENCY":concurrency}),
        patch.object(main_module.settings,"ENVIRONMENT",environment),
        patch.object(main_module.settings,"SUPABASE_PROJECT_ID",project),
        patch.object(main_module.settings,"SUPABASE_URL",url),
        patch.object(main_module.settings,"SUPABASE_SERVICE_ROLE_KEY","staging-secret"),
        patch.object(main_module,"_poll_export_jobs",new_callable=AsyncMock) as poll,
        patch.object(main_module.threading.Thread,"start"),
    ):
        async with main_module.lifespan(main_module.app):
            assert main_module.app.state.qa_export_worker_task is None
    poll.assert_not_called()
