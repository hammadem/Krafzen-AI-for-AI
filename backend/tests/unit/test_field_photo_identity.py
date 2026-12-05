from copy import deepcopy
from hashlib import sha256
import pytest
from app.services.field_photo_identity import validate_photo_record, validate_photo_bytes

RAW=b"stored photo example"
INSPECTION={"id":"inspection","project_id":"project","created_by":"user"}
PHOTO={"inspection_id":"inspection","project_id":"project","created_by":"user",
       "bucket":"private","mime_type":"image/jpeg","size_bytes":len(RAW),
       "path":"user/project/field/inspection/photo_"+"a"*32+".jpg",
       "source_metadata":{"stored_sha256":sha256(RAW).hexdigest(),"stored_bytes":len(RAW),
                          "malware_scan_completed":True,"exif_gps_removed":True}}

def test_valid_bound_photo():
    path,meta=validate_photo_record(PHOTO,INSPECTION,"user","private","global")
    assert path==PHOTO["path"]
    validate_photo_bytes(RAW,meta)

@pytest.mark.parametrize("key,value",[
    ("project_id","different"),("inspection_id","different"),("created_by","different"),
    ("bucket","other"),("mime_type","image/png"),("size_bytes",True),
    ("size_bytes",len(RAW)+1),("path","user/project/field/inspection/../bad.jpg"),
    ("path","user/project/field/inspection/photo_"+"a"*32+".jpg/extra.jpg")])
def test_reject_invalid_photo_record(key,value):
    photo=deepcopy(PHOTO)
    photo[key]=value
    with pytest.raises(ValueError):
        validate_photo_record(photo,INSPECTION,"user","private","global")

@pytest.mark.parametrize("key,value",[
    ("stored_sha256","bad"),("stored_bytes",True),("stored_bytes",0),
    ("malware_scan_completed",False),("exif_gps_removed",False)])
def test_reject_unverified_metadata(key,value):
    photo=deepcopy(PHOTO)
    photo["source_metadata"][key]=value
    with pytest.raises(ValueError):
        validate_photo_record(photo,INSPECTION,"user","private","global")

def test_reject_other_region_and_tampered_bytes():
    with pytest.raises(ValueError):
        validate_photo_record(PHOTO,INSPECTION,"user","private","us")
    for raw in [RAW[:-1],b"x"*len(RAW)]:
        with pytest.raises(ValueError):
            validate_photo_bytes(raw,PHOTO["source_metadata"])
