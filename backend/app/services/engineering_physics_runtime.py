"""Bounded analytical engineering models exposed by explicit /calc commands.

These models compute idealized physics, never member capacity, code compliance,
equipment sizing or a site approval. Input names and SI units are explicit.
"""
import math

def check(v,low,high,key):
    if type(v) not in (float,int) or not math.isfinite(v) or not low<=v<=high:
        raise ValueError(f"{key} outside supported calculation domain")
    return float(v)

def triangular_truss(span_m,rise_m,apex_x_m,E_Pa,area_m2,load_horizontal_N,load_down_N):
    L=check(span_m,3,18,"span");H=check(rise_m,2,9,"rise");a=check(apex_x_m,.2*L,.8*L,"apex x")
    E=check(E_Pa,180e9,210e9,"modulus");A=check(area_m2,.001,.01,"area")
    F=check(load_horizontal_N,-10000,10000,"horizontal load");P=check(load_down_N,20000,150000,"downward load")
    l1=math.hypot(a,H);l2=math.hypot(L-a,H)
    rb=(P*a+F*H)/L;ra=P-rb
    n1=-ra*l1/H;n2=-rb*l2/H;n0=F-n1*a/l1
    ub=n0*L/(E*A)
    ux=(n1*l1*l1/(E*A)-n2*l2*l2/(E*A)-(a-L)*ub)/L
    uy=(n1*l1*l1/(E*A)-a*ux)/H
    return {"method":"ideal_triangular_truss_v1","inputs":{"span_m":L,"rise_m":H,"apex_x_m":a,"E_Pa":E,"area_m2":A,"load_horizontal_N":F,"load_down_N":P},
      "results":{"right_support_horizontal_displacement_m":ub,"apex_horizontal_displacement_m":ux,"apex_vertical_displacement_m":uy,"left_horizontal_reaction_N":-F,"left_vertical_reaction_N":ra,"right_vertical_reaction_N":rb,"bottom_member_force_N":n0,"left_diagonal_force_N":n1,"right_diagonal_force_N":n2},
      "formulas":{"reactions":"R_B=(P a+F H)/L; R_A=P-R_B","member_forces":"joint equilibrium; tension positive","displacements":"axial extension N l/(E A) and linear compatibility"},
      "reference":"https://opensees.berkeley.edu/wiki/index.php/Basic_Truss_Example","limitations":"Three straight pin-connected axial members of common E and A; left pin, right horizontal roller freedom, apex loading only. Ideal small-displacement elasticity; no buckling, connections, self-weight, uplift restraints or design approval. Bounded benchmark domain only."}

def euler_buckling(length_m,E_Pa,I_m4):
    L=check(length_m,1,10,"length");E=check(E_Pa,70e9,210e9,"modulus");I=check(I_m4,1e-7,8e-5,"second moment")
    return {"method":"ideal_pin_pin_euler_v1","inputs":{"length_m":L,"E_Pa":E,"I_m4":I},"results":{"ideal_critical_load_N":math.pi**2*E*I/L**2},
      "formulas":{"critical_load":"pi^2 E I/L^2"},"reference":"https://eng.libretexts.org/Under_Construction/Aerospace_Structures_%28Johnson%29/11%3A_Buckling_of_columns_and_plates",
      "limitations":"Perfect straight prismatic column, ideal pinned ends, linear elasticity and known bending axis. Not allowable load, design resistance, inelastic buckling or section selection."}

def consolidation(layer_thickness_m,cv_m2_s,time_s,drainage):
    H=check(layer_thickness_m,1,12,"layer thickness");cv=check(cv_m2_s,1e-8,1e-5,"cv");t=check(time_s,0,1e11,"elapsed time")
    if drainage!="both faces":raise ValueError("Only both-face drainage is supported")
    T=cv*t/(H/2)**2
    check(T,.04,.9,"dimensionless time factor")
    excess=sum(8/(math.pi**2*(2*k+1)**2)*math.exp(-(2*k+1)**2*math.pi**2*T/4) for k in range(60))
    return {"method":"ideal_double_drained_consolidation_v1","inputs":{"layer_thickness_m":H,"cv_m2_s":cv,"time_s":t,"drainage":drainage},
      "results":{"time_factor":T,"average_degree_of_consolidation":1-excess},"formulas":{"time_factor":"cv t/(H/2)^2","degree":"1 minus average normalized excess pore pressure from the 60-term diffusion series"},
      "reference":"https://www.cedd.gov.hk/filemanager/eng/content_89/PWDM_2023_e-version%20June%202023_p3_1_130_revised1.pdf",
      "limitations":"Homogeneous saturated layer, constant cv, uniform initial excess pressure, instantaneous loading and zero excess pressure at both boundaries. Only T=0.04–0.9. No actual settlement magnitude, bearing capacity, secondary compression or foundation approval."}

def moist_air(dry_bulb_C,RH_fraction,pressure_Pa):
    T=check(dry_bulb_C,5,45,"dry bulb");RH=check(RH_fraction,.2,.9,"relative humidity fraction");P=check(pressure_Pa,85000,105000,"absolute pressure")
    k=T+273.15
    ln=-5800.2206/k+1.3914993-.048640239*k+.000041764768*k*k-.000000014452093*k**3+6.5459673*math.log(k)
    pv=RH*math.exp(ln);W=.621945*pv/(P-pv);h=(1.006*T+W*(2501+1.86*T))*1000
    return {"method":"moist_air_state_v1","inputs":{"dry_bulb_C":T,"RH_fraction":RH,"pressure_Pa":P},
      "results":{"humidity_ratio_kg_per_kg_dry_air":W,"enthalpy_J_per_kg_dry_air":h,"water_vapor_partial_pressure_Pa":pv},
      "formulas":{"humidity_ratio":"0.621945 pv/(P-pv)","enthalpy":"1000(1.006T+W(2501+1.86T))"},
      "reference":"https://psychrometrics.github.io/psychrolib/api_docs.html","limitations":"Above-freezing moist air, RH 20–90%, temperature 5–45 C, pressure 85–105 kPa. No cooling coil design, condensate, ventilation, microbial or building code determination."}

def rlc_network(series_R_ohm,branch_R_ohm,parallel_R_ohm,L_H,C_F,frequency_Hz,source_V_rms):
    R1=check(series_R_ohm,5,500,"series resistance");R2=check(branch_R_ohm,5,500,"branch resistance");R3=check(parallel_R_ohm,5,500,"parallel resistance")
    L=check(L_H,.005,.5,"inductance");C=check(C_F,1e-6,200e-6,"capacitance");f=check(frequency_Hz,40,400,"frequency");V=check(source_V_rms,12,230,"source RMS voltage")
    w=2*math.pi*f;z1=complex(R1,w*L);z2=complex(R2,-1/(w*C));z3=complex(R3,0)
    zp=1/(1/z2+1/z3);i=V/(z1+zp);v=i*zp
    return {"method":"linear_series_parallel_rlc_v1","inputs":{"series_R_ohm":R1,"branch_R_ohm":R2,"parallel_R_ohm":R3,"L_H":L,"C_F":C,"frequency_Hz":f,"source_V_rms":V},
      "results":{"input_current_real_A":i.real,"input_current_imag_A":i.imag,"parallel_voltage_real_V":v.real,"parallel_voltage_imag_V":v.imag,"input_current_rms_A":abs(i),"parallel_voltage_rms_V":abs(v)},
      "formulas":{"topology":"(R1+jwL) in series with parallel(R2+1/jwC,R3)","current":"V/(Z1+Zp)","node_voltage":"I Zp"},"reference":"https://openstax.org/books/university-physics-volume-2/pages/15-3-rlc-series-circuits-with-ac","limitations":"Ideal steady sinusoidal RMS phasors, explicit fixed topology and component values, no installation or protective-device assessment, transients, harmonics, electrical safety or code approval."}

MODELS={"linear_truss":triangular_truss,"ideal_euler_buckling":euler_buckling,"ideal_soil_consolidation":consolidation,"moist_air_state":moist_air,"linear_rlc_network":rlc_network}
