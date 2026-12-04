"""CPU-trained CAD crop classifier; original synthetic evidence only.

Separate random seeds and style families for training/development/holdout.
DXF transfer writes and reopens native vector entities, then rasterizes the
actual saved geometry with a distinct renderer. No real-world CAD corpus
license/annotation validation; this remains an offline experiment.
"""
import argparse,hashlib,io,json,math,random
from pathlib import Path

LABELS=("column","door_swing","duct","pipe_circle","window","annotation_arrow","unknown")
N=32

def primitives(label,r,style):
    # All are original authored line/arc primitives, not copied plans.
    a=r.uniform(.43,.58);b=r.uniform(.38,.52)
    rect=lambda x,y:[(-x,-y,x,-y),(x,-y,x,y),(x,y,-x,y),(-x,y,-x,-y)]
    if label=="column":
        return rect(a,b)+[(-a,-b,a,b),(-a,b,a,-b)]
    if label=="door_swing":
        rad=r.uniform(.75,1.05);x,y=-rad/2,-rad/2
        arc=[(x+rad*math.cos(i*math.pi/24),y+rad*math.sin(i*math.pi/24),
              x+rad*math.cos((i+1)*math.pi/24),y+rad*math.sin((i+1)*math.pi/24)) for i in range(12)]
        return [(x,y,x+rad,y),(x,y,x,y+rad)]+arc
    if label=="duct":
        x=r.uniform(.62,.76);y=r.uniform(.19,.35)
        return rect(x,y)+[(-x,0,x,0)]
    if label=="window":
        x=r.uniform(.56,.76);y=r.uniform(.13,.24)
        return rect(x,y)+[(0,-y,0,y)]
    if label=="pipe_circle":
        rad=r.uniform(.39,.61);sy=r.uniform(.92,1.08)
        return [(rad*math.cos(i*math.pi/16),sy*rad*math.sin(i*math.pi/16),
                 rad*math.cos((i+1)*math.pi/16),sy*rad*math.sin((i+1)*math.pi/16)) for i in range(32)]
    if label=="annotation_arrow":
        x=r.uniform(.57,.77);tail=r.uniform(.18,.37);head=r.uniform(.18,.36)
        return [(-x,0,x,0),(x,0,x-tail,-head),(x,0,x-tail,head)]
    # Hard negatives include empty and incomplete primitives; no known-class labels.
    case=r.randrange(13)
    if case==0:return []
    if case==1:return [(-a,-b,a,b)]
    if case==2:return rect(a,b)
    if case==3:return [(-a,-b,0,b),(0,b,a,-b),(a,-b,-a,-b)]
    if case==4:return [(0,-b,0,b),(-a,0,a,0)]
    if case==5:return [(-a,-b,a,-b),(a,-b,a,b)]
    if case==6:return [(-a,-b,-a,b),(-a,b,0,0),(0,0,a,b)]
    if case==7:  # Partial door leaf, arc intentionally absent.
        rad=r.uniform(.75,1.05);x,y=-rad/2,-rad/2
        return [(x,y,x+rad,y),(x,y,x,y+rad)]
    if case==8:
        rad=r.uniform(.70,1.05);x,y=-rad/2,-rad/2
        return [(x+rad*math.cos(i*math.pi/24),y+rad*math.sin(i*math.pi/24),
                 x+rad*math.cos((i+1)*math.pi/24),y+rad*math.sin((i+1)*math.pi/24)) for i in range(12)]
    if case==9:return [(a,0,0,-b),(a,0,0,b)]
    if case==10:return rect(a,b)+[(-a,-b,a,b)]
    if case==11:return [(-a,0,a,0),(0,-b,0,b),(-a,-b,a,b)]
    return [(-a,-b,-a,b),(-a,b,a,b),(a,b,a,-b)]

def transformed(label,seed,style):
    r=random.Random(seed);segs=primitives(label,r,style)
    # Strong rotations, shifts and proportions differ from the earlier near-upright model.
    angle=r.uniform(-math.pi,math.pi);ca,sa=math.cos(angle),math.sin(angle)
    scale=r.uniform(.72,1.02);dx=r.uniform(-.13,.13);dy=r.uniform(-.13,.13)
    def t(x,y):return (scale*(ca*x-sa*y)+dx,scale*(sa*x+ca*y)+dy)
    return [(*t(x,y),*t(u,v)) for x,y,u,v in segs]

def render(label,seed,style):
    from PIL import Image,ImageDraw
    import numpy as np
    r=random.Random(seed+37991);size=N*4
    image=Image.new("L",(size,size),0);draw=ImageDraw.Draw(image)
    def xy(x,y):return ((x+1)*size/2,(1-y)*size/2)
    stroke=r.uniform(2.7,5.5) if style!="test" else r.uniform(2.4,6.1)
    for x,y,u,v in transformed(label,seed,style):
        draw.line([xy(x,y),xy(u,v)],fill=r.randint(195,255),width=max(1,round(stroke)))
    if style!="train":
        image=image.rotate(r.uniform(-2,2),resample=Image.Resampling.BILINEAR)
    image=image.resize((N,N),Image.Resampling.LANCZOS)
    arr=np.array(image,dtype=np.float32)/255.
    noise=np.random.default_rng(seed+57281)
    arr=np.clip(arr+noise.normal(0,.022 if style=="train" else .037,(N,N)),0,1)
    mask=noise.random((N,N))<(.004 if style=="train" else .007)
    arr[mask]=1-arr[mask]
    return arr.astype(np.float32)

def dxf_transfer(label,seed):
    import ezdxf,numpy as np
    from PIL import Image,ImageDraw
    # Native DXF bytes are generated and reopened; renderer uses parsed line geometry.
    doc=ezdxf.new("R2010");doc.units=6
    for x,y,u,v in transformed(label,seed,"transfer"):
        doc.modelspace().add_line((x,y),(u,v),dxfattribs={"layer":"0"})
    stream=io.StringIO();doc.write(stream);raw=stream.getvalue().encode()
    parsed=ezdxf.read(io.StringIO(raw.decode()))
    if parsed.audit().errors:raise ValueError("Native symbol fixture failed audit")
    size=N*3;im=Image.new("L",(size,size),0);d=ImageDraw.Draw(im)
    def xy(p):return ((p.x+1)*size/2,(1-p.y)*size/2)
    rng=random.Random(seed+33)
    for e in parsed.modelspace().query("LINE"):
        d.line([xy(e.dxf.start),xy(e.dxf.end)],fill=255,width=rng.choice((2,3,4)))
    arr=np.asarray(im.resize((N,N),Image.Resampling.BOX),dtype=np.float32)/255.
    return arr,hashlib.sha256(raw).hexdigest()

def data(split,count,start):
    import numpy as np
    rows=[];ys=[]
    for i,label in enumerate(LABELS):
        for j in range(count):
            seed=start+10000*i+j
            rows.append(render(label,seed,split));ys.append(i)
    return np.stack(rows)[:,None,:,:],np.array(ys,dtype=np.int64)

def main():
    import torch,numpy as np
    from sklearn.metrics import confusion_matrix,f1_score
    from torch import nn
    from safetensors.torch import save_file
    torch.set_num_threads(2);torch.manual_seed(33)
    p=argparse.ArgumentParser();p.add_argument("--output-dir",type=Path,required=True);args=p.parse_args()
    x,y=data("train",560,2100000);dx,dy=data("development",100,2700000);tx,ty=data("test",140,3100000)
    # Training-only native vector roundtrips plus a distinct transfer-development split.
    def native_split(count,start):
        xs=[];ys=[]
        for i,label in enumerate(LABELS):
            for j in range(count):
                arr,_=dxf_transfer(label,start+10000*i+j)
                xs.append(arr);ys.append(i)
        return np.stack(xs)[:,None,:,:],np.asarray(ys,dtype=np.int64)
    nx,ny=native_split(90,3900000);ndx,ndy=native_split(35,4700000)
    x=np.concatenate((x,nx));y=np.concatenate((y,ny))
    dx=np.concatenate((dx,ndx));dy=np.concatenate((dy,ndy))
    transfer=[];transfer_y=[];hashes=[]
    for i,label in enumerate(LABELS):
        for j in range(35):
            arr,h=dxf_transfer(label,5500000+10000*i+j)
            transfer.append(arr);transfer_y.append(i);hashes.append(h)
    vx=np.stack(transfer)[:,None,:,:];vy=np.array(transfer_y,dtype=np.int64)
    tensors=lambda a,b:(torch.from_numpy(a),torch.from_numpy(b))
    trainx,trainy=tensors(x,y)
    model=nn.Sequential(nn.Conv2d(1,16,3,padding=1),nn.BatchNorm2d(16),nn.ReLU(),nn.MaxPool2d(2),
        nn.Conv2d(16,32,3,padding=1),nn.BatchNorm2d(32),nn.ReLU(),nn.MaxPool2d(2),
        nn.Conv2d(32,48,3,padding=1),nn.ReLU(),nn.MaxPool2d(2),nn.Flatten(),
        nn.Linear(48*4*4,96),nn.ReLU(),nn.Dropout(.15),nn.Linear(96,len(LABELS)))
    optimizer=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.0002)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=45)
    def probs(data):
        model.eval()
        with torch.no_grad():return torch.softmax(model(torch.from_numpy(data)),dim=1).numpy()
    def metric(prob,truth,threshold=None):
        pred=prob.argmax(1);maxp=prob.max(1)
        accepted=(pred!=LABELS.index("unknown"))
        if threshold is not None:
            accepted&=np.asarray([p>=threshold.get(LABELS[int(k)],1.1) for p,k in zip(maxp,pred)])
        n=int(accepted.sum());correct=int((pred==truth).sum())
        return {"count":len(truth),"correct":correct,"accuracy":correct/len(truth),
            "macro_f1":float(f1_score(truth,pred,average="macro",zero_division=0)),
            "confusion":confusion_matrix(truth,pred,labels=list(range(len(LABELS)))).tolist(),
            "accepted":n,"accepted_correct":int(((pred==truth)&accepted).sum()),
            "accepted_precision":float((pred[accepted]==truth[accepted]).mean()) if n else None,
            "known_coverage":float(accepted[truth!=LABELS.index("unknown")].mean()),
            "unknown_false_accepts":int((accepted&(truth==LABELS.index("unknown"))).sum())}
    history=[];best=None
    for epoch in range(1,46):
        model.train()
        for idx in torch.randperm(len(trainy)).split(64):
            optimizer.zero_grad();loss=nn.functional.cross_entropy(model(trainx[idx]),trainy[idx],weight=torch.tensor([1.,1.15,1.,1.,1.15,1.15,2.]))
            if not torch.isfinite(loss):raise ValueError("Nonfinite training loss")
            loss.backward();optimizer.step()
        scheduler.step()
        if epoch%5==0:
            dev=metric(probs(dx),dy)
            history.append({"epoch":epoch,"accuracy":dev["accuracy"],"macro_f1":dev["macro_f1"]})
            print("CAD SYMBOL DEV "+json.dumps(history[-1]),flush=True)
            if best is None or dev["macro_f1"]>best[0]:
                best=(dev["macro_f1"],epoch,{k:v.detach().cpu().clone() for k,v in model.state_dict().items()})
            if dev["accuracy"]==1:break
    model.load_state_dict(best[2])
    dp=probs(dx);threshold={}
    pred=dp.argmax(1);conf=dp.max(1)
    for i,label in enumerate(LABELS):
        if label=="unknown":continue
        threshold[label]=1.1
        for t in np.arange(.50,.999,.002):
            accepted=(pred==i)&(conf>=t)
            if accepted.sum()>=25 and (dy[accepted]==i).mean()>=.98 and not (dy[accepted]==LABELS.index("unknown")).any():
                threshold[label]=float(t);break
    report={"training_count":len(y),"development_count":len(dy),"test_count":len(ty),"labels":list(LABELS),
        "selected_epoch":best[1],"development_checkpoints":history,"threshold":threshold,
        "development":metric(dp,dy,threshold),"test":metric(probs(tx),ty,threshold),"dxf_transfer":metric(probs(vx),vy,threshold),
        "source_hashes":hashes,"scope":"Original procedural isolated crops and independently rasterized original native DXF symbol line fixtures, not field-verified real drawing recognition or full-sheet detection.",
        "production_approved":False}
    report["bounded_synthetic_gate_met"]=all(report[k]["accepted_precision"] is not None and report[k]["accepted_precision"]>=.98 and report[k]["known_coverage"]>=.6 and report[k]["unknown_false_accepts"]==0 for k in ("test","dxf_transfer"))
    args.output_dir.mkdir(parents=True,exist_ok=True)
    save_file({k:v.contiguous() for k,v in model.state_dict().items()},str(args.output_dir/"cad_symbol_cnn.safetensors"))
    (args.output_dir/"cad_symbol_evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("CAD SYMBOL EVALUATION "+json.dumps({k:v for k,v in report.items() if k!="source_hashes"}),flush=True)

if __name__=="__main__":main()
