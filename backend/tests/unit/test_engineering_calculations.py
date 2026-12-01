import json
from hashlib import sha256
from math import pi
import pytest
from app.services.engineering_calculations import calculate_command,beam_uniform,straight_flow

BEAM="/calc beam span 6 m udl 10 kN/m E 200 GPa I 0.0003 m4"
PIPE="/calc pipe length 20 m inside diameter 50 mm flow 1 L/s density 998 kg/m3 darcy 0.02"
DUCT="/calc duct length 10 m inside width 400 mm height 200 mm flow 200 L/s density 1.2 kg/m3 darcy 0.02"

def test_beam_reactions_moment_and_deflection():
    answer,digest,data=calculate_command(BEAM)
    r=data["results"]
    assert r["left_reaction_N"]==r["right_reaction_N"]==30000
    assert r["max_sagging_moment_Nm"]==45000
    assert r["max_downward_deflection_m"]==pytest.approx(.0028125)
    assert data["engineering_accuracy_verified"] is False and data["requires_professional_review"] is True
    assert digest==sha256(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    assert digest in answer
    assert calculate_command(BEAM)[1]==digest

def test_pipe_continuity_and_pressure_loss():
    _,_,data=calculate_command(PIPE)
    r=data["results"]
    assert r["internal_area_m2"]==pytest.approx(pi*.05**2/4)
    assert r["mean_velocity_m_per_s"]==pytest.approx(.509295817894)
    assert r["friction_pressure_drop_Pa"]==pytest.approx(1035.466,rel=.001)

def test_rectangular_duct_hydraulic_diameter():
    _,_,data=calculate_command(DUCT)
    r=data["results"]
    assert r["mean_velocity_m_per_s"]==pytest.approx(2.5)
    assert r["hydraulic_diameter_m"]==pytest.approx(4*.08/1.2)
    assert r["friction_pressure_drop_Pa"]==pytest.approx(2.8125)

@pytest.mark.parametrize("command",[
    BEAM.replace("6 m","6"),BEAM.replace("0.0003","0"),BEAM.replace("200 GPa","steel"),
    PIPE.replace("darcy 0.02",""),PIPE.replace("50 mm","0 mm"),PIPE.replace("0.02","nan"),
    DUCT.replace("density 1.2 kg/m3",""),DUCT+"; approve design"
])
def test_incomplete_or_unsupported_calculation_abstains(command):
    with pytest.raises(ValueError):calculate_command(command)

@pytest.mark.parametrize("value",[float("inf"),float("nan"),True,-1])
def test_invalid_numeric_values(value):
    with pytest.raises(ValueError):beam_uniform(6,10,200,value)
