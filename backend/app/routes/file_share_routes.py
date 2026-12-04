"""Explicit file-level collaboration; never impersonate the project owner."""
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.routes.assignment_routes import rpc
from app.services.engineering_activity import record_engineering_activity
from app.services.import_service import _scan_and_validate, _scan_ifc_and_extract_metadata, MAX_DXF_BYTES, MAX_IFC_BYTES
from app.utils.storage_service import storage_service

router=APIRouter(prefix="/file-shares",tags=["Project file collaboration"])
class Grant(BaseModel):
    model_config=ConfigDict(extra="forbid")
    workspace_id:UUID
    project_id:UUID
    file_id:UUID
    member_id:UUID
    discipline:Literal["architecture","structural","mechanical","electrical","plumbing","site","other"]
    permission:Literal["view","review","edit"]
class Comment(BaseModel):
    model_config=ConfigDict(extra="forbid")
    body:str=Field(min_length=1,max_length=4000)

def safe(row):
    return {k:v for k,v in row.items() if k not in ("path","bucket","import_metadata","mime_type")}

async def access(actor,grant=None,limit=50,offset=0):
    return await rpc("krafzen_file_share_access",{"p_actor":actor,"p_share":grant,"p_limit":limit,"p_offset":offset})

async def required(actor,grant):
    rows=await access(actor,grant,1)
    if not rows:raise HTTPException(404,"Shared source not accessible")
    return rows[0]

def target(row):
    client,bucket,region=storage_service.resolve_target_bucket_and_client(None)
    prefix=f"{row['owner_id']}/{row['project_id']}/"
    expected=[prefix+folder+"/"+row["job_id"]+"/" for folder in ("imports","generated")]
    path=row["path"]
    if region!="global" or row["bucket"]!=bucket or not any(path.startswith(p) for p in expected) or any(part in ("","..",".") for part in path.split("/")) or "\\" in path:
        raise HTTPException(403,"Shared source storage scope is invalid")
    if not 0<int(row.get("size_bytes") or 0)<=(MAX_DXF_BYTES if row["file_type"]=="dxf" else MAX_IFC_BYTES):
        raise HTTPException(413,"Shared source exceeds file budget")
    return client,bucket

@router.get("/")
async def list_shares(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000),user=Depends(require_auth)):
    return [safe(r) for r in await access(user["user_id"],limit=limit,offset=offset)]

@router.post("/",status_code=201)
async def share(body:Grant,user=Depends(require_auth)):
    # Access is enforced atomically inside the invoker RPC, including exact
    # owner/project/file/membership and the specialist role's capability.
    actor=user["user_id"]
    rows=await rpc("krafzen_create_file_share",{"p_actor":actor,"p_workspace":str(body.workspace_id),"p_project":str(body.project_id),"p_file":str(body.file_id),"p_member":str(body.member_id),"p_discipline":body.discipline,"p_permission":body.permission})
    if not rows:raise HTTPException(403,"File share denied or already exists")
    row=rows[0]
    await record_engineering_activity(user,row,action="permissions.file_shared",entity_type="file_share",file_id=str(body.file_id),metadata={"grantee_id":str(body.member_id),"permission":body.permission,"discipline":body.discipline})
    return safe(await required(actor,row["id"]))

@router.delete("/{grant_id}")
async def revoke(grant_id:UUID,user=Depends(require_auth)):
    rows=await rpc("krafzen_revoke_file_share",{"p_actor":user["user_id"],"p_share":str(grant_id)})
    if not rows:raise HTTPException(404,"Owned active share not found")
    await record_engineering_activity(user,rows[0],action="permissions.file_share_revoked",entity_type="file_share",file_id=rows[0]["file_id"])
    return {"revoked":True}

@router.get("/{grant_id}/download")
async def download(grant_id:UUID,user=Depends(require_auth)):
    actor=user["user_id"];row=await required(actor,str(grant_id))
    client,bucket=target(row)
    raw=await run_in_threadpool(lambda:client.storage.from_(bucket).download(row["path"]))
    if not isinstance(raw,bytes) or len(raw)!=row["size_bytes"]:
        raise HTTPException(503,"Source byte identity unavailable")
    # Recheck live membership and scope after storage I/O; no transferable
    # signed URL exists that could outlive revocation.
    current=await required(actor,str(grant_id))
    if any(current[k]!=row[k] for k in ("file_id","path","bucket","size_bytes","source_version")):raise HTTPException(409,"Source changed")
    await record_engineering_activity(user,row,action="file.shared_downloaded",entity_type="file_share",file_id=row["file_id"])
    return Response(content=raw,media_type="application/octet-stream",headers={"Content-Disposition":f'attachment; filename="shared-{row["file_id"]}.{row["file_type"]}"',"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Source-SHA256":sha256(raw).hexdigest()})

@router.get("/{grant_id}/history")
async def history(grant_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000),user=Depends(require_auth)):
    key=str(grant_id);actor=user["user_id"];await required(actor,key)
    comments=await run_in_threadpool(lambda:db.table("project_file_share_comments").select("*").eq("share_id",key).order("created_at",desc=True).order("id",desc=True).range(offset,offset+limit-1).execute())
    revisions=await run_in_threadpool(lambda:db.table("project_file_share_revisions").select("*").eq("share_id",key).order("created_at",desc=True).order("id",desc=True).range(offset,offset+limit-1).execute())
    await required(actor,key)
    return {"comments":comments.data or [],"revisions":revisions.data or []}

@router.post("/{grant_id}/comments",status_code=201)
async def comment(grant_id:UUID,body:Comment,user=Depends(require_auth)):
    if not body.body.strip():raise HTTPException(422,"Comment required")
    actor=user["user_id"];row=await required(actor,str(grant_id))
    saved=await rpc("krafzen_add_share_comment",{"p_actor":actor,"p_share":str(grant_id),"p_body":body.body})
    if not saved:raise HTTPException(403,"Review permission required")
    item=saved[0]
    await record_engineering_activity(user,item,action="review.shared_file_comment",entity_type="file_share_comment",file_id=row["file_id"],project_id=row["project_id"])
    return item

@router.post("/{grant_id}/revisions",status_code=201)
async def submit(grant_id:UUID,upload:UploadFile=File(...),user=Depends(require_auth)):
    actor=user["user_id"];key=str(grant_id)
    try:
        row=await required(actor,key)
        if not row["can_edit"]:raise HTTPException(403,"Current edit permission required")
        client,bucket=target(row);ext=row["file_type"];name=upload.filename or ""
        if not name.lower().endswith("."+ext) or len(name)>250 or "/" in name or "\\" in name:
            raise HTTPException(415,"Revision must use the shared source format")
        cap=MAX_DXF_BYTES if ext=="dxf" else MAX_IFC_BYTES
        raw=await upload.read(cap+1)
        if not raw:raise HTTPException(422,"Revision is empty")
        if len(raw)>cap:raise HTTPException(413,"Revision exceeds file budget")
        if ext=="dxf":
            if raw.startswith(b"AutoCAD Binary DXF") or b"\x00" in raw[:1024]:raise HTTPException(415,"ASCII DXF required")
            await run_in_threadpool(_scan_and_validate,raw);meta={"type":"cad","format":"dxf"}
        else:
            meta=await run_in_threadpool(_scan_ifc_and_extract_metadata,raw)
        meta={**meta,"malware_scan_completed":True,"stored_sha256":sha256(raw).hexdigest(),"professional_review_required":True}
        current=await required(actor,key)
        if not current["can_edit"]:raise HTTPException(403,"Edit permission revoked")
        new_id=str(uuid4());path=f"{row['owner_id']}/{row['project_id']}/imports/{row['job_id']}/shared_{new_id}.{ext}"
        mime="application/dxf" if ext=="dxf" else "application/x-step"
        await run_in_threadpool(lambda:client.storage.from_(bucket).upload(path,raw,{"content-type":mime,"upsert":"false"}))
        # Do not delete an object on an ambiguous network/DB failure: the
        # transaction may have committed. A clean denial is safe to clean up.
        records=await rpc("krafzen_submit_shared_revision",{"p_actor":actor,"p_share":key,"p_new_file":new_id,"p_name":name,"p_bucket":bucket,"p_path":path,"p_size":len(raw),"p_mime":mime,"p_metadata":meta})
        if not records:
            await run_in_threadpool(lambda:client.storage.from_(bucket).remove([path]))
            raise HTTPException(403,"Edit permission or source changed before revision commit")
        saved=records[0]
        await record_engineering_activity(user,saved,action="revision.shared_file_submitted",entity_type="file",file_id=saved["id"],metadata={"share_id":key,"source_file_id":row["file_id"],"source_file_version":row["source_version"]})
        return safe(saved)
    finally:
        await upload.close()
