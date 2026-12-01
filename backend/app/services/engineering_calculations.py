"""Deterministic, explicit-input concept engineering computations, not design certification."""
import json
from hashlib import sha256
from math import pi, isfinite
import re

NUM = r"(\d{1,9}(?:\.\d{1,12})?)"
DIM = NUM + r"\s*(mm|cm|m|ft|in)"
LENGTH = {"mm":.001,"cm":.01,"m":1.,"ft":.3048,"in":.0254}
GRAVITY = 9.80665
BEAM_REFERENCE = "https://engineering.purdue.edu/~frosch/ftp/Talbott/11%20-%20References/files/ASCE%20Structures%20Congress%202004/PDFs/st04-3909.pdf"
FLUID_REFERENCE = "https://www.energy.gov/ehss/articles/doe-hdbk-10123-92"


def bounded(value, low, high, name):
    if type(value) not in (float,int) or not isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} outside supported calculation bounds")
    return float(value)


def length(value, unit):
    return float(value)*LENGTH[unit.lower()]


def beam_uniform(span_m, load_kn_m, modulus_gpa, inertia_m4):
    L=bounded(span_m,.1,1000,"span")
    w=bounded(load_kn_m,0,1e5,"uniform load")*1000
    E=bounded(modulus_gpa,.001,1000,"elastic modulus")*1e9
    I=bounded(inertia_m4,1e-12,1000,"second moment of area")
    reaction=w*L/2
    return {
        "method":"simply_supported_uniform_load_v1",
        "inputs":{"span_m":L,"uniform_load_N_per_m":w,"elastic_modulus_Pa":E,"second_moment_m4":I},
        "results":{"left_reaction_N":reaction,"right_reaction_N":reaction,"max_abs_shear_N":reaction,
                   "max_sagging_moment_Nm":w*L**2/8,"max_downward_deflection_m":5*w*L**4/(384*E*I)},
        "formulas":{"reaction":"w L / 2","moment":"w L^2 / 8","deflection":"5 w L^4 / (384 E I)"},
        "reference":BEAM_REFERENCE,
        "limitations":"Single simply supported, prismatic, linearly elastic Euler-Bernoulli beam; uniform downward load over entire span; no shear deformation, dynamic effects, stability, strength, load combinations, section selection or code review. Supplied load must include all intended components. Large deflections invalidate small-deflection assumptions."
    }


def straight_flow(length_m,flow_l_s,density_kg_m3,darcy,*,diameter_m=None,width_m=None,height_m=None):
    L=bounded(length_m,.001,100000,"straight length")
    Q=bounded(flow_l_s,0,100000,"volumetric flow")/1000
    rho=bounded(density_kg_m3,.001,30000,"density")
    f=bounded(darcy,.00001,1,"Darcy friction factor")
    if diameter_m is not None and width_m is None and height_m is None:
        D=bounded(diameter_m,.001,100,"internal diameter")
        A=pi*D*D/4
        profile={"inside_diameter_m":D}
    elif diameter_m is None and width_m is not None and height_m is not None:
        B=bounded(width_m,.001,100,"internal width")
        H=bounded(height_m,.001,100,"internal height")
        A=B*H;D=2*B*H/(B+H)
        profile={"inside_width_m":B,"inside_height_m":H}
    else:
        raise ValueError("Specify exactly one internal cross-section")
    v=Q/A
    loss=f*(L/D)*rho*v*v/2
    return {
        "method":"straight_full_section_darcy_weisbach_v1",
        "inputs":{"length_m":L,"flow_m3_per_s":Q,"density_kg_per_m3":rho,"darcy_friction_factor":f,**profile},
        "results":{"internal_area_m2":A,"hydraulic_diameter_m":D,"mean_velocity_m_per_s":v,
                   "friction_pressure_drop_Pa":loss,"friction_head_m_of_fluid":loss/(rho*GRAVITY)},
        "formulas":{"velocity":"Q / A","hydraulic_diameter":"4 A / wetted perimeter","pressure_drop":"f (L / Dh) rho v^2 / 2"},
        "reference":FLUID_REFERENCE,
        "limitations":"Straight constant-section fully filled passage, steady constant-density flow, supplied Darcy (not Fanning) friction factor. No fittings, elevation, compressibility, open-channel flow, pump/fan sizing, noise, temperature, system balancing or code approval. Hydraulic diameter approximation for noncircular ducts; user must verify applicability and friction factor."
    }


def calculate_command(command):
    if not isinstance(command,str) or len(command)>1000:
        raise ValueError("Enter one explicit calculation with units")
    command=command.strip()
    m=re.fullmatch(r"/calc beam span "+DIM+r" udl "+NUM+r"\s*kN/m E "+NUM+r"\s*GPa I "+NUM+r"\s*m4",command,re.I)
    if m:
        result=beam_uniform(length(m[1],m[2]),float(m[3]),float(m[4]),float(m[5]))
    else:
        m=re.fullmatch(r"/calc pipe length "+DIM+r" inside diameter "+DIM+r" flow "+NUM+r"\s*L/s density "+NUM+r"\s*kg/m3 darcy "+NUM,command,re.I)
        if m:
            result=straight_flow(length(m[1],m[2]),float(m[5]),float(m[6]),float(m[7]),diameter_m=length(m[3],m[4]))
        else:
            m=re.fullmatch(r"/calc duct length "+DIM+r" inside width "+DIM+r" height "+DIM+r" flow "+NUM+r"\s*L/s density "+NUM+r"\s*kg/m3 darcy "+NUM,command,re.I)
            if not m:
                raise ValueError("Specify all measurements, units, and required assumptions using a supported /calc command")
            result=straight_flow(length(m[1],m[2]),float(m[7]),float(m[8]),float(m[9]),width_m=length(m[3],m[4]),height_m=length(m[5],m[6]))
    result.update(engineering_accuracy_verified=False,requires_professional_review=True,
                  input_provenance="user_supplied_not_independently_verified",code_compliance_determined=False)
    canonical=json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False)
    digest=sha256(canonical.encode()).hexdigest()
    answer=("CONCEPT ENGINEERING CALCULATION — PROFESSIONAL REVIEW REQUIRED\n"
            "No drawing or physical condition has been independently verified.\n"
            "Calculation SHA-256: "+digest+"\n\n"+json.dumps(result,indent=2,allow_nan=False))
    return answer,digest,result
