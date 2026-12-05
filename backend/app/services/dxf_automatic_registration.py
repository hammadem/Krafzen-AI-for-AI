"""Conservative 2D similarity registration using unique unchanged circle landmarks.

No arbitrary nearest-neighbour matches or fitted scale. Unit conversion comes
only from declared drawing units. Refuse ambiguous/sparse landmarks, reflection,
poor residual or collinearity. Registration is not independent field evidence.
"""
from collections import Counter, defaultdict
from math import atan2, cos, sin, hypot, degrees, isfinite, dist

# Metres per declared DXF unit (common engineering units only).
UNITS={1:.0254,2:.3048,4:.001,5:.01,6:1.,7:1000.,10:.9144,14:.1}
MAX_ANCHORS=2000
RESIDUAL_M=.0001

def unit_factor(original_units,revised_units):
    if original_units not in UNITS or revised_units not in UNITS:
        raise ValueError("Automatic registration requires supported explicit length units")
    return UNITS[revised_units]/UNITS[original_units]

def _anchors(signatures,factor,include_lines=False):
    found=defaultdict(list)
    for sig,count in signatures.items():
        if sig[0]=="CIRCLE":
            key=("CIRCLE",sig[1],round(sig[3]*factor,6))
            found[key].extend([(tuple(v*factor for v in sig[2]),None)]*min(count,2))
        elif include_lines and sig[0]=="LINE":
            p,q=(tuple(v*factor for v in pt) for pt in sig[2:4])
            length=dist(p,q)
            if length<=1e-9:continue
            key=("LINE",sig[1],round(length,6))
            found[key].extend([(tuple((a+b)/2 for a,b in zip(p,q)),(p,q))]*min(count,2))
        if len(found)>MAX_ANCHORS:
            raise ValueError("Automatic registration exceeds landmark budget")
    return {k:v[0] for k,v in found.items() if len(v)==1}

def fit_registration(old,new,original_units,revised_units):
    factor=unit_factor(original_units,revised_units)
    a,b=_anchors(old,1),_anchors(new,factor)
    common=sorted(a.keys() & b.keys())
    if len(common)<4:
        a,b=_anchors(old,1,True),_anchors(new,factor,True)
        common=sorted(a.keys() & b.keys())
    if len(common)<4:
        raise ValueError("Automatic registration needs four unique unchanged circle or line landmarks")
    # Repeated length/radius keys are excluded. Line midpoint fits must also
    # reproduce both endpoints; an orientation change cannot pass midpoint alone.
    aa=[a[k][0] for k in common]; bb=[b[k][0] for k in common]
    n=len(common)
    tol=RESIDUAL_M/UNITS[original_units]
    ca=[sum(x[i] for x in aa)/n for i in (0,1)]
    cb=[sum(x[i] for x in bb)/n for i in (0,1)]
    x=[(q[0]-cb[0],q[1]-cb[1]) for q in bb]
    y=[(q[0]-ca[0],q[1]-ca[1]) for q in aa]
    def noncollinear(points):
        xx=sum(v[0]**2 for v in points); yy=sum(v[1]**2 for v in points)
        xy=sum(v[0]*v[1] for v in points)
        return xx+yy>tol*tol*100 and xx*yy-xy*xy>1e-5*(xx+yy)**2
    if not noncollinear(x) or not noncollinear(y):
        raise ValueError("Automatic registration landmarks are collinear or poorly distributed")
    dot=sum(v[0]*w[0]+v[1]*w[1] for v,w in zip(x,y))
    cross=sum(v[0]*w[1]-v[1]*w[0] for v,w in zip(x,y))
    angle=atan2(cross,dot); c=cos(angle); s=sin(angle)
    dx=ca[0]-(c*cb[0]-s*cb[1]); dy=ca[1]-(s*cb[0]+c*cb[1])
    if max(abs(dx),abs(dy))>1e7:
        raise ValueError("Automatic registration translation exceeds bounds")
    residuals=[hypot(c*q[0]-s*q[1]+dx-p[0],s*q[0]+c*q[1]+dy-p[1]) for p,q in zip(aa,bb)]
    if max(residuals)>tol or any(abs(p[2]-q[2])>tol for p,q in zip(aa,bb)):
        raise ValueError("Landmark residual or elevation mismatch; use reviewed manual alignment")
    line_errors=[]
    def transform(pt):
        return (c*pt[0]-s*pt[1]+dx,s*pt[0]+c*pt[1]+dy,pt[2])
    for k in common:
        if k[0]!="LINE":continue
        p,q=a[k][1]; u,v=map(transform,b[k][1])
        line_errors.append(min(max(dist(p,u),dist(q,v)),max(dist(p,v),dist(q,u))))
    if line_errors and max(line_errors)>tol:
        raise ValueError("Line endpoints disagree with candidate registration")
    # Held-out landmark consistency: every anchor is tested with a transform
    # fitted without it (bounded deterministic sample of up to 16).
    holdout=[]
    for i in range(min(n,16)):
        others=[j for j in range(n) if j!=i]
        oa=[sum(aa[j][k] for j in others)/len(others) for k in (0,1)]
        ob=[sum(bb[j][k] for j in others)/len(others) for k in (0,1)]
        xx=[(bb[j][0]-ob[0],bb[j][1]-ob[1]) for j in others]
        yy=[(aa[j][0]-oa[0],aa[j][1]-oa[1]) for j in others]
        if not noncollinear(xx) or not noncollinear(yy):
            raise ValueError("Landmarks lack redundant noncollinear geometry")
        ang=atan2(sum(v[0]*w[1]-v[1]*w[0] for v,w in zip(xx,yy)),sum(v[0]*w[0]+v[1]*w[1] for v,w in zip(xx,yy)))
        cc,ss=cos(ang),sin(ang)
        px,py=bb[i][0]-ob[0],bb[i][1]-ob[1]
        holdout.append(hypot(cc*px-ss*py+oa[0]-aa[i][0],ss*px+cc*py+oa[1]-aa[i][1]))
    if max(holdout)>tol:
        raise ValueError("Held-out registration landmark residual exceeds tolerance")
    return {"kind":"automatic_2d_geometry_landmark_registration" if line_errors else "automatic_2d_circle_landmark_registration",
            "landmark_entity_types":sorted({k[0] for k in common}),
            "max_line_endpoint_residual_m":max(line_errors,default=0)*UNITS[original_units],
            "revised_translation_xy":[dx,dy],
            "rotation_degrees":degrees(angle),"declared_unit_factor":factor,
            "original_units":original_units,"revised_units":revised_units,
            "matched_landmark_count":n,"heldout_landmark_count":len(holdout),
            "max_residual_m":max(residuals)*UNITS[original_units],
            "max_heldout_residual_m":max(holdout)*UNITS[original_units],
            "residual_limit_m":RESIDUAL_M,"automatically_verified":False,
            "physical_reference_verified":False,"fitted_scale":False}

def transform_signature(sig,registration,quantize):
    from math import radians
    f=registration["declared_unit_factor"]; angle=radians(registration["rotation_degrees"])
    c,s=cos(angle),sin(angle);dx,dy=registration["revised_translation_xy"]
    def pt(p):
        return (quantize(f*(c*p[0]-s*p[1])+dx),quantize(f*(s*p[0]+c*p[1])+dy),quantize(f*p[2]))
    kind,layer=sig[:2]
    if kind=="LINE":return (kind,layer,*sorted((pt(sig[2]),pt(sig[3]))))
    if kind=="CIRCLE":return (kind,layer,pt(sig[2]),quantize(sig[3]*f))
    if kind=="ARC":return (kind,layer,pt(sig[2]),quantize(sig[3]*f),quantize((sig[4]+registration["rotation_degrees"])%360)%360,quantize((sig[5]+registration["rotation_degrees"])%360)%360)
    if kind=="LWPOLYLINE":
        rows=[]
        for x,y,w0,w1,bulge in sig[4]:
            px,py,_=pt((x,y,0))
            rows.append((px,py,quantize(w0*f),quantize(w1*f),bulge))
        return (kind,layer,sig[2],quantize(sig[3]*f),tuple(rows))
    raise ValueError("Unsupported automatic registration geometry")
