"""Acquire independent historical measured sheets with explicit item rights evidence.
Catalog-derived sheet categories only, not component-level annotations. No fake labels.
Original source bytes and metadata are preserved for independent human annotation.
"""
import argparse,hashlib,io,json,re,time
from pathlib import Path
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup
from PIL import Image

# Individually inspected catalog records, not copied photographs.
SEEDS={
 "ny2082.sheet.00002a":"plan","pa0668.sheet.00004a":"plan","sc0143.sheet.00003a":"plan",
 "ca0212.sheet.00003a":"plan","dc0014.sheet.00004a":"plan",
 "pa1690.sheet.00009a":"elevation","dc0170.sheet.00004a":"elevation",
 "ca3305.sheet.00012a":"elevation","mt0414.sheet.00005a":"elevation",
 "dc0261.sheet.00020a":"elevation",
 "wa0040.sheet.00002a":"mixed","dc1041.sheet.00006a":"mixed",
 "il0039.sheet.00005a":"mixed","ny2081.sheet.00002a":"mixed",
 "nv0412.sheet.00001a":"mixed","co0133.sheet.00003a":"mixed",
}
ROOT="https://www.loc.gov/pictures/item/"
RIGHTS="https://www.loc.gov/rr/print/res/114_habs.html"
UA={"User-Agent":"Krafzen-AEC research data acquisition (bounded educational benchmark)"}
def fetch(url,cap):
    p=urlparse(url)
    if p.scheme!="https" or p.hostname not in {"www.loc.gov","cdn.loc.gov","tile.loc.gov"}:raise ValueError("Not a Library of Congress URL")
    with requests.get(url,headers=UA,stream=True,timeout=(15,45)) as r:
        r.raise_for_status()
        if urlparse(r.url).hostname not in {"www.loc.gov","cdn.loc.gov","tile.loc.gov"}:raise ValueError("Unexpected redirect")
        data=bytearray()
        for c in r.iter_content(65536):
            data.extend(c)
            if len(data)>cap:raise ValueError("Download limit exceeded")
        return bytes(data)

def acquire(item,label,out):
    page=ROOT+item+"/";raw=fetch(page,3*1024*1024)
    soup=BeautifulSoup(raw,"html.parser")
    text=" ".join(soup.stripped_strings)
    if "No known restrictions on images made by the U.S. Government" not in text:raise ValueError("Item rights advisory unavailable")
    title=soup.title.get_text(" ",strip=True) if soup.title else ""
    # Explicit catalog designation, no copied drawings admitted. Check the
    # actual title/creator section, not general explanatory copyright boilerplate.
    header=soup.find("h1");display=header.get_text(" ",strip=True) if header else title
    if re.search(r"photocopy|photographic copy|copied from|reproduced from",title+" "+display,re.I):raise ValueError("Potential third-party copied drawing")
    if "Creator(s)" not in text and "Creator" not in text:raise ValueError("Creator evidence unavailable")
    # Published advisory is conditional; retain provenance, do not assert
    # global public-domain status or use sheets for commercial training yet.
    urls=set(re.findall(r"https://cdn\.loc\.gov/[^\"'\s<>]+?v\.jpg",raw.decode("utf-8",errors="replace")))
    survey,_,sheet=item.split(".");sheet=sheet[:-1]
    urls=[u for u in urls if f"/{survey}/sheet/{sheet}v.jpg" in u]
    if len(urls)!=1:raise ValueError("No unambiguous published large image link")
    url=urls[0];data=fetch(url,12*1024*1024)
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        w,h=im.size
    if min(w,h)<500:raise ValueError("Insufficient scan resolution")
    sha=hashlib.sha256(data).hexdigest()
    (out/"images"/(item+".jpg")).write_bytes(data)
    (out/"catalog"/(item+".html")).write_bytes(raw)
    return {"id":item,"project_group":survey,"sheet_category":label,"label_source":"catalog title, weak sheet-level label only",
            "catalog_url":page,"image_url":url,"sha256":sha,"catalog_sha256":hashlib.sha256(raw).hexdigest(),"width":w,"height":h,
            "title":title,"rights_advisory":"No known restrictions on images made by the U.S. Government; images copied from other sources may be restricted.",
            "rights_url":RIGHTS,"attribution":"Library of Congress, Prints and Photographs Division, HABS/HAER/HALS",
            "rights_status":"conditional advisory; manual creator/provenance review required before commercial training",
            "annotation_status":"unannotated","allowed_for_commercial_training":False}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True,type=Path);a=p.parse_args()
    out=a.output_dir
    for sub in ("images","catalog"): (out/sub).mkdir(parents=True,exist_ok=True)
    rows=[];errors={};seen=set()
    for item,label in SEEDS.items():
        try:
            row=acquire(item,label,out)
            if row["sha256"] in seen:raise ValueError("Duplicate image")
            seen.add(row["sha256"]);rows.append(row)
        except (ValueError,requests.RequestException,OSError) as exc:
            errors[item]=str(exc)[:300]
        time.sleep(.5)
    # Produce an annotation intake with no generated answers, geometry, or
    # claimed professional validation. Coordinates are native image pixels.
    tasks=[{"source_id":r["id"],"source_sha256":r["sha256"],"width":r["width"],"height":r["height"],
            "sheet_category":r["sheet_category"],"reviewer":None,"independent_reviewer":None,
            "rights_confirmed":False,"objects":[],"dimensions":[],"review_status":"pending"} for r in rows]
    (out/"source_manifest.json").write_text(json.dumps({"sources":rows,"excluded":errors,"scope":"Acquisition of independent historical measured drawings for rights review and annotation. Catalog sheet categories are not object-level ground truth."},indent=2)+"\n")
    (out/"annotation_intake.jsonl").write_text("".join(json.dumps(t)+"\n" for t in tasks))
    print("HABS ACQUISITION "+json.dumps({"downloaded":len(rows),"groups":len({r["project_group"] for r in rows}),"categories":{k:sum(r["sheet_category"]==k for r in rows) for k in set(SEEDS.values())},"bytes":sum((out/"images"/(r["id"]+".jpg")).stat().st_size for r in rows),"excluded":errors,"object_annotations":0,"commercial_training_approved":0}),flush=True)
    if len(rows)<6:raise ValueError("Insufficient independently acquired drawings")
if __name__=="__main__":main()
