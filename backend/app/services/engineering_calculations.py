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



def beam_point(span_m, load_kn, location_m, modulus_gpa, inertia_m4):
    """Single downward point load on a simply supported prismatic member."""
    from math import sqrt
    L=bounded(span_m,.1,1000,"span")
    P=bounded(load_kn,0,1e7,"point load")*1000
    a=bounded(location_m,0,L,"load location from left support")
    E=bounded(modulus_gpa,.001,1000,"elastic modulus")*1e9
    I=bounded(inertia_m4,1e-12,1000,"second moment of area")
    b=L-a
    if a==0 or b==0:
        xm=0.;delta=0.
    elif a>=b:
        xm=sqrt((L*L-b*b)/3)
        delta=P*b*xm*(L*L-b*b-xm*xm)/(6*L*E*I)
    else:
        z=sqrt((L*L-a*a)/3)
        xm=L-z
        delta=P*a*z*(L*L-a*a-z*z)/(6*L*E*I)
    left=P*b/L;right=P*a/L
    return {"method":"simply_supported_single_point_load_v1",
            "inputs":{"span_m":L,"point_load_N":P,"distance_from_left_m":a,"elastic_modulus_Pa":E,"second_moment_m4":I},
            "results":{"left_reaction_N":left,"right_reaction_N":right,"max_abs_shear_N":max(left,right) if 0<a<L else 0.,
                       "max_sagging_moment_Nm":P*a*b/L,"max_downward_deflection_m":delta,"max_deflection_location_m":xm if P else None},
            "formulas":{"left_reaction":"P b / L","right_reaction":"P a / L","max_moment":"P a b / L","deflection":"Piecewise Euler-Bernoulli point-load deflection; stationary point of the appropriate segment"},
            "reference":"https://pynite.readthedocs.io/en/latest/quickstart.html",
            "limitations":"Single ideal simple-span prismatic linear-elastic beam; point load only; no self weight unless supplied, shear deformation, instability, local stress, load combinations, strength, code or member sizing. Small deflection assumption."}

def cantilever_tip(span_m,load_kn,modulus_gpa,inertia_m4):
    L=bounded(span_m,.1,1000,"span");P=bounded(load_kn,0,1e7,"tip load")*1000
    E=bounded(modulus_gpa,.001,1000,"elastic modulus")*1e9
    I=bounded(inertia_m4,1e-12,1000,"second moment of area")
    return {"method":"fixed_cantilever_tip_load_v1","inputs":{"span_m":L,"tip_load_N":P,"elastic_modulus_Pa":E,"second_moment_m4":I},
            "results":{"support_vertical_reaction_N":P,"max_abs_shear_N":P,"max_abs_moment_Nm":P*L,"tip_downward_deflection_m":P*L**3/(3*E*I)},
            "formulas":{"moment":"P L","deflection":"P L^3 / (3 E I)"},
            "reference":"https://pynite.readthedocs.io/en/latest/quickstart.html",
            "limitations":"Ideal fixed support, single prismatic linearly elastic cantilever with downward tip load; no support flexibility, shear deformation, self-weight, buckling, strength, fatigue, load combinations or construction approval."}

def pipe_viscous(length_m,flow_l_s,density_kg_m3,viscosity_pa_s,diameter_m,roughness_m,minor_k=0.):
    from math import log10,sqrt
    L=bounded(length_m,.001,100000,"straight length")
    Q=bounded(flow_l_s,0,100000,"flow")/1000
    rho=bounded(density_kg_m3,.001,30000,"density")
    mu=bounded(viscosity_pa_s,1e-8,1000,"dynamic viscosity")
    D=bounded(diameter_m,.001,100,"inside diameter")
    eps=bounded(roughness_m,0,.05*D,"absolute roughness")
    K=bounded(minor_k,0,1e5,"sum of independently supplied minor-loss coefficients")
    A=pi*D**2/4;v=Q/A;Re=rho*v*D/mu
    if Re==0:
        f=None;regime="no_flow";loss=0.
    elif Re<2300:
        f=64/Re;regime="laminar";loss=f*L/D*rho*v*v/2
    elif Re<4000:
        raise ValueError("Transitional Reynolds regime: no reliable friction model selected")
    else:
        # Solve monotone Colebrook equation in 1/sqrt(f), no empirical material guess.
        rel=eps/D;low=.01;high=100.
        for _ in range(90):
            mid=(low+high)/2;residual=mid+2*log10(rel/3.7+2.51*mid/Re)
            if residual>0:high=mid
            else:low=mid
        f=1/((low+high)/2)**2;regime="turbulent";loss=f*L/D*rho*v*v/2
    minor=K*rho*v*v/2
    return {"method":"circular_pipe_viscous_friction_v1","inputs":{"length_m":L,"flow_m3_per_s":Q,"density_kg_per_m3":rho,
                "dynamic_viscosity_Pa_s":mu,"inside_diameter_m":D,"absolute_roughness_m":eps,"sum_minor_K":K},
            "results":{"reynolds_number":Re,"flow_regime":regime,"darcy_friction_factor":f,"mean_velocity_m_per_s":v,
                       "major_pressure_drop_Pa":loss,"minor_pressure_drop_Pa":minor,"total_pressure_drop_Pa":loss+minor},
            "formulas":{"laminar":"f=64/Re","turbulent":"1/sqrt(f)=-2 log10(e/(3.7D)+2.51/(Re sqrt(f)))","pressure_drop":"(f L/D + sum K) rho v^2/2"},
            "reference":"https://fluids.readthedocs.io/fluids.friction.html",
            "limitations":"Steady fully developed single-phase incompressible flow in straight circular pipe. Minor K explicitly supplied and assumed applicable. No transition model, gravity/elevation, cavitation, pump selection, networks, fire design or code certification."}

def steady_wall(area_m2,delta_k,inside_h,outside_h,layers):
    A=bounded(area_m2,.001,1e7,"heat transfer area")
    dt=bounded(delta_k,0,200,"absolute temperature difference")
    hi=bounded(inside_h,.01,1e4,"inside film coefficient")
    ho=bounded(outside_h,.01,1e4,"outside film coefficient")
    if not isinstance(layers,list) or not 1<=len(layers)<=12:raise ValueError("Provide one to twelve explicit material layers")
    parsed=[]
    for layer in layers:
        if not isinstance(layer,(tuple,list)) or len(layer)!=2:raise ValueError("Each layer needs thickness and conductivity")
        t=bounded(layer[0],.0001,10,"layer thickness")
        k=bounded(layer[1],.0001,10000,"thermal conductivity")
        parsed.append({"thickness_m":t,"conductivity_W_per_mK":k})
    R=1/hi+sum(x["thickness_m"]/x["conductivity_W_per_mK"] for x in parsed)+1/ho
    return {"method":"steady_1d_series_wall_v1","inputs":{"area_m2":A,"temperature_difference_K":dt,"inside_h_W_per_m2K":hi,"outside_h_W_per_m2K":ho,"layers":parsed},
            "results":{"area_resistance_m2K_per_W":R,"u_value_W_per_m2K":1/R,"absolute_heat_rate_W":A*dt/R},
            "formulas":{"resistance":"1/hi + sum(t/k) + 1/ho","heat_rate":"A deltaT / R"},
            "reference":"https://energyplus.net/documentation",
            "limitations":"Steady one-dimensional conduction and supplied surface films, homogeneous planar layers in series. No thermal bridges, solar, moisture, infiltration, dynamic storage, cooling equipment sizing, assembly fire rating or code decision."}

def balanced_three_phase(real_power_kw,line_voltage_v,power_factor):
    from math import sqrt,acos
    P=bounded(real_power_kw,0,1e6,"electrical input real power")*1000
    V=bounded(line_voltage_v,1,1e6,"line-to-line RMS voltage")
    pf=bounded(power_factor,.01,1,"power factor magnitude")
    S=P/pf
    return {"method":"balanced_three_phase_sinusoidal_v1","inputs":{"input_real_power_W":P,"line_to_line_rms_voltage_V":V,"power_factor_magnitude":pf},
            "results":{"line_rms_current_A":S/(sqrt(3)*V),"apparent_power_VA":S,"reactive_power_magnitude_var":sqrt(max(0,S*S-P*P))},
            "formulas":{"current":"P/(sqrt(3) V_line PF)","apparent_power":"P/PF"},
            "reference":"https://www.energy.gov/ehss/articles/doe-hdbk-10112-92",
            "limitations":"Balanced sinusoidal three-phase load; electrical input power (not shaft output), power factor magnitude supplied. No conductor or breaker sizing, protection, motor starting, harmonics, short circuit, voltage drop, grounding, shock or electrical code assessment."}

def extra_command(command):
    m=re.fullmatch(r"/calc beam point span "+DIM+r" load "+NUM+r"\s*kN at "+DIM+r" E "+NUM+r"\s*GPa I "+NUM+r"\s*m4",command,re.I)
    if m:return beam_point(length(m[1],m[2]),float(m[3]),length(m[4],m[5]),float(m[6]),float(m[7]))
    m=re.fullmatch(r"/calc cantilever span "+DIM+r" tip load "+NUM+r"\s*kN E "+NUM+r"\s*GPa I "+NUM+r"\s*m4",command,re.I)
    if m:return cantilever_tip(length(m[1],m[2]),float(m[3]),float(m[4]),float(m[5]))
    m=re.fullmatch(r"/calc pipe length "+DIM+r" inside diameter "+DIM+r" flow "+NUM+r"\s*L/s density "+NUM+r"\s*kg/m3 viscosity "+NUM+r"\s*Pa s roughness "+DIM+r" minor K "+NUM,command,re.I)
    if m:return pipe_viscous(length(m[1],m[2]),float(m[5]),float(m[6]),float(m[7]),length(m[3],m[4]),length(m[8],m[9]),float(m[10]))
    m=re.fullmatch(r"/calc wall area "+NUM+r"\s*m2 delta "+NUM+r"\s*K hi "+NUM+r"\s*W/m2K ho "+NUM+r"\s*W/m2K; (.+)",command,re.I)
    if m:
        layers=[]
        for clause in m[5].split(";"):
            layer=re.fullmatch(r"layer "+DIM+r" k "+NUM+r"\s*W/mK",clause.strip(),re.I)
            if not layer:raise ValueError("Specify each wall layer thickness and conductivity")
            layers.append((length(layer[1],layer[2]),float(layer[3])))
        return steady_wall(float(m[1]),float(m[2]),float(m[3]),float(m[4]),layers)
    m=re.fullmatch(r"/calc three phase input "+NUM+r"\s*kW voltage "+NUM+r"\s*V pf "+NUM,command,re.I)
    if m:return balanced_three_phase(float(m[1]),float(m[2]),float(m[3]))
    # Strict JSON with exact field names, no guessing or model-selected routing.
    if command.startswith("/calc physics "):
        from app.services.engineering_physics_runtime import MODELS
        import inspect
        name, sep, payload = command[len("/calc physics "):].partition(" ")
        if not sep or name not in MODELS:
            raise ValueError("Unsupported explicit physics model")
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise ValueError("Duplicate physics input key")
                result[key]=value
            return result
        def invalid(_):raise ValueError("Nonfinite physics input")
        try:
            inputs=json.loads(payload,object_pairs_hook=unique,parse_constant=invalid)
        except (TypeError,ValueError) as exc:
            raise ValueError("Expected an explicit JSON physics input object") from exc
        model=MODELS[name]
        if not isinstance(inputs,dict) or set(inputs)!=set(inspect.signature(model).parameters):
            raise ValueError("Provide exactly the named SI input fields for the requested physics model")
        return model(**inputs)
    raise ValueError("Specify all measurements, units, and required assumptions using a supported /calc command")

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
                result=extra_command(command)
            else:
                result=straight_flow(length(m[1],m[2]),float(m[7]),float(m[8]),float(m[9]),width_m=length(m[3],m[4]),height_m=length(m[5],m[6]))
    result.update(engineering_accuracy_verified=False,requires_professional_review=True,
                  input_provenance="user_supplied_not_independently_verified",code_compliance_determined=False)
    canonical=json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False)
    digest=sha256(canonical.encode()).hexdigest()
    answer=("CONCEPT ENGINEERING CALCULATION — PROFESSIONAL REVIEW REQUIRED\n"
            "No drawing or physical condition has been independently verified.\n"
            "Calculation SHA-256: "+digest+"\n\n"+json.dumps(result,indent=2,allow_nan=False))
    return answer,digest,result
