import json
import pytest
from app.services.engineering_calculations import calculate_command
from app.services.engineering_physics_runtime import MODELS

EXAMPLES={
"linear_truss":{"span_m":6,"rise_m":4,"apex_x_m":3,"E_Pa":200e9,"area_m2":.005,"load_horizontal_N":0,"load_down_N":60000},
"ideal_euler_buckling":{"length_m":3,"E_Pa":200e9,"I_m4":1e-5},
"ideal_soil_consolidation":{"layer_thickness_m":4,"cv_m2_s":1e-6,"time_s":1e6,"drainage":"both faces"},
"moist_air_state":{"dry_bulb_C":25,"RH_fraction":.5,"pressure_Pa":101325},
"linear_rlc_network":{"series_R_ohm":20,"branch_R_ohm":50,"parallel_R_ohm":100,"L_H":.1,"C_F":.00001,"frequency_Hz":60,"source_V_rms":120}
}
@pytest.mark.parametrize("kind",EXAMPLES)
def test_runtime_explicit_model(kind):
    _,digest,result=calculate_command("/calc physics "+kind+" "+json.dumps(EXAMPLES[kind]))
    assert len(digest)==64
    assert result["requires_professional_review"] and not result["engineering_accuracy_verified"]
    assert result["results"]
    bad=dict(EXAMPLES[kind]);bad.pop(next(iter(bad)))
    with pytest.raises(ValueError):calculate_command("/calc physics "+kind+" "+json.dumps(bad))
    bad=dict(EXAMPLES[kind]);bad[next(iter(bad))]=True
    with pytest.raises(ValueError):calculate_command("/calc physics "+kind+" "+json.dumps(bad))

def test_truss_symmetric_equilibrium():
    r=MODELS["linear_truss"](**EXAMPLES["linear_truss"])["results"]
    assert r["left_vertical_reaction_N"]==r["right_vertical_reaction_N"]==30000
    assert r["bottom_member_force_N"]==22500
    assert r["apex_vertical_displacement_m"]<0

def test_no_extra_or_duplicate_fields():
    with pytest.raises(ValueError):calculate_command('/calc physics ideal_euler_buckling {"length_m":3,"length_m":4,"E_Pa":200000000000,"I_m4":0.00001}')
    with pytest.raises(ValueError):calculate_command('/calc physics ideal_euler_buckling {"length_m":NaN,"E_Pa":200000000000,"I_m4":0.00001}')
