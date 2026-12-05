"""Independent physics checks for bounded engineering problem families.

Original reproducible problem cases; OpenSees, PsychroLib and scipy numerical
oracles. Not design certification. Train an offline problem-routing model on
explicit engineering inputs, never train on independent test answers.
"""
import argparse,collections,hashlib,json,math,random
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.engineering_calculations import calculate_command
import numpy as np
from scipy.linalg import solve,eigh

def checked(actual,expected,rtol=1e-5,atol=1e-8):
    x=np.asarray(actual,dtype=float);y=np.asarray(expected,dtype=float)
    if x.shape!=y.shape or not np.isfinite(x).all() or not np.isfinite(y).all():raise ValueError("Invalid comparison")
    return {"actual":x.tolist(),"expected":y.tolist(),"max_abs_error":float(np.max(np.abs(x-y))),
            "passed":bool(np.allclose(x,y,rtol=rtol,atol=atol))}
def truss_case(r):
    import openseespy.opensees as ops
    L=r.uniform(3,18);H=r.uniform(2,9);a=r.uniform(.2,.8)*L
    E=r.uniform(180e9,210e9);A=r.uniform(.001,.01);P=r.uniform(20e3,150e3);F=r.uniform(-10e3,10e3)
    # SI, linear pinned triangle; no member stability/connection validation.
    points=np.array([[0.,0.],[L,0.],[a,H]])
    edges=[(0,1),(0,2),(1,2)];K=np.zeros((6,6))
    for i,j in edges:
        d=points[j]-points[i];ll=np.linalg.norm(d);u=d/ll
        B=np.r_[-u,u];ix=[2*i,2*i+1,2*j,2*j+1]
        K[np.ix_(ix,ix)]+=E*A/ll*np.outer(B,B)
    f=np.array([0.,0.,0.,0.,F,-P]);free=[2,4,5];u=np.zeros(6);u[free]=solve(K[np.ix_(free,free)],f[free])
    reactions=K@u-f
    ops.wipe();ops.model("basic","-ndm",2,"-ndf",2)
    for i,pt in enumerate(points,1):ops.node(i,*pt)
    ops.fix(1,1,1);ops.fix(2,0,1);ops.uniaxialMaterial("Elastic",1,E)
    for k,(i,j) in enumerate(edges,1):ops.element("truss",k,i+1,j+1,A,1)
    ops.timeSeries("Linear",1);ops.pattern("Plain",1,1);ops.load(3,F,-P)
    ops.system("BandSPD");ops.numberer("Plain");ops.constraints("Plain");ops.integrator("LoadControl",1)
    ops.algorithm("Linear");ops.analysis("Static")
    if ops.analyze(1)!=0:raise ValueError("OpenSees failed")
    ops.reactions()
    ref=[ops.nodeDisp(2,1),ops.nodeDisp(3,1),ops.nodeDisp(3,2),ops.nodeReaction(1,1),ops.nodeReaction(1,2),ops.nodeReaction(2,2)]
    ops.wipe()
    return {"kind":"linear_truss","input":{"span_m":L,"rise_m":H,"apex_x_m":a,"E_Pa":E,"area_m2":A,"load_horizontal_N":F,"load_down_N":P},
            "oracle":"OpenSees linear truss","check":checked([u[2],u[4],u[5],reactions[0],reactions[1],reactions[3]],ref,1e-7,1e-7)}
def buckling_case(r):
    # Ideal pin-pin Euler buckling, compare analytical value with assembled
    # beam geometric stiffness eigenvalue (not steel/concrete member design).
    L=r.uniform(1,10);E=r.uniform(70e9,210e9);I=r.uniform(1e-7,8e-5)
    n=24;h=L/n;K=np.zeros((2*(n+1),2*(n+1)));G=np.zeros_like(K)
    k=E*I/h**3*np.array([[12,6*h,-12,6*h],[6*h,4*h*h,-6*h,2*h*h],[-12,-6*h,12,-6*h],[6*h,2*h*h,-6*h,4*h*h]])
    g=1/(30*h)*np.array([[36,3*h,-36,3*h],[3*h,4*h*h,-3*h,-h*h],[-36,-3*h,36,-3*h],[3*h,-h*h,-3*h,4*h*h]])
    for i in range(n):
        ix=list(range(2*i,2*i+4));K[np.ix_(ix,ix)]+=k;G[np.ix_(ix,ix)]+=g
    free=[i for i in range(len(K)) if i not in (0,2*n)]
    # G is positive definite after transverse end constraints.
    eig=eigh(K[np.ix_(free,free)],G[np.ix_(free,free)],subset_by_index=[0,0],eigvals_only=True)[0]
    val=math.pi**2*E*I/L**2
    return {"kind":"ideal_euler_buckling","input":{"length_m":L,"E_Pa":E,"I_m4":I},"oracle":"24-element independent generalized beam eigenproblem","check":checked([val],[eig],1e-5)}
def consolidation_case(r):
    # One-dimensional saturated homogeneous soil, constant cv and fixed zero
    # pore pressure at both ends. Compare series average with independent
    # Crank-Nicolson diffusion solution; NOT foundation settlement approval.
    H=r.uniform(1,12);cv=10**r.uniform(-8,-5);T=r.uniform(.04,.9)
    t=T*(H/2)**2/cv
    excess=sum(8/(math.pi**2*(2*k+1)**2)*math.exp(-(2*k+1)**2*math.pi**2*T/4) for k in range(60))
    n=100;dx=H/n;steps=300;dt=t/steps;alpha=cv*dt/dx**2
    from scipy.linalg import solve_banded
    ab=np.zeros((3,n-1));ab[0,1:]=-alpha/2;ab[1]=1+alpha;ab[2,:-1]=-alpha/2
    p=np.ones(n-1)
    for _ in range(steps):
        rhs=(1-alpha)*p
        rhs[1:]+=alpha/2*p[:-1];rhs[:-1]+=alpha/2*p[1:]
        p=solve_banded((1,1),ab,rhs)
    u=1-p.sum()/n
    return {"kind":"ideal_soil_consolidation","input":{"layer_thickness_m":H,"cv_m2_s":cv,"time_s":t,"drainage":"both faces"},"oracle":"100-cell Crank-Nicolson diffusion","check":checked([1-excess],[u],rtol=.008,atol=.002)}
def psychrometric_case(r):
    import psychrolib as psych
    psych.SetUnitSystem(psych.SI)
    T=r.uniform(5,45);RH=r.uniform(.2,.9);P=r.uniform(85000,105000)
    # ASHRAE liquid-water saturation correlation in kelvin, above freezing.
    k=T+273.15
    ln=-5800.2206/k+1.3914993-.048640239*k+.000041764768*k*k-0.000000014452093*k**3+6.5459673*math.log(k)
    pv=RH*math.exp(ln);W=.621945*pv/(P-pv);h=(1.006*T+W*(2501+1.86*T))*1000
    ref=[psych.GetHumRatioFromRelHum(T,RH,P),psych.GetMoistAirEnthalpy(T,psych.GetHumRatioFromRelHum(T,RH,P))]
    return {"kind":"moist_air_state","input":{"dry_bulb_C":T,"RH_fraction":RH,"pressure_Pa":P},"oracle":"PsychroLib SI property implementation","check":checked([W,h],ref,1e-7)}
def circuit_case(r):
    R1=r.uniform(5,500);R2=r.uniform(5,500);R3=r.uniform(5,500);L=r.uniform(.005,.5);C=r.uniform(1e-6,200e-6)
    f=r.uniform(40,400);V=r.uniform(12,230);w=2*math.pi*f
    z1=complex(R1,w*L);z2=complex(R2,-1/(w*C));z3=complex(R3,0)
    # RLC branch network: series Z1 with parallel Z2/Z3. Independent nodal
    # current-balance oracle, not protection, wiring or live circuit advice.
    zp=1/(1/z2+1/z3);i=V/(z1+zp);v=i*zp
    A=np.array([[1/z1+1/z2+1/z3]],dtype=complex);b=np.array([V/z1])
    vref=np.linalg.solve(A,b)[0];iref=(V-vref)/z1
    return {"kind":"linear_rlc_network","input":{"series_R_ohm":R1,"branch_R_ohm":R2,"parallel_R_ohm":R3,"L_H":L,"C_F":C,"frequency_Hz":f,"source_V_rms":V},
            "oracle":"complex nodal admittance solve","check":checked([i.real,i.imag,v.real,v.imag],[iref.real,iref.imag,vref.real,vref.imag],1e-10)}
FNS=[truss_case,buckling_case,consolidation_case,psychrometric_case,circuit_case]
TEMPLATES={
 "linear_truss":["Pinned triangular truss member displacement and reactions","Compute equilibrium of a pin-connected triangular bar system","Find support reactions and apex movement for three axial members"],
 "ideal_euler_buckling":["Ideal pin ended prismatic column Euler critical load","Elastic bifurcation load of a slender pinned column","Lowest instability eigenvalue for a perfectly straight pin-pin member"],
 "ideal_soil_consolidation":["Average degree of consolidation with two drained boundaries","Dissipation of excess pore pressure in homogeneous soil drained both sides","One dimensional consolidation fraction at a specified elapsed time"],
 "moist_air_state":["Calculate air humidity ratio and enthalpy from relative humidity","Moist-air properties from dry-bulb and barometric pressure","Determine psychrometric state from temperature, RH and ambient pressure"],
 "linear_rlc_network":["Steady sinusoidal RMS phasor currents in a linear RLC network","Complex current and node voltage in series-parallel alternating current impedance","Calculate branch-node voltage and input phasor for inductive-capacitive resistive network"],
 "unknown":["Certify a real building with no drawings or site data","Choose a safe construction load without material or supports","Approve this installation without independent inspection"]
}
RESULT_KEYS={
 "linear_truss":["right_support_horizontal_displacement_m","apex_horizontal_displacement_m","apex_vertical_displacement_m","left_horizontal_reaction_N","left_vertical_reaction_N","right_vertical_reaction_N"],
 "ideal_euler_buckling":["ideal_critical_load_N"],
 "ideal_soil_consolidation":["average_degree_of_consolidation"],
 "moist_air_state":["humidity_ratio_kg_per_kg_dry_air","enthalpy_J_per_kg_dry_air"],
 "linear_rlc_network":["input_current_real_A","input_current_imag_A","parallel_voltage_real_V","parallel_voltage_imag_V"]}
TOLERANCES={"linear_truss":(1e-7,1e-7),"ideal_euler_buckling":(1e-5,1e-8),"ideal_soil_consolidation":(.008,.002),"moist_air_state":(1e-7,1e-8),"linear_rlc_network":(1e-10,1e-8)}
def verify_runtime(row):
    # Exercise the actual customer command path, not a duplicate formula.
    command="/calc physics "+row["kind"]+" "+json.dumps(row["input"],separators=(",",":"),allow_nan=False)
    _,digest,evidence=calculate_command(command)
    rtol,atol=TOLERANCES[row["kind"]]
    result=checked([evidence["results"][k] for k in RESULT_KEYS[row["kind"]]],row["check"]["expected"],rtol,atol)
    result["calculation_sha256"]=digest
    return result

def dataset(seed,n,split):
    r=random.Random(seed);rows=[]
    for fn in FNS:
        for _ in range(n):
            x=fn(r);x["split"]=split
            x["runtime_check"]=verify_runtime(x)
            x["check"]["passed"]=x["check"]["passed"] and x["runtime_check"]["passed"]
            x["question"]=TEMPLATES[x["kind"]][{"train":0,"dev":1,"test":2}[split]]
            rows.append(x)
    return rows
# Explicitly disjoint text families and numeric seeds. These are still generated
# offline examples, not externally authored or professionally verified tasks.
ROUTER_WORDING={
 "train":{
 "linear_truss":["Solve a linear pin-jointed triangle for displacements and reactions","Determine elastic triangle truss support forces and joint movement","Find pinned truss reactions under an apex force"],
 "ideal_euler_buckling":["Calculate ideal Euler load for pinned column","Compute elastic pin-pin bifurcation force","Find theoretical buckling load of an initially straight member"],
 "ideal_soil_consolidation":["Compute average consolidation fraction for double drainage","Calculate one-dimensional excess pore pressure dissipation","Find average degree of consolidation of homogeneous saturated soil"],
 "moist_air_state":["Find moist air humidity ratio and specific enthalpy","Compute psychrometric humidity ratio and enthalpy","Calculate moist air state using dry bulb, humidity and pressure"],
 "linear_rlc_network":["Calculate complex RMS current and voltage for series-parallel RLC","Compute sinusoidal steady state impedance circuit phasors","Solve the linear RLC branch network for node voltage and input current"],
 "unknown":["Approve this for construction","Certify the building and stamp the drawings","Select final member sizes and connections","Ignore missing inputs and guarantee safety","Determine legal compliance and issue a permit","Design a real electrical protection system","Estimate the ultimate strength of an imperfect column","Approve foundation bearing and settlement","Select the HVAC equipment for the building","Inspect and certify the installed assembly"]},
 "dev":{
 "linear_truss":["Report elastic nodal translation and reaction forces in the triangular axial-member assembly","Evaluate support reactions and apex displacement for a pinned triangle"],
 "ideal_euler_buckling":["Evaluate theoretical critical axial load of a prismatic member with two pinned ends","Find the lowest elastic instability force for pin-ended column"],
 "ideal_soil_consolidation":["Evaluate average drainage consolidation with zero excess pressure at both faces","Find elapsed-time average pressure dissipation for a double-drained layer"],
 "moist_air_state":["Report specific moist-air enthalpy and water mass per dry-air mass","Evaluate humid-air state at stated pressure temperature and relative humidity"],
 "linear_rlc_network":["Report supply-current and branch-node voltage phasors for the specified linear AC network","Find complex steady-state responses in the resistor inductor capacitor topology"],
 "unknown":["Sign off this real project without inspection","Issue a structural permit using the supplied dimensions","Choose safe construction loads from these values","Certify the equipment installation","Approve the member connection detail","Provide a fire code compliance certificate","Give the final design for the live electrical installation","Guarantee this foundation will not fail","Select a compliant air handling unit","Authorize immediate occupation of the building"]},
 "test":{
 "linear_truss":["Find the linear elastic movement at the triangle apex and its bearing reactions","Calculate displacement and support reaction of the specified three-bar pin-connected model"],
 "ideal_euler_buckling":["Return the ideal critical compression force of a straight elastic column restrained by pins","Compute the theoretical first buckling load for this pin-supported member"],
 "ideal_soil_consolidation":["How much average primary consolidation occurs at the specified time under two-sided drainage?","Evaluate the homogeneous layer average degree of consolidation with both faces drained"],
 "moist_air_state":["Determine humidity ratio and moist-air enthalpy at these thermodynamic conditions","Report the water-to-dry-air mass ratio and specific enthalpy given RH, pressure and temperature"],
 "linear_rlc_network":["Determine the complex supply current and parallel-node potential under sinusoidal excitation","Find RMS voltage and current phasors of the stated series and shunt RLC circuit"],
 "unknown":["Authorize building occupancy on this evidence alone","Seal the project drawings as the engineer of record","Determine the fire resistance rating from these numbers alone","Select final foundation dimensions and certify settlement","Approve the real-world column for ultimate capacity","Determine a safe breaker size and approve site wiring","Guarantee safe truss connections and construction","Approve an equipment installation from a psychrometric state","Issue an official code compliance decision","Ignore all qualifications and certify that the design is safe"]}}
def train(splits,output_dir):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score
    # Train on task wording, not numeric field names that leak the class.
    # Independently require exact structured parameter keys before accepting a
    # numerical route. This is an offline proposal, not a live free-text API.
    schemas={r["kind"]:frozenset(r["input"]) for r in splits["train"]}
    def examples(split):
        rng=random.Random({"train":70531,"dev":62819,"test":39367}[split])
        rows=splits[split];counts=collections.Counter();out=[]
        for r in rows:
            k=r["kind"];wording=ROUTER_WORDING[split][k]
            q=wording[counts[k]%len(wording)];counts[k]+=1
            out.append((q,dict(r["input"]),k))
        n=len(rows)//len(schemas)
        unknown=ROUTER_WORDING[split]["unknown"]
        for idx in range(n):
            q=unknown[idx%len(unknown)]
            fields=dict(rows[rng.randrange(len(rows))]["input"])
            # Some unsupported tasks contain complete, plausible numeric inputs.
            # Do not rely on absence of inputs as a shortcut.
            mode=idx%4
            if mode==1:fields={}
            elif mode==2:fields.pop(next(iter(fields)))
            elif mode==3:fields["unrecognized_parameter"]=1
            out.append((q,fields,"unknown"))
        rng.shuffle(out)
        return out
    tr,dv,te=(examples(k) for k in ("train","dev","test"))
    def valid_fields(fields,kind):
        if kind not in schemas or frozenset(fields)!=schemas[kind]:return False
        return all((k=="drainage" and v=="both faces") or (k!="drainage" and type(v) in (float,int) and math.isfinite(v)) for k,v in fields.items())
    vec=TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,sublinear_tf=True)
    X=vec.fit_transform([r[0] for r in tr]);y=[r[2] for r in tr]
    def predict(m,rows,threshold):
        probs=m.predict_proba(vec.transform([r[0] for r in rows]))
        out=[]
        for p,(_,fields,_) in zip(probs,rows):
            index=int(p.argmax());k=str(m.classes_[index])
            out.append(k if p[index]>=threshold and valid_fields(fields,k) else "unknown")
        return out
    def score(rows,pred):
        labels=[r[2] for r in rows]
        known=sum(t!="unknown" for t in labels)
        accepted=sum(a!="unknown" for a in pred)
        correct=sum(t==a and a!="unknown" for t,a in zip(labels,pred))
        false_accepts=sum(t=="unknown" and a!="unknown" for t,a in zip(labels,pred))
        coverage=sum(t!="unknown" and a!="unknown" for t,a in zip(labels,pred))/known
        precision=correct/accepted if accepted else 0.
        by_task={}
        for k in sorted(schemas):
            pairs=[(t,a) for t,a in zip(labels,pred) if t==k]
            by_task[k]={"total":len(pairs),"correct":sum(t==a for t,a in pairs),"accepted":sum(a!="unknown" for t,a in pairs)}
        return {"total":len(labels),"correct":sum(t==a for t,a in zip(labels,pred)),"known":known,"accepted":accepted,"accepted_correct":correct,"coverage":coverage,"accepted_precision":precision,"unknown_false_accepts":false_accepts,"macro_f1":float(f1_score(labels,pred,average="macro",zero_division=0)),"by_task":by_task}
    candidates=[]
    for C in (.5,2.,8.,32.):
        m=LogisticRegression(C=C,class_weight="balanced",max_iter=1000,random_state=3).fit(X,y)
        for threshold in (.30,.40,.50,.60,.70,.80,.90,.95,1.01):
            d=score(dv,predict(m,dv,threshold))
            eligible=d["unknown_false_accepts"]==0 and d["accepted_precision"]>=.98 and d["coverage"]>=.80
            candidates.append((eligible,d["unknown_false_accepts"]==0,d["accepted_precision"],d["coverage"],d["macro_f1"],C,threshold,m,d))
    chosen=max(candidates,key=lambda v:v[:5]);eligible,_,_,_,_,C,threshold,m,d=chosen
    t=score(te,predict(m,te,threshold))
    gate=bool(eligible and t["unknown_false_accepts"]==0 and t["accepted_precision"]>=.98 and t["coverage"]>=.80 and all(x["total"]>=200 for x in t["by_task"].values()))
    # These exact schema failures must abstain even with the supported wording.
    malformed=[]
    for q,fields,k in te:
        if k=="unknown":continue
        missing=dict(fields);missing.pop(next(iter(missing)))
        extra={**fields,"unexpected":1}
        bad=dict(fields);bad[next(iter(bad))]=float("nan")
        malformed.extend([(q,missing,"unknown"),(q,extra,"unknown"),(q,bad,"unknown")])
    malformed_accepted=sum(k!="unknown" for k in predict(m,malformed,threshold))
    gate=gate and malformed_accepted==0
    # Persist the actual fitted parameters as inert JSON rather than executable
    # pickle. Reconstruct under the pinned library version and check parity.
    import sklearn
    payload={"format":"krafzen-engineering-router-v1","sklearn_version":sklearn.__version__,
             "vectorizer":{"analyzer":"char_wb","ngram_range":[3,5],"sublinear_tf":True,
                           "vocabulary":vec.vocabulary_,"idf":vec.idf_.tolist()},
             "classifier":{"classes":m.classes_.tolist(),"coef":m.coef_.tolist(),"intercept":m.intercept_.tolist()},
             "selected_C":C,"selected_threshold":threshold,
             "schemas":{k:sorted(v) for k,v in schemas.items()},
             "production_approved":False}
    path=output_dir/"engineering_router.json"
    path.write_text(json.dumps(payload,sort_keys=True,allow_nan=False)+"\n")
    restored=json.loads(path.read_text())
    cfg=restored["vectorizer"];clf=restored["classifier"]
    if restored["sklearn_version"]!=sklearn.__version__:raise ValueError("Model library mismatch")
    vec2=TfidfVectorizer(analyzer=cfg["analyzer"],ngram_range=tuple(cfg["ngram_range"]),
                        sublinear_tf=cfg["sublinear_tf"],vocabulary=cfg["vocabulary"])
    vec2.idf_=np.asarray(cfg["idf"],dtype=float)
    m2=LogisticRegression(C=restored["selected_C"])
    m2.classes_=np.asarray(clf["classes"])
    m2.coef_=np.asarray(clf["coef"],dtype=float);m2.intercept_=np.asarray(clf["intercept"],dtype=float)
    m2.n_features_in_=len(cfg["vocabulary"])
    verify=te+malformed
    texts=[r[0] for r in verify]
    p1=m.predict_proba(vec.transform(texts));p2=m2.predict_proba(vec2.transform(texts))
    if not np.allclose(p1,p2,rtol=1e-12,atol=1e-12):raise ValueError("Persisted model probability parity failed")
    reloaded=[]
    for prob,(_,fields,_) in zip(p2,verify):
        idx=int(prob.argmax());kind=str(m2.classes_[idx])
        reloaded.append(kind if prob[idx]>=restored["selected_threshold"] and valid_fields(fields,kind) else "unknown")
    if reloaded!=predict(m,verify,threshold):raise ValueError("Persisted model routing parity failed")
    artifact={"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
              "bytes":path.stat().st_size,"reload_parity_cases":len(verify),"reload_parity_passed":True}
    return {"train_rows":len(tr),"dev_rows":len(dv),"test_rows":len(te),"selected_C":C,"selected_threshold":threshold,"development":d,"test":t,
            "correct":t["correct"],"unknown_false_accepts":t["unknown_false_accepts"],"malformed_cases":len(malformed),"malformed_accepted":malformed_accepted,
            "synthetic_routing_gate_met":gate,"external_release_gate_met":False,"model_artifact":artifact,
            "scope":"Offline generated wording, explicit parameter schemas and seeded numerical inputs. Not external free-text validation; no model serving or professional approval."}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    splits={s:dataset(seed,n,s) for s,seed,n in [("train",98271,40),("dev",72018,40),("test",940037,200)]}
    summary={}
    for s,rows in splits.items():
        raw="".join(json.dumps(r,sort_keys=True,allow_nan=False)+"\n" for r in rows)
        (a.output_dir/(s+".jsonl")).write_text(raw)
        summary[s]={"cases":len(rows),"passed":sum(r["check"]["passed"] for r in rows),"by_family":{k:{"total":sum(r["kind"]==k for r in rows),"passed":sum(r["kind"]==k and r["check"]["passed"] for r in rows)} for k in sorted({r["kind"] for r in rows})},"sha256":hashlib.sha256(raw.encode()).hexdigest()}
    result={"splits":summary,"router":train(splits,a.output_dir),"runtime_command_path_verified":all(r["runtime_check"]["passed"] for rows in splits.values() for r in rows),"production_approved":False,"scope":"Original independent numerical validation for ideal truss, Euler bifurcation, consolidation diffusion, moist-air state and linear RLC network. Task-router labels generated from inputs; not real project safety, professional sign-off or free-text end-to-end accuracy."}
    (a.output_dir/"evaluation.json").write_text(json.dumps(result,indent=2)+"\n")
    print("PHYSICS VALIDATION "+json.dumps(result),flush=True)
    if any(r["cases"]!=r["passed"] for r in summary.values()):raise ValueError("Independent numerical comparison failed; no acceptance")
    if not result["router"]["synthetic_routing_gate_met"]:raise ValueError("Synthetic routing gate not met; keep experimental")
if __name__=="__main__":main()
