"""Synthetic generation cannot be switched on for production or arbitrary databases."""
import base64
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.services.qa_generation import QA_NOTICE, QA_PROJECT_REF, qa_generation_allowed, synthetic_floor_plan


def config(environment="staging", project=QA_PROJECT_REF, url=None, enabled=True):
    return SimpleNamespace(
        ENVIRONMENT=environment, SUPABASE_PROJECT_ID=project,
        SUPABASE_URL=url if url is not None else f"https://{project}.supabase.co",
        QA_SYNTHETIC_GENERATION=enabled,
    )


@pytest.mark.parametrize("settings", [
    config(),
    config(environment="test", project="local-ci", url="http://127.0.0.1:54321"),
    config(environment="test", project="local-ci", url="http://localhost:54321"),
])
def test_only_approved_qa_targets(settings):
    assert qa_generation_allowed(settings)


@pytest.mark.parametrize("settings", [
    config(enabled=False),
    config(environment="production"),
    config(environment="development"),
    config(project="different-project"),
    config(url="https://different-project.supabase.co"),
    config(url=f"https://{QA_PROJECT_REF}.supabase.co.evil.example"),
    config(url=f"https://{QA_PROJECT_REF}.supabase.co:444"),
    config(url=f"https://{QA_PROJECT_REF}.supabase.co?x=y"),
    config(url=f"https://user@{QA_PROJECT_REF}.supabase.co"),
    config(environment="staging", project="local-ci", url="http://localhost:54321"),
    config(environment="test", project="local-ci", url="http://remote.example:54321"),
])
def test_misconfiguration_fails_closed(settings):
    assert not qa_generation_allowed(settings)


def test_fixture_is_repeatable_valid_png_with_nonblank_pixels():
    uri = synthetic_floor_plan()
    assert uri == synthetic_floor_plan()
    assert uri.startswith("data:image/png;base64,")
    with Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1], validate=True))) as image:
        assert image.format == "PNG"
        assert image.size == (1000, 760)
        assert image.getpixel((100, 145)) == (0, 0, 0)
        assert image.getpixel((0, 0)) == (255, 255, 255)
    with Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1], validate=True))) as image:
        image.verify()
    assert "NOT AI-GENERATED" in QA_NOTICE
    assert "compliance are NOT verified" in QA_NOTICE
