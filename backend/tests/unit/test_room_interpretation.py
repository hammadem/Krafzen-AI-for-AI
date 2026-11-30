"""Strict, explicit room interpretation and no-invention boundaries."""
import pytest

from app.services.room_interpretation import parse_explicit_room, validate_candidate


def test_explicit_units_openings_and_clear_area():
    spec, geometry = parse_explicit_room(
        "room Office width 5000 mm length 4 m wall 20 cm; door south at 100 cm width 900 mm; window north at 2 m width 1200 mm"
    )
    assert spec["room_name"] == "Office"
    assert spec["exterior_width_m"] == 5
    assert spec["exterior_length_m"] == 4
    assert spec["wall_thickness_m"] == .2
    assert spec["openings"][0]["clear_width_m"] == .9
    assert spec["openings"][1]["offset_m"] == 2
    assert geometry["autocad_insunits"] == 6
    assert geometry["interior_clear_area_m2"] == 16.56
    assert geometry["engineering_accuracy_verified"] is False


def test_feet_and_inches_convert():
    spec, _ = parse_explicit_room("room Study width 16 ft length 12 ft wall 8 in")
    assert spec["exterior_width_m"] == pytest.approx(4.8768)
    assert spec["wall_thickness_m"] == pytest.approx(.2032)


@pytest.mark.parametrize("command", [
    "room Office width 5 length 4 m wall 200 mm",
    "room Office width 5 m length 4 m",
    "room Office width 5 m length 4 m wall 200 mm; add stairs",
    "room Office width 5 m length 4 m wall 200 mm; door south at 1 m width 900",
    "room Office width 5 m length 4 m wall 200 mm; door south at 1 m width 900 mm; door south at 3 m width 900 mm",
    "room Office width 5 m length 4 m wall 200 mm; window north at 4.8 m width 900 mm",
    "room Office width 5 m length 4 m wall 200 mm;",
    "room Office width 5 m length 4 m wall 200 mm; door south at 1 m width .9 m",
    "room Office width 5 m length 4 m wall 200 mm; door south at 1 m width 1 m; window south at 1.5 m width 1 m",
])
def test_unsupported_incomplete_or_invalid_commands_reject(command):
    with pytest.raises(ValueError):
        parse_explicit_room(command)


def test_provider_candidate_strict_and_complete():
    good = {"room_name":"Office","exterior_width_m":5.0,"exterior_length_m":4.0,
            "wall_thickness_m":.2,"openings":[]}
    assert validate_candidate(good)[0] == good
    for bad in [
        {**good,"extra":True}, {**good,"exterior_width_m":"5"},
        {**good,"wall_thickness_m":None}, {**good,"openings":None},
        {**good,"openings":[{"kind":"door","side":"south","offset_m":1.0}]},
    ]:
        with pytest.raises(ValueError):
            validate_candidate(bad)
