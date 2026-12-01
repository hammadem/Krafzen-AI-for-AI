"""CPU segmentation on rasterizations of real licensed Swiss Dwellings plans.

Group split uses site/building; duplicate floors based on a plan are collapsed.
Input is monochrome drawing geometry (not colored semantic masks), labels are
actual source polygons. Test includes independently rendered line conventions.
No external raw drawings, location, raw IDs or coordinates are released.
"""
import argparse,csv,hashlib,io,json,math,random,zipfile
from collections import Counter,defaultdict
from pathlib import Path
from train_swiss_geometry import digest,SOURCE,ATTRIBUTION
import numpy as np

N=384
TILE=128
STRIDE=96
LABELS=("room_area","wall","door","window","column","fixture")
CAPS={"train":500,"development":100,"test":120}
MAX_SCAN=4_000_000

def rows(archive,member):
    with archive.open(member) as file:
        reader=csv.DictReader(io.TextIOWrapper(file,encoding="utf-8-sig",newline=""))
        if not {"site_id","building_id","floor_id","plan_id","entity_type","entity_subtype","geometry"}<=set(reader.fieldnames or []):
            raise ValueError("Unexpected source schema")
        for i,row in enumerate(reader):
            if i>=MAX_SCAN:raise ValueError("Source exceeds bounded full-plan scan")
            yield row

def key(row):
    s,b,f,p=(row.get(k,"").strip() for k in ("site_id","building_id","floor_id","plan_id"))
    if not all((s,b,f,p)):return None
    group=hashlib.sha256(("swiss-raster-v1:"+s+":"+b).encode()).hexdigest()
    split="test" if int(group[:8],16)%5==0 else "development" if int(group[8:16],16)%5==0 else "train"
    return group,split,(s,b,p),(s,b,f)

def class_index(row):
    t=row["entity_type"].strip().casefold();s=row["entity_subtype"].strip().upper()
    if t=="area":return 0
    if t=="separator" and s=="WALL":return 1
    if t=="opening" and s=="DOOR":return 2
    if t=="opening" and s=="WINDOW":return 3
    if s=="COLUMN" and t in ("separator","feature"):return 4
    if t=="feature":return 5
    return None

def extract(path):
    from shapely import wkt
    sha=digest(path);selected={};counts=Counter();invalid=0
    with zipfile.ZipFile(path) as archive:
        member=[m for m in archive.infolist() if Path(m.filename).name=="geometries.csv" and not m.is_dir()]
        if len(member)!=1 or not 0<member[0].file_size<=3_000_000_000:raise ValueError("Unexpected source archive")
        # Select plans from an ordered source scan. A building never crosses splits.
        for row in rows(archive,member[0]):
            if row["entity_type"].strip().casefold()!="area":continue
            v=key(row)
            if not v:continue
            group,split,plan,floor=v
            if plan in selected or counts[split]>=CAPS[split]:continue
            selected[plan]={"group":group,"split":split,"floor":floor,"items":[]}
            counts[split]+=1
            if all(counts[s]>=CAPS[s] for s in CAPS):break
        if min(counts.values(),default=0)<50 or len(counts)!=3:raise ValueError("Insufficient selected floorplans")
        # Full pass preserves complete floor geometry, not arbitrary truncated row subsets.
        for row in rows(archive,member[0]):
            v=key(row)
            if not v:continue
            _,_,plan,floor=v
            record=selected.get(plan)
            if record is None or record["floor"]!=floor:continue
            label=class_index(row)
            if label is None:continue
            if len(record["items"])>=3000:
                record["oversized"]=True;continue
            text=row["geometry"]
            if not text or len(text)>100000:invalid+=1;continue
            try:
                g=wkt.loads(text)
                if g.geom_type not in ("Polygon","MultiPolygon") or g.is_empty or not g.is_valid or not 0<g.area<=100000:
                    invalid+=1;continue
                record["items"].append((label,g))
            except Exception:invalid+=1
    records=[]
    for r in selected.values():
        if r.get("oversized") or len(r["items"])<12:continue
        labels=Counter(c for c,_ in r["items"])
        if not all(labels[x] for x in (0,1,2,3)):continue
        bounds=np.asarray([g.bounds for _,g in r["items"]],dtype=float)
        lo=bounds[:,:2].min(0);hi=bounds[:,2:].max(0)
        if not np.isfinite(bounds).all() or min(hi-lo)<1 or max(hi-lo)>200:continue
        r["lo"]=lo;r["hi"]=hi;records.append(r)
    return records,sha,invalid

def polygon_parts(g):
    return list(g.geoms) if g.geom_type=="MultiPolygon" else [g]

def raster(record,seed,style):
    from PIL import Image,ImageDraw,ImageFilter
    import cv2
    rng=random.Random(seed)
    # Fit a whole floor isotropically, preserving aspect ratio. Scale is never
    # inferred from resulting pixels; no dimensional measurement is claimed.
    lo=record["lo"];hi=record["hi"];span=hi-lo
    margin=24 if style=="alternate" else 18
    scale=(N-2*margin)/max(span)
    off=(N-span*scale)/2
    def pts(ring,mul=1):
        return [(float(((x-lo[0])*scale+off[0])*mul),float((N-(y-lo[1])*scale-off[1])*mul)) for x,y,*_ in ring.coords]
    masks=np.zeros((len(LABELS),N,N),dtype=np.uint8)
    for label,g in record["items"]:
        for poly in polygon_parts(g):
            target=np.zeros((N,N),dtype=np.uint8)
            ext=np.rint(np.asarray(pts(poly.exterior))).astype(np.int32)
            cv2.fillPoly(target,[ext],1)
            for ring in poly.interiors:cv2.fillPoly(target,[np.rint(np.asarray(pts(ring))).astype(np.int32)],0)
            masks[label]|=target
    mul=3
    if style=="alternate":
        # Separate renderer and line conventions: OpenCV anti-aliased outlines.
        im=np.full((N*mul,N*mul),255,np.uint8)
        for label,g in record["items"]:
            if label==0:continue
            for poly in polygon_parts(g):
                ext=np.rint(np.asarray(pts(poly.exterior,mul))).astype(np.int32)
                if label in (1,4):cv2.fillPoly(im,[ext],rng.choice((50,95,145)),lineType=cv2.LINE_AA)
                cv2.polylines(im,[ext],True,25,rng.choice((1,2,3)),lineType=cv2.LINE_AA)
                for ring in poly.interiors:cv2.polylines(im,[np.rint(np.asarray(pts(ring,mul))).astype(np.int32)],True,25,1,lineType=cv2.LINE_AA)
        arr=cv2.resize(im,(N,N),interpolation=cv2.INTER_AREA).astype(np.float32)/255.
    else:
        im=Image.new("L",(N*mul,N*mul),255);d=ImageDraw.Draw(im)
        for label,g in record["items"]:
            if label==0:continue # Never paint room labels into input.
            for poly in polygon_parts(g):
                ext=pts(poly.exterior,mul)
                if label in (1,4):d.polygon(ext,fill=rng.choice((20,70,130,180)))
                d.line(ext,fill=rng.choice((0,20,40)),width=rng.choice((1,2,3)),joint="curve")
                for ring in poly.interiors:
                    d.polygon(pts(ring,mul),fill=255);d.line(pts(ring,mul),fill=20,width=1)
        im=im.resize((N,N),Image.Resampling.LANCZOS)
        if style=="test":im=im.filter(ImageFilter.GaussianBlur(rng.uniform(0,.35)))
        arr=np.asarray(im,dtype=np.float32)/255.
    gen=np.random.default_rng(seed+417)
    arr=np.clip(arr+gen.normal(0,.018 if style=="train" else .035,arr.shape),0,1)
    return (1-arr).astype(np.float32)[None],masks.astype(np.float32)

def prepare(records):
    by=defaultdict(list);seen=set();groups=defaultdict(set)
    for i,r in enumerate(records):
        x,y=raster(r,10000+i,r["split"])
        # Deduplicate target layouts across source buildings and splits.
        ident=hashlib.sha256(y.astype(np.uint8).tobytes()).hexdigest()
        if ident in seen:continue
        seen.add(ident);by[r["split"]].append((x,y,r))
        groups[r["split"]].add(r["group"])
    if any(len(by[s])<40 for s in CAPS) or any(groups[a]&groups[b] for a,b in (("train","development"),("train","test"),("development","test"))):
        raise ValueError("Insufficient or leaking floor plan splits")
    def batch(rs):return np.stack([x for x,y,r in rs]),np.stack([y for x,y,r in rs])
    result={s:batch(by[s]) for s in CAPS}
    alt=[raster(r,900000+i,"alternate") for i,(x,y,r) in enumerate(by["test"])]
    result["alternate_test"]=(np.stack([x for x,y in alt]),np.stack([y for x,y in alt]))
    return result,{s:len(groups[s]) for s in CAPS}

def tiles(x,y,seed):
    """Multi-scale local evidence, over-sampling actual small labeled elements
    from training plans only. Never sample test by known object locations."""
    rng=random.Random(seed)
    xs=[];ys=[]
    for img,mask in zip(x,y):
        positions=[(a,b) for a in range(0,N-TILE+1,STRIDE) for b in range(0,N-TILE+1,STRIDE)]
        if N-TILE not in [a for a,b in positions]:
            positions += [(N-TILE,b) for b in range(0,N-TILE+1,STRIDE)]
            positions += [(a,N-TILE) for a in range(0,N-TILE+1,STRIDE)]
            positions += [(N-TILE,N-TILE)]
        # All standard tiles; at most two additional positive-centered tiles per rare class.
        for cls in (2,3,4):
            yy,xx=np.nonzero(mask[cls])
            if len(yy):
                for _ in range(2):
                    i=rng.randrange(len(yy))
                    positions.append((max(0,min(N-TILE,int(yy[i])-TILE//2)),max(0,min(N-TILE,int(xx[i])-TILE//2))))
        rng.shuffle(positions)
        for a,b in positions[:16]:
            m=mask[:,a:a+TILE,b:b+TILE]
            if not m.any() and rng.random()<.75:continue
            xs.append(img[:,a:a+TILE,b:b+TILE]);ys.append(m)
    return np.stack(xs).astype(np.float32),np.stack(ys).astype(np.float32)

def main():
    import torch
    from torch import nn
    from safetensors.torch import save_file
    torch.set_num_threads(2);torch.manual_seed(44)
    p=argparse.ArgumentParser();p.add_argument("--archive",required=True,type=Path);p.add_argument("--output-dir",required=True,type=Path);a=p.parse_args()
    records,sha,invalid=extract(a.archive);data,groups=prepare(records)
    print("RASTER DATA "+json.dumps({"plans":{k:len(v[0]) for k,v in data.items()},"building_groups":groups}),flush=True)
    def conv(a,b):
        return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.BatchNorm2d(b),nn.ReLU(),nn.Conv2d(b,b,3,padding=1),nn.BatchNorm2d(b),nn.ReLU())
    class Net(nn.Module):
        def __init__(self):
            super().__init__();self.e1=conv(1,12);self.e2=conv(12,24);self.e3=conv(24,40);self.bridge=conv(40,64)
            self.pool=nn.MaxPool2d(2);self.up=nn.Upsample(scale_factor=2,mode="bilinear",align_corners=False)
            self.d3=conv(104,40);self.d2=conv(64,24);self.d1=conv(36,12);self.out=nn.Conv2d(12,len(LABELS),1)
        def forward(self,x):
            a=self.e1(x);b=self.e2(self.pool(a));c=self.e3(self.pool(b));z=self.bridge(self.pool(c))
            z=self.d3(torch.cat((self.up(z),c),1));z=self.d2(torch.cat((self.up(z),b),1));z=self.d1(torch.cat((self.up(z),a),1))
            return self.out(z)
    model=Net();optim=torch.optim.AdamW(model.parameters(),lr=.0015,weight_decay=.0001)
    train_x,train_y=map(torch.from_numpy,tiles(*data["train"],seed=44))
    counts=train_y.sum((0,2,3));total=train_y.shape[0]*TILE*TILE
    if (counts==0).any():raise ValueError("Missing positive training class")
    weights=torch.clamp((total-counts)/counts,min=1,max=40).reshape(1,-1,1,1)
    def loss(logits,truth):
        bce=nn.functional.binary_cross_entropy_with_logits(logits,truth,pos_weight=weights)
        pred=torch.sigmoid(logits)
        dice=(2*(pred*truth).sum((0,2,3))+1)/((pred+truth).sum((0,2,3))+1)
        return bce+.8*(1-dice.mean())
    def predict(x):
        # Overlapping tiles stitched in source-pixel space. All tiles evaluated,
        # including blank regions; no label-guided test crop.
        model.eval();out=[]
        coords=sorted(set(range(0,N-TILE+1,STRIDE))|{N-TILE})
        # Positive blending weights prevent seams and uncovered edge pixels.
        weight=np.maximum(.15,np.outer(np.hanning(TILE),np.hanning(TILE))).astype(np.float32)
        with torch.no_grad():
            for img in x:
                pos=[(a,b) for a in coords for b in coords]
                patches=np.stack([img[:,a:a+TILE,b:b+TILE] for a,b in pos])
                preds=[]
                for t in torch.from_numpy(patches).split(8):preds.extend(torch.sigmoid(model(t)).numpy())
                sums=np.zeros((len(LABELS),N,N),np.float32);norm=np.zeros((N,N),np.float32)
                for (a,b),p in zip(pos,preds):
                    sums[:,a:a+TILE,b:b+TILE]+=p*weight
                    norm[a:a+TILE,b:b+TILE]+=weight
                out.append(sums/norm)
        return np.stack(out)
    def metric(prob,truth,thresholds):
        pred=prob>=np.asarray(thresholds)[None,:,None,None];actual=truth.astype(bool)
        inter=(pred&actual).sum((0,2,3));union=(pred|actual).sum((0,2,3))
        p=pred.sum((0,2,3));t=actual.sum((0,2,3))
        each={label:{"intersection":int(inter[i]),"union":int(union[i]),
                     "iou":float(inter[i]/max(1,union[i])),"precision":float(inter[i]/max(1,p[i])),
                     "recall":float(inter[i]/max(1,t[i])),"truth_pixels":int(t[i])} for i,label in enumerate(LABELS)}
        return {"plans":len(truth),"macro_iou":float(np.mean([v["iou"] for v in each.values()])),"per_class":each}
    history=[];best=None
    for epoch in range(1,17):
        model.train()
        for idx in torch.randperm(len(train_x))[:min(2400,len(train_x))].split(8):
            optim.zero_grad();x=train_x[idx];y=train_y[idx]
            # Rotation/flip augmentations only training; masks transform jointly.
            k=int(torch.randint(4,(1,)));x=torch.rot90(x,k,(-2,-1));y=torch.rot90(y,k,(-2,-1))
            if int(torch.randint(2,(1,))):x=x.flip(-1);y=y.flip(-1)
            l=loss(model(x),y)
            if not torch.isfinite(l):raise ValueError("Nonfinite segmentation loss")
            l.backward();optim.step()
        if epoch%4==0:
            px=predict(data["development"][0]);ev=metric(px,data["development"][1],[.5]*len(LABELS))
            history.append({"epoch":epoch,"macro_iou":ev["macro_iou"]})
            print("RASTER DEV "+json.dumps(history[-1]),flush=True)
            if best is None or ev["macro_iou"]>best[0]:best=(ev["macro_iou"],epoch,{k:v.detach().cpu().clone() for k,v in model.state_dict().items()})
    model.load_state_dict(best[2])
    dp=predict(data["development"][0]);truth=data["development"][1];thresholds=[]
    # Calibrate each class by development IoU, not test.
    for i in range(len(LABELS)):
        scored=[]
        for t in np.arange(.2,.991,.025):
            p=dp[:,i]>=t;g=truth[:,i].astype(bool);scored.append(((p&g).sum()/max(1,(p|g).sum()),float(t)))
        thresholds.append(max(scored)[1])
    report={"source_url":SOURCE,"source_archive_sha256":sha,"license":"CC BY 4.0","attribution":ATTRIBUTION,
        "building_groups":groups,"training_plans":len(data["train"][0]),"training_tiles":len(train_x),"raster_resolution":N,"tile_resolution":TILE,"invalid_rows":invalid,"selected_epoch":best[1],"history":history,
        "labels":list(LABELS),"thresholds":thresholds,"development":metric(dp,truth,thresholds),
        "test":metric(predict(data["test"][0]),data["test"][1],thresholds),
        "alternate_renderer_test":metric(predict(data["alternate_test"][0]),data["alternate_test"][1],thresholds),
        "scope":"High-resolution overlapping-tile segmentation on licensed real vector polygons rendered into monochrome images. Rare classes oversampled only in training. Building-disjoint evaluation; alternate renderer of same test floor geometry, not independent raw scanned drawing evaluation. No actual dimensions inferred. No raw source plans or location data in artifacts.",
        "production_approved":False}
    a.output_dir.mkdir(parents=True,exist_ok=True)
    save_file({k:v.contiguous() for k,v in model.state_dict().items()},str(a.output_dir/"floor_segmentation.safetensors"))
    (a.output_dir/"floor_segmentation_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("RASTER EVALUATION "+json.dumps(report),flush=True)
if __name__=="__main__":main()
