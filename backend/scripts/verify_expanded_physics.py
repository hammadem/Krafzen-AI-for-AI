"""Independent physics checks for bounded engineering problem families.

Original reproducible problem cases; OpenSees, PsychroLib and scipy numerical
oracles. Not design certification. Train an offline problem-routing model on
explicit engineering inputs, never train on independent test answers.
"""
import argparse,collections,hashlib,json,math,random
from pathlib import Path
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
def dataset(seed,n,split):
    r=random.Random(seed);rows=[]
    for fn in FNS:
        for _ in range(n):
            x=fn(r);x["split"]=split
            x["question"]=TEMPLATES[x["kind"]][{"train":0,"dev":1,"test":2}[split]]
            rows.append(x)
    return rows
def train(splits):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score
    def xy(s):
        rows=splits[s];i={"train":0,"dev":1,"test":2}[s]
        q=[r["question"]+"; "+", ".join(str(k).replace("_"," ")+" "+str(v) for k,v in r["input"].items()) for r in rows]
        labels=[r["kind"] for r in rows];n=len(rows)//5
        q.extend([TEMPLATES["unknown"][i]+f" request {j}" for j in range(n)]);labels.extend(["unknown"]*n)
        return q,labels
    x,y=xy("train");dx,dy=xy("dev");tx,ty=xy("test")
    vec=TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,sublinear_tf=True);X=vec.fit_transform(x)
    models={c:LogisticRegression(C=c,class_weight="balanced",max_iter=1000,random_state=3).fit(X,y) for c in (.5,2.,8.)}
    scores={c:float(f1_score(dy,m.predict(vec.transform(dx)),average="macro")) for c,m in models.items()}
    best=max(scores,key=scores.get);m=models[best];p=m.predict(vec.transform(tx))
    return {"train_rows":len(x),"dev_rows":len(dx),"test_rows":len(tx),"correct":int((p==ty).sum()),"macro_f1":float(f1_score(ty,p,average="macro")),
            "unknown_false_accepts":sum(t=="unknown" and a!="unknown" for t,a in zip(ty,p)),"selected_C":best,"development_macro_f1":scores}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    splits={s:dataset(seed,n,s) for s,seed,n in [("train",98271,40),("dev",72018,20),("test",819772,40)]}
    summary={}
    for s,rows in splits.items():
        raw="".join(json.dumps(r,sort_keys=True,allow_nan=False)+"\n" for r in rows)
        (a.output_dir/(s+".jsonl")).write_text(raw)
        summary[s]={"cases":len(rows),"passed":sum(r["check"]["passed"] for r in rows),"by_family":{k:{"total":sum(r["kind"]==k for r in rows),"passed":sum(r["kind"]==k and r["check"]["passed"] for r in rows)} for k in sorted({r["kind"] for r in rows})},"sha256":hashlib.sha256(raw.encode()).hexdigest()}
    result={"splits":summary,"router":train(splits),"production_approved":False,"scope":"Original independent numerical validation for ideal truss, Euler bifurcation, consolidation diffusion, moist-air state and linear RLC network. Task-router labels generated from inputs; not real project safety, professional sign-off or free-text end-to-end accuracy."}
    (a.output_dir/"evaluation.json").write_text(json.dumps(result,indent=2)+"\n")
    print("PHYSICS VALIDATION "+json.dumps(result),flush=True)
    if any(r["cases"]!=r["passed"] for r in summary.values()):raise ValueError("Independent numerical comparison failed; no acceptance")
if __name__=="__main__":main()
