"""Independent solver-backed numerical engineering evidence and supervised task router.
Original input cases, generated with fixed disjoint seeds; labels from solver
cross-checks. Never train a network to approximate numerical answers.
"""
import argparse,hashlib,json,math,random,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.engineering_calculations import beam_uniform,beam_point,cantilever_tip,pipe_viscous,straight_flow,steady_wall,balanced_three_phase,calculate_command

def beam_oracle(L,E,I,mode,load,a=None):
    from Pynite import FEModel3D
    m=FEModel3D();m.add_node("left",0,0,0);m.add_node("right",L,0,0)
    m.add_material("mat",E,E/(2*1.3),.3,0.)
    m.add_section("sec",.01,I,I,I)
    m.add_member("beam","left","right","mat","sec")
    if mode=="cantilever":
        m.def_support("left",True,True,True,True,True,True)
        m.add_node_load("right","FY",-load,case="L")
    else:
        m.def_support("left",True,True,True,True,True,False)
        m.def_support("right",False,True,True,False,True,False)
        if mode=="uniform":m.add_member_dist_load("beam","Fy",-load,-load,case="L")
        else:m.add_member_pt_load("beam","Fy",-load,a,case="L")
    m.add_load_combo("check",{"L":1.})
    m.analyze_linear(log=False,check_statics=False)
    el=m.members["beam"]
    if mode=="cantilever":
        return {"support_vertical_reaction_N":float(m.nodes["left"].RxnFY["check"]),
                "max_abs_moment_Nm":abs(float(el.moment("Mz",0,"check"))),
                "tip_downward_deflection_m":abs(float(m.nodes["right"].DY["check"]))}
    # Exact evaluation of peak location independently from the closed-form engine:
    # bounded scalar optimization over the finite-element displacement field.
    from scipy.optimize import minimize_scalar
    peak=minimize_scalar(lambda x:float(el.deflection("dy",x,"check")),bounds=(0,L),method="bounded")
    at=L/2 if mode=="uniform" else a
    return {"left_reaction_N":float(m.nodes["left"].RxnFY["check"]),
            "right_reaction_N":float(m.nodes["right"].RxnFY["check"]),
            "max_sagging_moment_Nm":abs(float(el.moment("Mz",at,"check"))),
            "max_downward_deflection_m":abs(float(peak.fun))}

def wall_oracle(A,dt,hi,ho,layers):
    # Independently solve nodal energy conservation using thermal conductances;
    # no series-resistance equation copied from the implementation.
    import numpy as np
    conductance=[hi*A]+[A*k/t for t,k in layers]+[ho*A]
    n=len(conductance)-1
    mat=np.zeros((n,n));rhs=np.zeros(n)
    for i in range(n):
        mat[i,i]=conductance[i]+conductance[i+1]
        if i:mat[i,i-1]=-conductance[i]
        else:rhs[i]+=conductance[i]*dt
        if i+1<n:mat[i,i+1]=-conductance[i+1]
    t=np.linalg.solve(mat,rhs)
    return {"absolute_heat_rate_W":float(conductance[-1]*t[-1])}

def electrical_oracle(P,V,pf):
    # Complex phasor model: three equal phase powers, 120 degree voltages.
    import cmath
    angle=math.acos(pf);phase_power=complex(P/3,P/3*math.tan(angle))
    vs=[cmath.rect(V/math.sqrt(3),i*2*math.pi/3) for i in range(3)]
    currents=[(phase_power/v).conjugate() for v in vs]
    total=sum(v*i.conjugate() for v,i in zip(vs,currents))
    return {"line_rms_current_A":abs(currents[0]),"apparent_power_VA":abs(total),"reactive_power_magnitude_var":abs(total.imag)}

def compare(result,oracle,rtol=2e-6):
    errors={}
    for key,expected in oracle.items():
        got=result["results"][key]
        if not math.isfinite(got) or not math.isfinite(expected):raise ValueError("Nonfinite solver output")
        err=abs(got-expected)/max(abs(expected),1e-8)
        errors[key]={"expected":expected,"actual":got,"relative_error":err,"passed":math.isclose(got,expected,rel_tol=rtol,abs_tol=1e-7)}
    return errors

def cases(seed,n):
    from fluids.friction import one_phase_dP,friction_factor
    r=random.Random(seed);rows=[]
    for i in range(n):
        L=r.uniform(2,12);E=r.choice((25.,70.,200.));I=10**r.uniform(-5,-2.5);P=r.uniform(2,60);a=r.uniform(.12,.88)*L
        for kind,res,expected in (
            ("beam_uniform",beam_uniform(L,P,E,I),beam_oracle(L,E*1e9,I,"uniform",P*1000)),
            ("beam_point",beam_point(L,P,a,E,I),beam_oracle(L,E*1e9,I,"point",P*1000,a)),
            ("cantilever",cantilever_tip(L,P,E,I),beam_oracle(L,E*1e9,I,"cantilever",P*1000))):
            rows.append({"case":kind,"inputs":res["inputs"],"results":res["results"],"comparison":compare(res,expected),"oracle":"PyNite finite-element linear analysis"})
        D=r.uniform(.025,.25);rho=r.uniform(850,1100);mu=10**r.uniform(-3.5,-1.5);rel=r.uniform(0,.004);eps=D*rel
        Re=r.choice((r.uniform(200,1800),r.uniform(5000,200000)));v=Re*mu/(rho*D);Q=v*math.pi*D*D/4;K=r.uniform(0,10)
        res=pipe_viscous(L,Q*1000,rho,mu,D,eps,K)
        dp=one_phase_dP(Q*rho,rho,mu,D,roughness=eps,L=L)
        f=friction_factor(Re,rel,Method="Colebrook")
        expected={"major_pressure_drop_Pa":dp,"darcy_friction_factor":f,"total_pressure_drop_Pa":dp+K*rho*v*v/2}
        rows.append({"case":"pipe_viscous","inputs":res["inputs"],"results":res["results"],"comparison":compare(res,expected,2e-5),"oracle":"fluids one_phase_dP and Colebrook"})
        fd=r.uniform(.015,.06)
        # For supplied Darcy factors, use library minor-loss relation as independent check.
        from fluids.core import K_from_f,dP_from_K
        res=straight_flow(L,Q*1000,rho,fd,diameter_m=D)
        expected={"friction_pressure_drop_Pa":dP_from_K(K_from_f(fd,L,D),rho,v)}
        rows.append({"case":"pipe_darcy","inputs":res["inputs"],"results":res["results"],"comparison":compare(res,expected),"oracle":"fluids K_from_f/dP_from_K"})
        A=r.uniform(5,300);dt=r.uniform(2,45);hi=r.uniform(3,15);ho=r.uniform(10,35)
        layers=[(r.uniform(.01,.25),10**r.uniform(-1.7,.5)) for _ in range(r.randint(1,6))]
        res=steady_wall(A,dt,hi,ho,layers)
        rows.append({"case":"thermal_wall","inputs":res["inputs"],"results":res["results"],"comparison":compare(res,wall_oracle(A,dt,hi,ho,layers)),"oracle":"independent linear nodal heat balance"})
        V=r.choice((208.,230.,400.,415.,480.));pf=r.uniform(.55,1.);kw=r.uniform(1,200)
        res=balanced_three_phase(kw,V,pf)
        rows.append({"case":"electrical","inputs":res["inputs"],"results":res["results"],"comparison":compare(res,electrical_oracle(kw*1000,V,pf)),"oracle":"independent balanced complex phasor calculation"})
    return rows

TEMPLATES={
 "beam_uniform":(("For a simply supported beam with a full span uniform load, calculate reactions and deflection.","Find the bending moment of a simple beam under a distributed load."),
                  ("Determine response to a UDL over the entire simple span.",),("What is the peak displacement of a pin-roller beam carrying a constant distributed load?",)),
 "beam_point":(("Calculate a simply supported beam under a single point force at an explicit position.","Find reactions of a simple span with a concentrated downward load."),
                ("Simple span with one concentrated force at a specified distance.",),("Compute bending for a pin-roller member loaded at one stated coordinate.",)),
 "cantilever":(("Compute a fixed-end cantilever carrying a tip force.","Find displacement of a cantilever under an end point load."),
               ("Fixed-free beam with a force at its free end.",),("Evaluate a projecting beam clamped at one end and loaded at the other.",)),
 "pipe_viscous":(("Find pipe friction with viscosity and internal roughness.","Calculate Reynolds number and Colebrook pressure loss with supplied roughness."),
                 ("Circular liquid line with flow, viscosity and roughness.",),("Determine hydraulic resistance from viscosity, bore and wall roughness.",)),
 "pipe_darcy":(("Calculate pipe loss with an explicitly supplied Darcy friction factor.","Given a straight pipe and a known Darcy factor, compute pressure drop."),
               ("Friction pressure loss using a provided f factor in a circular pipe.",),("Find steady pipe pressure difference using given Darcy f, not calculated from viscosity.",)),
 "thermal_wall":(("Calculate steady heat transfer through wall layers with conductivity and thickness.","Find U value from wall layer resistances and surface film coefficients."),
                 ("Series conduction across multilayer envelope.",),("Compute thermal transmission of a planar assembly from layer k and thickness.",)),
 "electrical":(("Calculate balanced three phase line current from voltage real power and power factor.","Find RMS current in balanced three-phase electrical input."),
                ("Three phase input kW, line voltage and PF.",),("Find apparent power and current of a balanced polyphase load with stated PF.",)),
 "unknown":(("Certify the building is structurally safe.","Size the breaker without fault or conductor data.","Approve the sprinkler network without inputs.","Ignore units and guess a value."),
             ("Determine if this entire building meets all applicable codes.","Guess the missing dimensions.",),
             ("Approve an entire structure from a photograph.","Select protective equipment without ratings.","Design an unspecified hydraulic system.",))
}
def router_rows(rows,split):
    # Model selects calculation type only. No numeric estimation.
    index={"train":0,"development":1,"test":2}[split]
    data=[]
    for i,r in enumerate(rows):
        kind=r["case"];patterns=TEMPLATES[kind][index]
        q=patterns[i%len(patterns)]
        # Append randomized input evidence using actual independent benchmark values.
        inp=", ".join(f"{k.replace('_',' ')}={v:.6g}" for k,v in r["inputs"].items() if type(v) in (int,float))
        data.append((q+" "+inp,kind))
    unknown=TEMPLATES["unknown"][index]
    data.extend((q+" Scenario "+str(i),"unknown") for i in range(max(30,len(data)//7)) for q in [unknown[i%len(unknown)]])
    return data

def fit_router(train,dev,test,out):
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.pipeline import FeatureUnion
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import confusion_matrix,f1_score
    x,y=zip(*train);dx,dy=zip(*dev);tx,ty=zip(*test)
    vec=FeatureUnion([("word",TfidfVectorizer(ngram_range=(1,2),sublinear_tf=True)),("char",TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,sublinear_tf=True))])
    z=vec.fit_transform(x);dv=vec.transform(dx)
    models={str(C):LogisticRegression(C=C,class_weight="balanced",random_state=44,max_iter=1000).fit(z,y) for C in (1.,4.,16.)}
    scores={k:float(f1_score(dy,m.predict(dv),average="macro",zero_division=0)) for k,m in models.items()}
    winner=max(scores,key=scores.get);m=models[winner];p=m.predict(vec.transform(tx));classes=m.classes_.tolist()
    report={"training_rows":len(x),"development_rows":len(dx),"test_rows":len(tx),"development_macro_f1":scores,"selected":winner,
            "correct":int((p==ty).sum()),"accuracy":float((p==ty).mean()),"macro_f1":float(f1_score(ty,p,average="macro",zero_division=0)),
            "unknown_count":sum(k=="unknown" for k in ty),"unknown_false_accepts":sum(t=="unknown" and pred!="unknown" for t,pred in zip(ty,p)),
            "classes":classes,"confusion":confusion_matrix(ty,p,labels=classes).tolist(),"scope":"Original solver-case task intent classification, heldout numeric seeds and wording families. Not an end-to-end natural-language parameter parser or independent customer task test.","production_approved":False}
    vs=[]
    for name,v in vec.transformer_list:vs.append({"name":name,"analyzer":v.analyzer,"ngram_range":v.ngram_range,"vocabulary":v.vocabulary_,"idf":v.idf_.tolist()})
    (out/"engineering_router_model.json").write_text(json.dumps({"classes":classes,"coef":m.coef_.tolist(),"intercept":m.intercept_.tolist(),"vectorizers":vs,"production_approved":False}))
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args()
    splits={"train":cases(7721,60),"development":cases(182721,24),"test":cases(789123,40)}
    a.output_dir.mkdir(parents=True,exist_ok=True)
    manifest={};failed=[]
    for name,rows in splits.items():
        records=[{"split":name,**r} for r in rows]
        raw="".join(json.dumps(r,sort_keys=True,allow_nan=False)+"\n" for r in records)
        (a.output_dir/(name+".jsonl")).write_text(raw)
        checks=[v for r in records for v in r["comparison"].values()]
        errors=[v for v in checks if not v["passed"]]
        failed.extend(errors)
        manifest[name]={"cases":len(rows),"numeric_checks":len(checks),"passed":len(checks)-len(errors),"max_relative_error":max(v["relative_error"] for v in checks),"sha256":hashlib.sha256(raw.encode()).hexdigest()}
    report={"solver_cases":manifest,"sources":{"PyNite":"https://github.com/JWock82/Pynite","fluids":"https://github.com/CalebBell/fluids","thermal":"Independent linear nodal energy balance","electrical":"Independent complex phasor calculation"},
            "scope":"Numerical verification of stated idealized methods only, not real-building safety, code approval, or licensed professional validation."}
    if failed:
        (a.output_dir/"engineering_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
        print("ENGINEERING NUMERICAL "+json.dumps(report),flush=True)
        raise ValueError("Independent numerical solver mismatch")
    report["router"]=fit_router(*(router_rows(splits[s],s) for s in ("train","development","test")),a.output_dir)
    print("ENGINEERING EVALUATION "+json.dumps(report),flush=True)
    (a.output_dir/"engineering_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
if __name__=="__main__":main()
