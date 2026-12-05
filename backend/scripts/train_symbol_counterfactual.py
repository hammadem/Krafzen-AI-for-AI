"""Original synthetic paired architectural symbols; experimental only."""
import argparse,hashlib,json,math,random
from pathlib import Path
import numpy as np
import PIL,skimage,sklearn
from PIL import Image,ImageDraw,ImageFilter
from skimage.feature import hog
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
CLASSES=('door','wall','window')
SEEDS={'train':195127,'dev':35491,'test':734827}
COUNTS={'train':2400,'dev':300,'test':300}
def group(seed,split):
    r=random.Random(seed)
    bg=r.randint(225,255);ink=r.randint(0,80);thick=r.randint(2,5)
    y=r.randint(26,38);cx=r.randint(28,36);gap=r.randint(16,25)
    x0=cx-gap//2;x1=x0+gap;flip=r.choice((-1,1));quadrant=r.randrange(4)
    angle=r.uniform(-10,10)
    blur=r.uniform(0,1.0)
    offset=r.randint(5,13);side=r.choice((-1,1))
    noise=np.random.default_rng(seed).normal(0,r.uniform(0,5),(64,64))
    base=Image.new('L',(128,128),bg);d=ImageDraw.Draw(base)
    for j in range(r.randint(1,3)):
        xx=r.choice((r.randint(0,12),r.randint(52,63)))
        d.line([(2*xx,0),(2*xx,128)],fill=ink,width=thick)
    d.line([(0,2*(y+side*offset)),(18,2*(y+side*offset))],fill=ink,width=thick)
    for label in CLASSES:
        im=base.copy();d=ImageDraw.Draw(im)
        def line(a,b,w=thick):d.line([(2*a[0],2*a[1]),(2*b[0],2*b[1])],fill=ink,width=w*2)
        if label=='wall':line((0,y),(63,y))
        else:
            line((0,y),(x0,y));line((x1,y),(63,y))
            if label=='window':
                line((x0,y-2),(x1,y-2),1);line((x0,y+2),(x1,y+2),1)
                line((x0,y-3),(x0,y+3),1);line((x1,y-3),(x1,y+3),1)
            else:
                line((x0,y),(x0,y+flip*gap),1)
                pts=[(2*(x0+gap*math.cos(math.pi*i/64)),2*(y+flip*gap*math.sin(math.pi*i/64))) for i in range(33)]
                d.line(pts,fill=ink,width=2)
        im=im.rotate(90*quadrant+angle,resample=Image.Resampling.BICUBIC,fillcolor=bg)
        im=im.resize((64,64),Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(blur))
        yield label,np.clip(np.asarray(im,dtype=float)+noise,0,255).astype(np.uint8)
def features(im):
    return hog(im,orientations=9,pixels_per_cell=(8,8),cells_per_block=(2,2),block_norm='L2-Hys',feature_vector=True)
def split_rows(split):
    rng=random.Random(SEEDS[split]);rows=[];labels=[];ids=[];pixels=[]
    for index in range(COUNTS[split]):
        seed=rng.randrange(2**32)
        for label,image in group(seed,split):
            rows.append(features(image));labels.append(label);ids.append(seed);pixels.append(image)
    return np.asarray(rows),np.asarray(labels),np.asarray(ids),np.asarray(pixels)
def digest(b):return hashlib.sha256(b).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    data={s:split_rows(s) for s in SEEDS}
    pairs=[('train','dev'),('train','test'),('dev','test')]
    hashes={s:{digest(im.tobytes()) for im in d[3]} for s,d in data.items()}
    assert all(not(set(data[x][2])&set(data[y][2])) and not(hashes[x]&hashes[y]) for x,y in pairs)
    assert all(len(hashes[s])==len(data[s][1]) for s in SEEDS)
    X,y,_,_=data['train'];D,dy,_,_=data['dev'];T,ty,_,pixels=data['test']
    clf=LogisticRegression(C=2,max_iter=500,random_state=18231).fit(X,y)
    def score(probs,labels,threshold,eligible=None):
        pred=clf.classes_[probs.argmax(axis=1)];accepted=probs.max(axis=1)>=threshold
        if eligible is not None:accepted &= eligible
        correct=(pred==labels)&accepted;n=int(accepted.sum());c=int(correct.sum())
        return {'cases':len(labels),'accepted':n,'correct':c,'precision':c/n if n else 0,'coverage':n/len(labels),'unconditional_accuracy':c/len(labels),'all_three_correct_groups':int(correct.reshape(-1,3).all(axis=1).sum()),'group_count':len(labels)//3,'confusion_without_abstention':confusion_matrix(labels,pred,labels=clf.classes_).tolist(),'per_class':{k:{'total':int((labels==k).sum()),'accepted':int((accepted&(labels==k)).sum()),'correct':int((correct&(labels==k)).sum())} for k in clf.classes_}}
    dp=clf.predict_proba(D);dev_eligible=np.std(data['dev'][3],axis=(1,2))>=5;choices=[(score(dp,dy,t,dev_eligible),t) for t in (.5,.6,.7,.8,.85,.9,.95,.97,.99)]
    feasible=[(r,t) for r,t in choices if r['precision']>=.99 and r['coverage']>=.8]
    threshold=max(feasible,key=lambda p:(p[0]['coverage'],p[1]))[1] if feasible else 1.01
    test=score(clf.predict_proba(T),ty,threshold,np.std(pixels,axis=(1,2))>=5)
    blank=np.tile(features(np.full((64,64),240,dtype=np.uint8)),(len(ty),1));control=score(clf.predict_proba(blank),ty,threshold,np.zeros(len(ty),dtype=bool))
    model={'format':'synthetic_symbol_hog_logistic_v1','classes':clf.classes_.tolist(),'coef':clf.coef_.tolist(),'intercept':clf.intercept_.tolist(),'threshold':threshold,'image_size':[64,64],'minimum_input_std':5,'hog':{'orientations':9,'pixels_per_cell':[8,8],'cells_per_block':[2,2],'block_norm':'L2-Hys'},'scope':'Synthetic isolated wall/door/window crops only','production_approved':False}
    path=a.output_dir/'symbol_model.json';path.write_text(json.dumps(model,sort_keys=True,allow_nan=False)+'\n')
    restored=json.loads(path.read_text());logits=T@np.asarray(restored['coef']).T+np.asarray(restored['intercept']);logits-=logits.max(axis=1,keepdims=True);probs=np.exp(logits);probs/=probs.sum(axis=1,keepdims=True)
    parity=bool(np.allclose(probs,clf.predict_proba(T),rtol=1e-10,atol=1e-12));assert parity
    report={'versions':{'numpy':np.__version__,'pillow':PIL.__version__,'scikit_image':skimage.__version__,'scikit_learn':sklearn.__version__},'dataset':'original procedural counterfactual drawings','source':'generator in this script; no external assets','commercial_rights_status':'original generated examples; review model/library licenses before commercial distribution','counts':{s:len(d[1]) for s,d in data.items()},'seeds':SEEDS,'exact_duplicate_free':True,'classes':clf.classes_.tolist(),'selected_threshold':threshold,'development':score(dp,dy,threshold,dev_eligible),'test':test,'blank_control':control,'model_sha256':digest(path.read_bytes()),'model_bytes':path.stat().st_size,'reload_probability_parity':parity,'synthetic_gate_met':test['precision']>=.98 and test['coverage']>=.8 and control['accepted']==0,'external_release_gate_met':False,'scope':'Seed-disjoint original synthetic crops. External drawings, full-plan detection, field photos and professional review not evaluated.'}
    (a.output_dir/'evaluation.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    np.savez_compressed(a.output_dir/'test_crops.npz',images=pixels,labels=ty,layout_seeds=data['test'][2])
    print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':main()
