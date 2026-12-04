"""Actual bounded parallel customer API, storage and database restore acceptance.
Never use customer cloud infrastructure; configure() enforces loopback.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO,StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit,urlunsplit
import json,os,secrets,shutil,subprocess,time
import ezdxf,psycopg2,requests
from psycopg2 import sql
from reportlab.pdfgen import canvas
from verify_customer_acceptance import configure

def main():
    api,dsn,role,anon=configure()
    from fastapi.testclient import TestClient
    from app.main import app
    from supabase import create_client
    evidence=[]
    def note(kind,**values):
        evidence.append({"check":kind,**values})
        Path(os.environ["RESILIENCE_RESULT_FILE"]).write_text(json.dumps({"scope":"isolated synthetic QA, not production capacity","checks":evidence},indent=2))
        print("PASS: "+kind+" "+json.dumps(values),flush=True)
    def account():
        email="resilience-"+secrets.token_hex(8)+"@example.com"
        password=secrets.token_urlsafe(32)
        response=requests.post(api+"/auth/v1/admin/users",headers={"apikey":role,"Authorization":"Bearer "+role},json={"email":email,"password":password,"email_confirm":True},timeout=20)
        assert response.status_code in (200,201)
        uid=response.json()["id"]
        response=requests.post(api+"/auth/v1/token?grant_type=password",headers={"apikey":anon},json={"email":email,"password":password},timeout=20)
        assert response.status_code==200
        with psycopg2.connect(dsn) as con,con.cursor() as cur:
            cur.execute("""UPDATE public.user_subscriptions SET plan_name='starter',plan_tier='starter',billing_cycle='monthly',subscription_status='active',stripe_subscription_id=%s,plan_requests_total=50,plan_requests_remaining=50,plan_requests_reset_date=%s WHERE user_id=%s""",("qa-resilience-"+uid,datetime.now(timezone.utc)+timedelta(days=30),uid))
            assert cur.rowcount==1
        return uid,{"Authorization":"Bearer "+response.json()["access_token"]}
    users=[account() for _ in range(4)]
    doc=ezdxf.new("R2010");doc.header["$INSUNITS"]=4
    for i in range(8000):doc.modelspace().add_line((i%100*100,i//100*100),(i%100*100+80,i//100*100+60),dxfattribs={"layer":"A-QA"})
    buf=StringIO();doc.write(buf);drawing=buf.getvalue().encode()
    pdf=BytesIO();c=canvas.Canvas(pdf,pagesize=(400,300))
    for i in range(25):
        c.drawString(20,250,"Resilience fixture page "+str(i+1));c.rect(30,30,100+i,100);c.showPage()
    c.save();pdf_bytes=pdf.getvalue()
    def create_projects(pair):
        uid,headers=pair;out=[]
        with TestClient(app) as client:
            for i in range(3):
                r=client.post("/api/v1/projects/",headers=headers,json={"input_text":"Concurrent QA project "+str(i)})
                assert r.status_code==201,r.status_code
                pid=r.json()["id"]
                r=client.post("/api/v1/jobs/",headers=headers,json={"project_id":pid});assert r.status_code==201
                out.append((uid,headers,pid,r.json()["id"]))
        return out
    start=time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        groups=list(pool.map(create_projects,users))
    rows=[row for group in groups for row in group]
    assert len({r[2] for r in rows})==12
    note("parallel authenticated project and job creation",users=4,projects=12,elapsed_s=round(time.monotonic()-start,3))
    def upload(item):
        uid,headers,pid,jid= item
        index=next(i for i,u in enumerate(users) if u[0]==uid)
        raw=drawing if index%2==0 else pdf_bytes
        path="/api/v1/files/import-dxf" if index%2==0 else "/api/v1/files/import-document"
        name="large.dxf" if index%2==0 else "multipage.pdf"
        statuses=[]
        with TestClient(app) as client:
            for attempt in range(16):
                r=client.post(path,headers=headers,data={"job_id":jid},files={"upload":(name,raw,"application/octet-stream")})
                statuses.append(r.status_code)
                if r.status_code==201:
                    record=r.json();assert record["project_id"]==pid
                    assert record["import_metadata"]["malware_scan_completed"] is True
                    return item,record,raw,statuses
                assert r.status_code==429,r.status_code
                time.sleep(2+index*.2)
        raise RuntimeError("Retry budget exhausted")
    # One concurrent large upload for each independent authenticated user.
    start=time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:uploads=list(pool.map(upload,[g[0] for g in groups]))
    assert len({r[1]["id"] for r in uploads})==4
    note("concurrent actual scanned uploads and bounded busy retries",files=4,dxf_entities_per_drawing=8000,pdf_pages_per_document=25,status_sequences=[x[3] for x in uploads],elapsed_s=round(time.monotonic()-start,3))
    store=create_client(api,role)
    file_backups=[]
    with TestClient(app) as client:
        for item,record,raw,statuses in uploads:
            uid,headers,pid,jid=item
            result=client.get("/api/v1/files/"+record["id"],headers=headers);assert result.status_code==200
            other=next(h for u,h in users if u!=uid)
            assert client.get("/api/v1/files/"+record["id"],headers=other).status_code in (403,404)
            with psycopg2.connect(dsn) as con,con.cursor() as cur:
                cur.execute("SELECT bucket,path FROM public.files WHERE id=%s AND project_id=%s",(record["id"],pid))
                bucket,path=cur.fetchone()
            data=store.storage.from_(bucket).download(path)
            assert data==raw
            file_backups.append((bucket,path,data,sha256(data).hexdigest()))
    note("source persistence and tenant isolation",verified_files=len(file_backups),sha256=[x[3] for x in file_backups])
    # Real logical PostgreSQL backup and restore into a fresh disposable database.
    # Never drop or restore the active test database; the generated target is
    # removed only after verification. Use a matching/newer local pg_dump.
    with psycopg2.connect(dsn) as con,con.cursor() as cur:
        cur.execute("SHOW server_version_num");major=int(cur.fetchone()[0])//10000
    # Use clients matching the actual local server major; distro defaults
    # can be older than the native Supabase stack. Docker fallback executes
    # on the same isolated runner, with the actual server major.
    import re
    from urllib.parse import unquote
    candidates=[Path(f"/usr/lib/postgresql/{major}/bin/pg_dump"),Path(shutil.which("pg_dump") or "/nonexistent")]
    dump=next((p for p in candidates if p.is_file() and re.search(r"\\b"+str(major)+r"(?:\\.|\\b)",subprocess.check_output([str(p),"--version"],text=True)) and p.with_name("pg_restore").is_file()),None)
    parts=urlsplit(dsn)
    if parts.hostname not in ("127.0.0.1","localhost","::1"):
        raise RuntimeError("Backup target must be loopback")
    pg_env={**os.environ,"PGHOST":parts.hostname,"PGPORT":str(parts.port or 5432),
        "PGUSER":unquote(parts.username or ""),"PGPASSWORD":unquote(parts.password or ""),
        "PGDATABASE":parts.path.lstrip("/")}
    if not dump:
        subprocess.run(["docker","pull",f"postgres:{major}"],check=True,timeout=180)
    def pg_command(name,args,folder,database):
        env={**pg_env,"PGDATABASE":database}
        if dump:
            cmd=[str(dump.with_name(name)),*args]
        else:
            cmd=["docker","run","--rm","--network","host","--user",f"{os.getuid()}:{os.getgid()}",
                 "-v",f"{folder}:/backup","-e","PGHOST","-e","PGPORT","-e","PGUSER","-e","PGPASSWORD","-e","PGDATABASE",
                 f"postgres:{major}",name,*[arg.replace(str(folder),"/backup") for arg in args]]
        proc=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=180)
        if proc.returncode:
            error=proc.stderr
            if pg_env["PGPASSWORD"]:error=error.replace(pg_env["PGPASSWORD"],"[redacted]")
            raise RuntimeError(f"{name} failed ({proc.returncode}): {error[-3000:]}")
        return proc.stdout
    target="qa_restore_"+secrets.token_hex(6)
    parts=urlsplit(dsn);target_dsn=urlunsplit((parts.scheme,parts.netloc,"/"+target,"",""))
    with TemporaryDirectory(prefix="krafzen-local-backup-") as tmp:
        archive=Path(tmp)/"database.dump"
        pg_command("pg_dump",["--format=custom","--no-owner","--exclude-table-data=vault.secrets","--file",str(archive)],tmp,parts.path.lstrip("/"))
        # Managed Vault key custody is outside this application-data drill.
        # Never treat ciphertext restoration as verified secret recovery.
        assert archive.stat().st_size>0
        con=psycopg2.connect(dsn);con.autocommit=True
        try:
            with con.cursor() as cur:cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(target)))
            try:
                # Provider-owned extension functions cannot be re-granted by the
                # application database administrator. Exclude only extension ACLs;
                # retain application schema ACLs, constraints, RLS and table data.
                toc=pg_command("pg_restore",["--list",str(archive)],tmp,target)
                entries=toc.splitlines()
                # pg_catalog and information_schema are installed by the server.
                # Keep all application ACLs, including auth/storage policies.
                provider_schemas=("extensions","pg_catalog","information_schema","vault","graphql","graphql_public","pgsodium","pgsodium_masks","net","cron")
                # A restored object gets the restore role as owner under --no-owner.
                # Default ACLs of managed roles cannot be altered by this role;
                # preserve concrete public application grants and RLS instead.
                provider_acl=[line for line in entries if
                    any(re.search(r"\b(?:ACL|DEFAULT ACL) "+re.escape(schema)+r"\s",line) for schema in provider_schemas)
                    or (" DEFAULT ACL " in line and line.split()[-1]!=pg_env["PGUSER"])]
                use_list=Path(tmp)/"restore.list"
                use_list.write_text("\n".join(";" + line if line in provider_acl else line for line in entries)+"\n")
                pg_command("pg_restore",["--no-owner","--exit-on-error","--use-list",str(use_list),"--dbname",target,str(archive)],tmp,target)
                with psycopg2.connect(target_dsn) as restored,restored.cursor() as cur:
                    # Verify representative application ACLs and RLS after restore.
                    with psycopg2.connect(dsn) as original,original.cursor() as source_cur:
                        for table in ("projects","jobs","files","user_subscriptions"):
                            q="""SELECT c.relrowsecurity,c.relforcerowsecurity,
                                has_table_privilege('authenticated',c.oid,'SELECT'),
                                has_table_privilege('authenticated',c.oid,'INSERT'),
                                has_table_privilege('authenticated',c.oid,'UPDATE'),
                                has_table_privilege('authenticated',c.oid,'DELETE')
                                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                                WHERE n.nspname='public' AND c.relname=%s"""
                            source_cur.execute(q,(table,));cur.execute(q,(table,))
                            assert cur.fetchone()==source_cur.fetchone(),table
                    for uid,headers,pid,jid in rows:
                        cur.execute("SELECT user_id FROM public.projects WHERE id=%s",(pid,));assert str(cur.fetchone()[0])==uid
                        cur.execute("SELECT project_id FROM public.jobs WHERE id=%s",(jid,));assert str(cur.fetchone()[0])==pid
                    for item,record,raw,statuses in uploads:
                        cur.execute("SELECT project_id,size_bytes FROM public.files WHERE id=%s",(record["id"],));p,size=cur.fetchone();assert str(p)==item[2] and int(size)==len(raw)
                note("actual application database backup and isolated restore",excluded_table_data=["vault.secrets"],managed_secret_recovery_verified=False,provider_system_acl_entries_excluded=len(provider_acl),provider_system_acl_schemas=list(provider_schemas),managed_default_privilege_recovery_verified=False,full_platform_disaster_recovery_verified=False,application_acl_and_rls_verified=True,projects=12,jobs=12,files=4,archive_bytes=archive.stat().st_size,archive_sha256=sha256(archive.read_bytes()).hexdigest())
            finally:
                with con.cursor() as cur:cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target)))
        finally:con.close()
        # Restore actual storage bytes to unique temporary private object paths,
        # not the original paths. Confirm restored bytes and clean up fixtures.
        for i,(bucket,path,data,digest) in enumerate(file_backups):
            local=Path(tmp)/("object-"+str(i));local.write_bytes(data)
            backup_path="qa-restore/"+target+"/"+str(i)
            try:
                store.storage.from_(bucket).upload(backup_path,local.read_bytes(),{"content-type":"application/octet-stream","upsert":"false"})
                restored=store.storage.from_(bucket).download(backup_path)
                assert sha256(restored).hexdigest()==digest
            finally:store.storage.from_(bucket).remove([backup_path])
        note("actual private object backup and restore",files=4,byte_identical=True)
if __name__=="__main__":main()
