"""Reject inconsistent or incomplete saved PDF comparison reports."""
from string import hexdigits
from math import isfinite

def validate_pdf_result(result):
    def valid_hash(value):
        return isinstance(value,str) and len(value)==64 and all(c in hexdigits for c in value)
    if not all(valid_hash(result.get(k)) for k in ("source_hash_sha256","revised_hash_sha256")):
        raise ValueError("Missing PDF source hashes")
    a,b = result.get("original_page_count"),result.get("revised_page_count")
    if any(type(n) is not int or not 1<=n<=25 for n in (a,b)):
        raise ValueError("Invalid saved PDF page counts")
    pages=result.get("pages")
    if not isinstance(pages,list) or len(pages)!=max(a,b):
        raise ValueError("Invalid saved PDF page evidence")
    counts={"added_count":0,"removed_count":0,"changed_count":0,"unchanged_count":0}
    for i,p in enumerate(pages,1):
        if not isinstance(p,dict) or p.get("page")!=i:
            raise ValueError("Invalid saved PDF page index")
        status=p.get("status")
        expected="added_page" if i>a else "removed_page" if i>b else None
        if expected and status!=expected or not expected and status not in ("changed","unchanged","page_size_changed"):
            raise ValueError("Invalid saved PDF page status")
        if status in ("changed","unchanged"):
            size=p.get("rendered_size")
            if not isinstance(size,list) or len(size)!=2 or any(type(n) is not int or not 1<=n<=1601 for n in size):
                raise ValueError("Invalid raster size")
            n=p.get("changed_pixels")
            fraction=p.get("changed_fraction")
            if type(n) is not int or not 0<=n<=size[0]*size[1] or (n==0)!=(status=="unchanged") or type(fraction) not in (int,float) or not isfinite(fraction) or abs(fraction-n/(size[0]*size[1]))>1e-9:
                raise ValueError("Inconsistent raster counts")
            box=p.get("difference_bbox_pixels")
            if n==0 and box is not None or n>0 and (not isinstance(box,list) or len(box)!=4 or any(type(v) is not int for v in box) or not (0<=box[0]<box[2]<=size[0] and 0<=box[1]<box[3]<=size[1])):
                raise ValueError("Invalid raster bounding box")
        counts[{"added_page":"added_count","removed_page":"removed_count","changed":"changed_count","page_size_changed":"changed_count","unchanged":"unchanged_count"}[status]]+=1
    if any(type(result.get(k)) is not int or result[k]!=v for k,v in counts.items()) or result.get("requires_professional_review") is not True or result.get("comparison_complete") is not False or not isinstance(result.get("limitations"),str):
        raise ValueError("Inconsistent PDF comparison summary")
