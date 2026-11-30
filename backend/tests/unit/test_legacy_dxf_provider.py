"""Regression tests for retired external DXF modes."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import dxf_generator as routes


@pytest.mark.parametrize("mode", ["LOCAL", "local", " Local "])
def test_local_converter_selected(monkeypatch, mode):
    service = object()
    monkeypatch.setattr(routes, "settings", SimpleNamespace(DXF_GENERATION_METHOD=mode))
    monkeypatch.setattr(routes, "local_dxf_service", service)
    assert routes._require_local_dxf_service() is service


@pytest.mark.parametrize("mode", ["API", "api", "unknown", "", None])
def test_retired_or_invalid_converter_is_unavailable(monkeypatch, mode):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(DXF_GENERATION_METHOD=mode))
    monkeypatch.setattr(routes, "local_dxf_service", object())
    with pytest.raises(HTTPException) as exc:
        routes._require_local_dxf_service()
    assert exc.value.status_code == 503
    assert "Configure LOCAL" in exc.value.detail


def test_missing_local_converter_is_unavailable(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(DXF_GENERATION_METHOD="LOCAL"))
    monkeypatch.setattr(routes, "local_dxf_service", None)
    with pytest.raises(HTTPException) as exc:
        routes._require_local_dxf_service()
    assert exc.value.status_code == 503
