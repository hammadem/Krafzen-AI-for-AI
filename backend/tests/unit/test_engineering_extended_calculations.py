import pytest
from app.services.engineering_calculations import calculate_command,beam_point,cantilever_tip,pipe_viscous,steady_wall,balanced_three_phase

def test_beam_centre_point():
    r=beam_point(6,12,3,200,.0003)["results"]
    assert r["left_reaction_N"]==r["right_reaction_N"]==6000
    assert r["max_sagging_moment_Nm"]==18000
    assert r["max_downward_deflection_m"]==pytest.approx(.0009)
def test_cantilever():
    r=cantilever_tip(3,10,200,.0002)["results"]
    assert r["max_abs_moment_Nm"]==30000
    assert r["tip_downward_deflection_m"]==pytest.approx(.00225)
def test_viscous_laminar_and_zero():
    r=pipe_viscous(10,.001,1000,.001,.05,0)["results"]
    assert r["flow_regime"]=="laminar"
    assert r["darcy_friction_factor"]==pytest.approx(64/r["reynolds_number"])
    assert pipe_viscous(10,0,1000,.001,.05,0)["results"]["total_pressure_drop_Pa"]==0
def test_transition_abstains():
    # choose Q such that Re=3000 exactly
    from math import pi
    Q=3000*.001* pi*.05/(4*1000)*1000
    with pytest.raises(ValueError,match="Transitional"):
        pipe_viscous(10,Q,1000,.001,.05,0)
def test_wall_and_three_phase():
    assert steady_wall(10,20,10,10,[(.2,.04)])["results"]["absolute_heat_rate_W"]==pytest.approx(200/5.2)
    assert balanced_three_phase(12,400,.8)["results"]["line_rms_current_A"]==pytest.approx(21.6506350946)
@pytest.mark.parametrize("command",[
    "/calc beam point span 6 m load 12 kN at 3 m E 200 GPa I 0.0003 m4",
    "/calc cantilever span 3 m tip load 10 kN E 200 GPa I 0.0002 m4",
    "/calc pipe length 20 m inside diameter 50 mm flow 1 L/s density 998 kg/m3 viscosity 0.001 Pa s roughness 0.01 mm minor K 2",
    "/calc wall area 10 m2 delta 20 K hi 10 W/m2K ho 10 W/m2K; layer 200 mm k 0.04 W/mK",
    "/calc three phase input 12 kW voltage 400 V pf 0.8",
])
def test_explicit_commands(command):
    answer,digest,r=calculate_command(command)
    assert digest in answer and r["requires_professional_review"] and not r["code_compliance_determined"]
@pytest.mark.parametrize("command",["/calc beam point span 6 m load 12 kN at 8 m E 200 GPa I 0.0003 m4","/calc wall area 10 m2 delta 20 K hi 10 W/m2K ho 10 W/m2K; layer 200 mm","/calc three phase input 12 kW voltage 400 V pf 1.2","/calc three phase input 12 kW voltage 400 V pf 0.8; approve breaker"])
def test_missing_or_invalid_refused(command):
    with pytest.raises(ValueError):calculate_command(command)
