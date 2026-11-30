"""Private per-account CAD presets and normalized avatars; no public storage or external image relay."""
import base64
import io
import tempfile
from pathlib import Path
from datetime import datetime,timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from PIL import Image, ImageOps, ImageDraw, ImageFont, UnidentifiedImageError
from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.routes.cad_generation_routes import OpeningRequest
from app.services.parametric_cad_service import build_room_dxf
from app.services.import_service import _scan_file

router=APIRouter(tags=["Personal design assets"])
MAX_UPLOAD=2*1024*1024
COLORS={"teal":"#115e59","blue":"#1e40af","violet":"#5b21b6","slate":"#334155"}

class RoomSpec(BaseModel):
    model_config=ConfigDict(extra="forbid")
    room_name:str=Field(min_length=1,max_length=80)
    exterior_width_m:float=Field(ge=1,le=100,allow_inf_nan=False)
    exterior_length_m:float=Field(ge=1,le=100,allow_inf_nan=False)
    wall_thickness_m:float=Field(gt=0,le=5,allow_inf_nan=False)
    openings:list[OpeningRequest]=Field(default_factory=list,max_length=2)

class TemplateBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name:str=Field(min_length=1,max_length=80)
    category:Literal["residential","commercial","industrial","other"]
    spec:RoomSpec

class Initials(BaseModel):
    model_config=ConfigDict(extra="forbid")
    text:str=Field(pattern=r"^[A-Za-z0-9]{1,3}$")
    color:Literal["teal","blue","violet","slate"]

def _validate_template(body):
    name=body.name.strip()
    if not name or any(ord(c)<32 for c in name):
        raise HTTPException(422,"Enter a valid template name")
    spec=body.spec.model_dump()
    if len({o["kind"] for o in spec["openings"]})!=len(spec["openings"]):
        raise HTTPException(422,"At most one door and one window are supported by the CAD Room form")
    try:
        _,geometry=build_room_dxf(name=spec["room_name"],width_m=spec["exterior_width_m"],
            length_m=spec["exterior_length_m"],wall_thickness_m=spec["wall_thickness_m"],openings=spec["openings"])
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    return {"name":name,"category":body.category,"spec":{**spec,"room_name":geometry["room_name"],"openings":geometry["openings"]},
            "updated_at":datetime.now(timezone.utc).isoformat()}

async def _db(query):
    try:
        result=await run_in_threadpool(lambda:query().execute())
        if result.data is None:raise RuntimeError("No database response")
        return result.data
    except HTTPException:raise
    except Exception as exc:
        if getattr(exc,"code",None)=="23505":raise HTTPException(409,"A template with this name already exists") from exc
        raise HTTPException(503,"Private asset storage unavailable") from exc

TEMPLATE_FIELDS="id,name,category,spec,updated_at"

@router.get("/templates")
async def list_templates(offset:int=Query(0,ge=0,le=10000),user=Depends(require_auth)):
    rows=await _db(lambda:db.table("room_templates").select(TEMPLATE_FIELDS).eq("user_id",user["user_id"]).order("updated_at",desc=True).order("id").range(offset,offset+50))
    return {"templates":rows[:50],"has_more":len(rows)>50}

@router.get("/templates/{template_id}")
async def read_template(template_id:UUID,user=Depends(require_auth)):
    rows=await _db(lambda:db.table("room_templates").select(TEMPLATE_FIELDS).eq("user_id",user["user_id"]).eq("id",str(template_id)).limit(1))
    if not rows:raise HTTPException(404,"Template not found")
    return rows[0]

@router.post("/templates",status_code=201)
async def create_template(body:TemplateBody,user=Depends(require_auth)):
    item=await run_in_threadpool(_validate_template,body)
    rows=await _db(lambda:db.table("room_templates").insert({"user_id":user["user_id"],**item}))
    if not rows:raise HTTPException(503,"Template was not saved")
    return {k:rows[0][k] for k in TEMPLATE_FIELDS.split(",")}

@router.put("/templates/{template_id}")
async def update_template(template_id:UUID,body:TemplateBody,user=Depends(require_auth)):
    item=await run_in_threadpool(_validate_template,body)
    rows=await _db(lambda:db.table("room_templates").update(item).eq("user_id",user["user_id"]).eq("id",str(template_id)))
    if not rows:raise HTTPException(404,"Template not found")
    return {k:rows[0][k] for k in TEMPLATE_FIELDS.split(",")}

@router.delete("/templates/{template_id}")
async def delete_template(template_id:UUID,user=Depends(require_auth)):
    rows=await _db(lambda:db.table("room_templates").delete().eq("user_id",user["user_id"]).eq("id",str(template_id)))
    if not rows:raise HTTPException(404,"Template not found")
    return {"deleted":True}

def _png(im):
    buf=io.BytesIO()
    im.save(buf,format="PNG")
    result=base64.b64encode(buf.getvalue()).decode("ascii")
    if len(result)>400000:raise HTTPException(422,"Normalized image exceeds storage limit")
    return result

def _photo(data,mime):
    expected={"image/png":"PNG","image/jpeg":"JPEG","image/webp":"WEBP"}
    with tempfile.TemporaryDirectory(prefix="krafzen-avatar-") as folder:
        path=Path(folder)/"upload"
        path.write_bytes(data)
        _scan_file(path)
        try:
            with Image.open(path) as im:
                if im.format!=expected[mime] or getattr(im,"n_frames",1)!=1 or im.width*im.height>4_000_000 or min(im.size)<16:
                    raise ValueError("Unsupported format, frame count or image size")
                im.load()
                rgb=ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"),(256,256),method=Image.Resampling.LANCZOS)
                # New pixel-only image; strip EXIF, ICC, comments and other metadata.
                clean=Image.new("RGB",(256,256))
                clean.paste(rgb)
                return _png(clean)
        except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError) as exc:
            raise HTTPException(422,"Invalid or unsupported profile image") from exc

def _initials(body):
    im=Image.new("RGB",(256,256),COLORS[body.color])
    draw=ImageDraw.Draw(im)
    font=ImageFont.load_default(size=76)
    draw.text((128,128),body.text.upper(),font=font,fill="white",anchor="mm")
    return _png(im)

async def _save_avatar(user,encoded,kind):
    rows=await _db(lambda:db.table("profile_avatars").upsert({"user_id":user["user_id"],"image_base64":encoded,
       "kind":kind,"updated_at":datetime.now(timezone.utc).isoformat()},on_conflict="user_id"))
    if not rows:raise HTTPException(503,"Avatar was not saved")
    return {"saved":True}

@router.get("/users/avatar")
async def get_avatar(user=Depends(require_auth)):
    rows=await _db(lambda:db.table("profile_avatars").select("image_base64,kind").eq("user_id",user["user_id"]).limit(1))
    return Response(content=base64.b64decode(rows[0]["image_base64"]),media_type="image/png",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"}) if rows else Response(status_code=204,headers={"Cache-Control":"private, no-store"})

@router.put("/users/avatar/initials")
async def create_initials(body:Initials,user=Depends(require_auth)):
    return await _save_avatar(user,await run_in_threadpool(_initials,body),"initials")

@router.put("/users/avatar")
async def upload_avatar(request:Request,user=Depends(require_auth)):
    mime=request.headers.get("content-type","").split(";")[0].lower()
    if mime not in ("image/png","image/jpeg","image/webp"):raise HTTPException(415,"PNG, JPEG or WebP only")
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>MAX_UPLOAD:raise HTTPException(413,"Maximum upload size is 2 MiB")
        data.extend(chunk)
    if not data:raise HTTPException(422,"Empty image")
    return await _save_avatar(user,await run_in_threadpool(_photo,bytes(data),mime),"photo")

@router.delete("/users/avatar")
async def delete_avatar(user=Depends(require_auth)):
    await _db(lambda:db.table("profile_avatars").delete().eq("user_id",user["user_id"]))
    return {"deleted":True}
