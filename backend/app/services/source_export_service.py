"""Source-preserving IFC/document export and explicit evidence bundles."""
from collections import Counter
from hashlib import sha256
from io import BytesIO, StringIO
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

import ezdxf

MAX_SOURCE=40*1024*1024
MAX_PACKAGE=48*1024*1024

def inspect_source(raw,kind):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_SOURCE:
        raise ValueError("Invalid source bytes")
    if kind=="ifc":
        if not raw.lstrip().startswith(b"ISO-10303-21;") or b"END-ISO-10303-21;" not in raw[-256:]:
            raise ValueError("Invalid IFC envelope")
        with tempfile.TemporaryDirectory(prefix="krafzen-export-ifc-") as folder:
            path=Path(folder)/"source.ifc";path.write_bytes(raw)
            run=subprocess.run([sys.executable,"-m","app.services.ifc_inspection",str(path)],
                capture_output=True,timeout=90,check=False,
                env={k:v for k,v in os.environ.items() if k in ("PATH","PYTHONPATH","LANG","LC_ALL")})
            if run.returncode or len(run.stdout)>2*1024*1024:
                raise ValueError("IFC parser rejected source")
            result=json.loads(run.stdout)
            if result.get("type")!="ifc":raise ValueError("Invalid IFC inspection")
            return result
    if kind=="dxf":
        if raw.startswith(b"AutoCAD Binary DXF") or b"\x00" in raw[:1024]:
            raise ValueError("ASCII DXF required")
        try: decoded=raw.decode("utf-8-sig")
        except UnicodeDecodeError:decoded=raw.decode("cp1252")
        doc=ezdxf.read(StringIO(decoded))
        counts=Counter()
        for i,e in enumerate(doc.modelspace(),1):
            if i>50000:raise ValueError("DXF exceeds entity budget")
            counts[(e.dxftype(),e.dxf.layer)]+=1
        if not counts:raise ValueError("Empty DXF")
        return {"type":"dxf","insunits":int(doc.units),"entity_count":sum(counts.values()),
            "entity_layer_counts":[{"entity_type":k[0],"layer":k[1],"count":v} for k,v in sorted(counts.items())],
            "geometry_validated":False}
    if kind=="pdf":
        if not raw.startswith(b"%PDF-"):raise ValueError("Invalid PDF")
        from pypdf import PdfReader
        reader=PdfReader(BytesIO(raw),strict=True)
        if reader.is_encrypted or not 1<=len(reader.pages)<=200:raise ValueError("Unsupported PDF")
        return {"type":"pdf","page_count":len(reader.pages)}
    raise ValueError("Unsupported source type")

def _cell(value):
    # Neutralize spreadsheet formula injection from untrusted CAD/IFC names.
    if isinstance(value,str) and (value.lstrip().startswith(("=","+","-","@")) or value.startswith(("\t","\r","\n"))):
        return "'"+value
    return value

def build_source_artifact(raw,kind,output,*,project_id,file_id,version,inspection):
    if inspection.get("type")!=kind or not isinstance(version,int) or version<1:raise ValueError("Invalid source evidence")
    manifest={"schema":"krafzen_source_export_v1","project_id":project_id,"source_file_id":file_id,
        "source_version":version,"source_format":kind,"source_sha256":sha256(raw).hexdigest(),
        "source_size_bytes":len(raw),"inspection":inspection,"engineering_accuracy_verified":False,
        "requires_professional_review":True,"native_rvt_generated":False}
    encoded=json.dumps(manifest,sort_keys=True,ensure_ascii=False,allow_nan=False,indent=2).encode()
    if output==kind:return raw,manifest
    if output=="json":return encoded,manifest
    if output=="csv":
        stream=StringIO(newline="");writer=csv.writer(stream)
        writer.writerow(["project_id","source_file_id","source_version","source_sha256","record_type","entity_or_set","layer_or_quantity","unit","value","item_count"])
        prefix=[project_id,file_id,version,manifest["source_sha256"]]
        if kind=="dxf":
            for row in inspection["entity_layer_counts"]:
                writer.writerow(prefix+["entity_count",row["entity_type"],_cell(row["layer"]),"count",row["count"],row["count"]])
        elif kind=="ifc":
            for name,count in inspection["entity_counts"].items():
                writer.writerow(prefix+["entity_count",_cell(name),"","count",count,count])
            for row in inspection["declared_quantities"]:
                writer.writerow(prefix+["declared_quantity",_cell(row["set"]),_cell(row["name"]),_cell(row["unit"]),row["sum_raw"],row["item_count"]])
        else:writer.writerow(prefix+["page_count","","","count",inspection["page_count"],inspection["page_count"]])
        return stream.getvalue().encode("utf-8"),manifest
    if output in ("zip","revit_package"):
        if output=="revit_package" and kind!="ifc":raise ValueError("Revit exchange requires actual IFC")
        stream=BytesIO()
        with ZipFile(stream,"w",compression=ZIP_DEFLATED,compresslevel=3) as z:
            z.writestr("source."+kind,raw);z.writestr("manifest.json",encoded)
            if output=="revit_package":z.writestr("README.txt","IFC exchange package. Open/import source.ifc using a licensed compatible Revit installation. No native RVT is included; conversion fidelity is not certified.\n")
        result=stream.getvalue()
        if not 0<len(result)<=MAX_PACKAGE:raise ValueError("Export package exceeds size budget")
        with ZipFile(BytesIO(result)) as z:
            if z.testzip() is not None or sha256(z.read("source."+kind)).hexdigest()!=manifest["source_sha256"]:
                raise ValueError("Package integrity failure")
        return result,manifest
    raise ValueError("Unsupported source/output pair")
