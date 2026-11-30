"""Pinned public GNI coursework; no customer data or raw model redistribution.
2025 assignments share a design brief: never call random object splits independent.
2026 course projects are reserved entirely for external-course evaluation.
"""
import hashlib,zipfile,io,json,random,os,tempfile
from pathlib import Path
from collections import Counter
import ifcopenshell
SOURCE="https://zenodo.org/records/19722012"
ATTRIBUTION="Wang, Zijian; Fuchs, Stefan; Wu, Jiabin; Esser, Sebastian; Wrabel, Tamira; Borrmann, André (2026). GNI BIM Dataset, TUM Georg Nemetschek Institute. DOI 10.5281/zenodo.19722012. CC BY 4.0."
MD5={"train":"bab737c3cfb3ff0443f1cc43355b589c","external":"bc4bfb90313162c68a3ec4e24a0d33cf"}
CLASSES={"WALL":"IfcWall","COLUMN":"IfcColumn","DOOR":"IfcDoor","WINDOW":"IfcWindow"}
def load_models(archive,split,limit):
    h=hashlib.md5();sha=hashlib.sha256()
    with open(archive,"rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block);sha.update(block)
    if h.hexdigest()!=MD5[split]:raise ValueError("GNI archive checksum mismatch")
    print("SOURCE",split,sha.hexdigest(),flush=True)
    with zipfile.ZipFile(archive) as z:
        eligible=sorted([m for m in z.infolist() if m.filename.lower().endswith(".ifc") and 1000<m.file_size<=64*1024*1024],key=lambda m:hashlib.sha256(m.filename.encode()).hexdigest())
        print("ARCHIVE",split,"eligible",len(eligible),"selected",min(limit,len(eligible)),flush=True)
        for item in eligible[:limit]:
            data=z.read(item)
            digest=hashlib.sha256(data).hexdigest()
            try:
                with tempfile.TemporaryDirectory(prefix="gni-") as d:
                    p=Path(d)/"sample.ifc";p.write_bytes(data);model=ifcopenshell.open(str(p))
                    yield digest,model
            except Exception as e:print("SOURCE SKIP",split,digest[:12],type(e).__name__,flush=True)
def count_cases(model,digest):
    counts={k:len(model.by_type(v)) for k,v in CLASSES.items()}
    counts.update({k:len(model.by_type(k)) for k in ("IfcSlab","IfcBeam","IfcSpace","IfcBuildingStorey")})
    counts={CLASSES.get(k,k):v for k,v in counts.items()}
    return {"source_sha256":digest,"schema":model.schema,"counts":counts}
