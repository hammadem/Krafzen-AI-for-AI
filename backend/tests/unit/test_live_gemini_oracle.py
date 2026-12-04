"""Offline tests for the independent acceptance oracle, not provider evidence."""
import copy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from verify_live_gemini import text_checks


def valid():
    return {
        "rooms": [{"name": "Bedroom", "area_sqft": 120, "ceiling_ft": 8}],
        "doors_inches": [{"width_in": 36}],
        "egress_windows_sqft": [{"area_sqft": 6}],
        "stairs": None,
        "notes": "",
    }


def test_expected_independent_fixture_passes():
    assert all(text_checks(valid()).values())


@pytest.mark.parametrize("mutator", [
    lambda d: d["rooms"][0].update(area_sqft=121),
    lambda d: d["rooms"][0].update(area_sqft="120"),
    lambda d: d["rooms"][0].update(ceiling_ft=float("nan")),
    lambda d: d["doors_inches"][0].update(width_in=True),
    lambda d: d["egress_windows_sqft"].append({"area_sqft": 6}),
    lambda d: d.update(stairs={"rise_in": 7, "tread_in": 10}),
    lambda d: d.pop("stairs"),
    lambda d: d["rooms"].append(copy.deepcopy(d["rooms"][0])),
    lambda d: d.pop("notes"),
])
def test_invalid_or_invented_measurements_fail(mutator):
    data = valid()
    mutator(data)
    assert not all(text_checks(data).values())


def test_empty_response_fails():
    assert not all(text_checks({}).values())
    assert not all(text_checks(None).values())
