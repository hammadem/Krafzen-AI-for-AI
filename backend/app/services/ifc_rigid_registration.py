"""Bounded proper-rigid 3D alignment using corresponding IFC product meshes.

Stable unique GlobalIds are candidate correspondences, not physical survey control.
No inferred scale, reflection, deformation, or arbitrary unlabelled model matching.
"""
import random
from itertools import combinations
import numpy as np

RESIDUAL_LIMIT_M=0.0002
MIN_ANCHORS=6
MAX_ANCHORS=500
MIN_CONSENSUS=.8

def _points(element):
    pts=np.asarray(element["vertices"],dtype=float).reshape(-1,3)
    if len(pts)<4 or not np.isfinite(pts).all() or np.max(np.abs(pts))>1e9:
        raise ValueError("Invalid IFC landmark geometry")
    return np.unique(pts,axis=0)

def _center(element):
    # Centroid of unique tessellation vertices, invariant under rigid transform.
    return _points(element).mean(axis=0)

def _fit(source,target):
    c=source.mean(axis=0); d=target.mean(axis=0)
    x=source-c;y=target-d
    for values in (x,y):
        sv=np.linalg.svd(values,compute_uv=False)
        if len(sv)!=3 or sv[0]<.1 or sv[-1]<max(.001,sv[0]*1e-4):
            raise ValueError("IFC reference landmarks are poorly distributed in 3D")
    u,_,vt=np.linalg.svd(x.T@y)
    matrix=vt.T@u.T
    if np.linalg.det(matrix)<0:
        vt=vt.copy();vt[-1]*=-1;matrix=vt.T@u.T
    delta=d-matrix@c
    if not np.isfinite(delta).all() or np.max(np.abs(delta))>1e7:
        raise ValueError("IFC registration translation exceeds supported range")
    return matrix,delta

def _errors(source,target,matrix,delta):
    return np.linalg.norm(source@matrix.T+delta-target,axis=1)

def register_models(original,revised):
    pairs=[]
    for guid in sorted(original.keys()&revised.keys()):
        a,b=original[guid],revised[guid]
        # Candidate points must retain type and tessellation cardinality.
        if a["ifc_type"]!=b["ifc_type"] or len(a["vertices"])!=len(b["vertices"]) or len(a["triangles"])!=len(b["triangles"]):
            continue
        pairs.append((guid,_center(b),_center(a)))
    if not MIN_ANCHORS<=len(pairs)<=MAX_ANCHORS:
        raise ValueError("IFC registration requires at least six stable, unique corresponding products")
    source=np.asarray([x[1] for x in pairs]);target=np.asarray([x[2] for x in pairs])
    n=len(pairs);rng=random.Random(18261)
    hypotheses=[tuple(range(n))]
    if n<=8:hypotheses.extend(combinations(range(n),4))
    else:hypotheses.extend(tuple(rng.sample(range(n),4)) for _ in range(128))
    best=None
    for indices in hypotheses:
        try:matrix,delta=_fit(source[list(indices)],target[list(indices)])
        except (ValueError,np.linalg.LinAlgError):continue
        residual=_errors(source,target,matrix,delta);mask=residual<=RESIDUAL_LIMIT_M
        key=(int(mask.sum()),-float(residual[mask].sum()))
        if best is None or key>best[0]:best=(key,mask)
    if best is None or best[0][0]<max(MIN_ANCHORS,int(np.ceil(MIN_CONSENSUS*n))):
        raise ValueError("Insufficient consistent IFC landmarks for rigid registration")
    mask=best[1];indices=np.flatnonzero(mask)
    matrix,delta=_fit(source[mask],target[mask])
    residual=_errors(source,target,matrix,delta)
    if np.max(residual[mask])>RESIDUAL_LIMIT_M:
        raise ValueError("IFC landmark refit residual exceeds limit")
    checks=[]
    for idx in indices[:16]:
        held=indices[indices!=idx]
        rot,shift=_fit(source[held],target[held])
        checks.append(float(np.linalg.norm(rot@source[idx]+shift-target[idx])))
    if max(checks)>RESIDUAL_LIMIT_M:
        raise ValueError("IFC held-out landmark residual exceeds limit")
    return {"kind":"ifc_guid_rigid_registration","rotation_matrix":matrix.tolist(),"translation_m":delta.tolist(),
            "candidate_landmark_count":n,"inlier_count":len(indices),"heldout_landmark_count":len(checks),
            "max_inlier_residual_m":float(np.max(residual[mask])),"max_heldout_residual_m":max(checks),
            "residual_limit_m":RESIDUAL_LIMIT_M,"excluded_landmark_guids":[pairs[j][0] for j in range(n) if not mask[j]],
            "physical_reference_verified":False,"scale_fitted":False,"reflection_permitted":False}

def transform_element(element,registration):
    points=np.asarray(element["vertices"],dtype=float).reshape(-1,3)
    matrix=np.asarray(registration["rotation_matrix"]);delta=np.asarray(registration["translation_m"])
    converted=np.round(points@matrix.T+delta,5)
    if not np.isfinite(converted).all() or np.max(np.abs(converted))>1e9:
        raise ValueError("Registered IFC geometry exceeds coordinate limits")
    converted[converted == 0.0] = 0.0
    return {**element,"vertices":converted.reshape(-1).tolist()}
