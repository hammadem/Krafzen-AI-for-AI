import pytest

from app.export_worker import validate_environment


@pytest.fixture
def approved(monkeypatch):
    values = {
        "KRAFZEN_DEDICATED_EXPORT_WORKER": "1",
        "KRAFZEN_WORKER_EXPECTED_SUPABASE_URL": "http://127.0.0.1:54321",
        "SUPABASE_URL": "http://127.0.0.1:54321",
        "SUPABASE_SERVICE_ROLE_KEY": "test-only",
        "ENVIRONMENT": "test",
        "CURRENT_REGION_CODE": "global",
        "WORKER_POOL_NAME": "render-default-nodes",
        "KRAFZEN_EXPORT_WORKER_ENABLED": "0",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


def test_approved_disposable_worker(approved):
    validate_environment()


@pytest.mark.parametrize("key,value", [
    ("KRAFZEN_DEDICATED_EXPORT_WORKER", "0"),
    ("KRAFZEN_WORKER_EXPECTED_SUPABASE_URL", ""),
    ("SUPABASE_URL", "https://wrong-project.supabase.co"),
    ("SUPABASE_SERVICE_ROLE_KEY", ""),
    ("ENVIRONMENT", "production"),
    ("CURRENT_REGION_CODE", "us"),
    ("WORKER_POOL_NAME", "render-us-nodes"),
    ("KRAFZEN_EXPORT_WORKER_ENABLED", "1"),
])
def test_worker_fails_closed(approved, key, value):
    approved.setenv(key, value)
    with pytest.raises(RuntimeError):
        validate_environment()
