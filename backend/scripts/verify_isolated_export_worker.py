"""Scanner-independent worker QA with internally generated synthetic DXF.

Uses disposable loopback Supabase, real API, a separate worker, private storage
and Chromium. Seeds trusted synthetic fixtures only in the local test database;
does not exercise or bypass customer-upload scanning. The full customer suite
still requires fresh scanner signatures and tests automatic login navigation.
"""
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import ezdxf
import psycopg2
import requests
from playwright.sync_api import sync_playwright, expect
from supabase import create_client

from verify_customer_acceptance import configure
from verify_browser_acceptance import ROOT, API, WEB, wait_http


def main():
    supabase, dsn, role, anon = configure()
    output = Path(os.environ["WORKER_ACCEPTANCE_RESULT"])
    env = {**os.environ, "NEXT_PUBLIC_SUPABASE_URL": supabase,
           "NEXT_PUBLIC_SUPABASE_ANON_KEY": anon, "NEXT_PUBLIC_API_URL": API,
           "NEXT_TELEMETRY_DISABLED": "1", "ALLOWED_ORIGINS": WEB,
           "INVITE_EMAIL_ENABLED": "false", "RESEND_API_KEY": "",
           "KRAFZEN_EXPORT_WORKER_ENABLED": "0"}
    public_env = {k: env[k] for k in ("PATH", "HOME", "NEXT_PUBLIC_SUPABASE_URL",
        "NEXT_PUBLIC_SUPABASE_ANON_KEY", "NEXT_PUBLIC_API_URL", "NEXT_TELEMETRY_DISABLED")
        if k in env}
    evidence = {"scope": "synthetic local worker/Chromium; not upload scanner or hosted worker", "checks": []}
    local=create_client(supabase,role)

    def note(step):
        evidence["checks"].append(step)
        output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print("WORKER PASS: " + step, flush=True)

    def account():
        email = "worker-qa-" + secrets.token_hex(16) + "@example.com"
        password = "Qa!" + secrets.token_urlsafe(32) + "9a"
        r = requests.post(supabase+"/auth/v1/admin/users",
            headers={"apikey":role,"Authorization":"Bearer "+role},
            json={"email":email,"password":password,"email_confirm":True}, timeout=20)
        assert r.status_code in (200,201)
        uid = r.json()["id"]
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("""UPDATE public.user_subscriptions SET plan_name='starter',
                plan_tier='starter', billing_cycle='monthly', subscription_status='active',
                stripe_subscription_id=%s, plan_requests_total=50, plan_requests_remaining=50,
                plan_requests_reset_date=%s WHERE user_id=%s""",
                ("worker-fixture-"+uid,datetime.now(timezone.utc)+timedelta(days=30),uid))
            assert cur.rowcount==1
        r = requests.post(supabase+"/auth/v1/token?grant_type=password",headers={"apikey":anon},
            json={"email":email,"password":password},timeout=20)
        assert r.status_code==200
        return uid,email,password,{"Authorization":"Bearer "+r.json()["access_token"]}

    def check(r, expected=200):
        assert r.status_code==expected, f"Unexpected HTTP {r.status_code}; expected {expected}"
        return r.json()

    def seed(uid, headers, name):
        project=check(requests.post(API+"/api/v1/projects/",headers=headers,json={"input_text":name},timeout=20),201)
        pid=project["id"]
        jid=check(requests.post(API+"/api/v1/jobs/",headers=headers,json={"project_id":pid},timeout=20),201)["id"]
        source=ezdxf.new("R2010")
        source.header["$INSUNITS"]=4
        source.modelspace().add_line((0,0),(1000,0))
        stream=io.StringIO()
        source.write(stream)
        raw=stream.getvalue().encode()
        path=f"{uid}/{pid}/imports/{jid}/synthetic-worker-fixture.dxf"
        local.storage.from_("dxf-files").upload(path,raw,{"content-type":"application/dxf","upsert":"false"})
        row=local.table("files").insert({"job_id":jid,"project_id":pid,"bucket":"dxf-files",
            "path":path,"file_type":"dxf","mime_type":"application/dxf","size_bytes":len(raw),
            "name":"synthetic-worker-fixture.dxf","version":1}).execute()
        return pid,jid,row.data[0]["id"],raw

    def finish(eid, pid, fid, raw, headers, outsider, log, *, units=4, method="verified_imported_dxf", output="dxf"):
        route=API+"/api/v1/exports/"+eid
        assert check(requests.get(route,headers=headers,timeout=20))["status"]=="queued"
        assert requests.get(route,headers=outsider,timeout=20).status_code in (403,404)
        assert requests.get(route+"/artifact",headers=headers,timeout=20).status_code in (404,409)
        worker_env={**env,"KRAFZEN_DEDICATED_EXPORT_WORKER":"1",
            "KRAFZEN_WORKER_EXPECTED_SUPABASE_URL":supabase,
            "CURRENT_REGION_CODE":"global","WORKER_POOL_NAME":"render-default-nodes",
            "KRAFZEN_EXPORT_WORKER_CONCURRENCY":"1"}
        worker=subprocess.Popen([sys.executable,"-m","app.export_worker"],cwd=ROOT/"backend",env=worker_env,stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+150
            while time.monotonic()<deadline:
                assert worker.poll() is None,"Dedicated worker exited"
                record=check(requests.get(route,headers=headers,timeout=20))
                if record["status"] in {"completed","failed","requires_review","cancelled"}:
                    break
                time.sleep(2)
            assert record["status"]=="completed",record.get("error_message") or record["status"]
            assert record.get("artifact_file_id")
            assert record["metadata"]["source_file_id"]==fid
            saved=local.table("files").select("id,job_id,project_id,path").eq("id",record["artifact_file_id"]).single().execute().data
            assert saved["job_id"] is None and saved["project_id"]==pid and saved["path"]==record["file_path"]
            artifact=check(requests.get(route+"/artifact",headers=headers,timeout=20))
            assert requests.get(route+"/artifact",headers=outsider,timeout=20).status_code in (403,404)
            url=artifact["signed_url"]
            assert urlsplit(url).hostname in {"127.0.0.1","localhost"}
            data=requests.get(url,timeout=20)
            assert data.status_code==200
            if output=="dxf":
                assert data.content==raw
                parsed=ezdxf.read(io.StringIO(data.content.decode("utf-8")))
                assert parsed.header["$INSUNITS"]==units and len(parsed.modelspace().query("LINE"))>=1
            else:
                from hashlib import sha256
                assert record["metadata"]["artifact_sha256"]==sha256(data.content).hexdigest()
                assert record["metadata"]["source_evidence"]["source_sha256"]==sha256(raw).hexdigest()
                if output=="json":
                    assert data.json()["source_file_id"]==fid
                elif output=="csv":
                    import csv
                    rows=list(csv.DictReader(io.StringIO(data.content.decode())))
                    assert rows and rows[0]["source_file_id"]==fid
                elif output=="zip":
                    from zipfile import ZipFile
                    with ZipFile(io.BytesIO(data.content)) as z:
                        assert z.testzip() is None and z.read("source.dxf")==raw
                        assert json.loads(z.read("manifest.json"))["source_file_id"]==fid
            assert record["metadata"]["generation_method"]==method
            return record
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=10)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait(timeout=10)

    processes=[]
    try:
        with output.with_suffix(".api.log").open("w") as api_log, output.with_suffix(".web.log").open("w") as web_log, output.with_suffix(".worker.log").open("w") as worker_log:
            backend=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000"],cwd=ROOT/"backend",env=env,stdout=api_log,stderr=subprocess.STDOUT)
            processes.append(backend)
            wait_http(API+"/health",backend)
            uid,_,_,headers=account()
            bid,email,password,browser_headers=account()
            pid,jid,fid,raw=seed(uid,headers,"Isolated API worker synthetic fixture")
            note("Internally generated synthetic DXF seeded in disposable private storage; no upload scanner claim")
            queued=check(requests.post(API+"/api/v1/exports/",headers=headers,json={
                "project_id":pid,"source_job_id":jid,"format":"dxf",
                "idempotency_key":str(uuid4()),"metadata":{"source_file_id":fid}},timeout=20),201)
            finish(queued["id"],pid,fid,raw,headers,browser_headers,worker_log)
            note("API queue, independent worker, real FK-compatible artifact, exact DXF bytes, units and cross-account denial verified")
            for fmt in ("csv","json","zip"):
                e=check(requests.post(API+"/api/v1/exports/",headers=headers,json={"project_id":pid,"source_job_id":jid,"format":fmt,"idempotency_key":str(uuid4()),"metadata":{"source_file_id":fid}},timeout=20),201)
                finish(e["id"],pid,fid,raw,headers,browser_headers,worker_log,method="source_evidence_bundle_v1",output=fmt)
            note("Actual worker CSV, JSON and ZIP source evidence, source and artifact hashes, exact ZIP bytes and cross-account denial")
            native_project=check(requests.post(API+"/api/v1/projects/",headers=headers,json={"input_text":"Native generated CAD worker acceptance"},timeout=20),201)["id"]
            native_job=check(requests.post(API+"/api/v1/jobs/",headers=headers,json={"project_id":native_project},timeout=20),201)["id"]
            generated=check(requests.post(API+"/api/v1/cad/rooms",headers=headers,json={
                "project_id":native_project,"job_id":native_job,"room_name":"Native office",
                "exterior_width_m":5,"exterior_length_m":4,"wall_thickness_m":.2,
                "openings":[{"kind":"door","side":"south","offset_m":1,"clear_width_m":.9}]},timeout=20),201)
            native=generated["file"]
            native_raw=local.storage.from_(native["bucket"]).download(native["path"])
            native_doc=ezdxf.read(io.StringIO(native_raw.decode("utf-8")))
            assert native_doc.units==6 and len(native_doc.modelspace().query("DIMENSION"))==2
            native_export=check(requests.post(API+"/api/v1/exports/",headers=headers,json={
                "project_id":native_project,"source_job_id":native_job,"format":"dxf",
                "idempotency_key":str(uuid4()),"metadata":{"source_file_id":native["id"]}},timeout=20),201)
            finish(native_export["id"],native_project,native["id"],native_raw,headers,browser_headers,worker_log,units=6,method="verified_native_dxf")
            note("Native generated drawing exported by real independent worker; exact bytes, dimension entities, units, provenance and cross-account denial verified")

            pid,jid,fid,raw=seed(bid,browser_headers,"Isolated browser worker synthetic fixture")
            frontend=subprocess.Popen(["npm","run","dev","--","--hostname","127.0.0.1"],cwd=ROOT/"frontend",env=public_env,stdout=web_log,stderr=subprocess.STDOUT)
            processes.append(frontend)
            wait_http(WEB+"/logincred",frontend)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True)
                with browser.new_context() as context:
                    page=context.new_page()
                    page.set_default_timeout(60000)
                    page.goto(WEB+"/logincred",wait_until="load")
                    expect(page.get_by_role("button",name="Submit",exact=True)).to_be_enabled()
                    page.get_by_placeholder("Email",exact=True).fill(email)
                    page.get_by_placeholder("Password",exact=True).fill(password)
                    with page.expect_response(lambda r: "/auth/v1/token" in r.url and r.status==200):
                        page.get_by_role("button",name="Submit",exact=True).click()
                    # Navigation destroys the old document's response body handle.
                    # Require the real browser redirect, then independently read
                    # the persisted server entitlement with the same account.
                    page.wait_for_url("**/workspace",timeout=120000,wait_until="domcontentloaded")
                    assert check(requests.get(API+"/api/v1/payments/subscription-status",
                        headers=browser_headers,timeout=20))["balance"]["can_access_workspace"] is True
                    page.goto(WEB+"/workspace/exports",wait_until="domcontentloaded")
                    expect(page.get_by_label("Export source project",exact=True)).to_be_visible()
                    note("Real credential form, automatic workspace redirect, and verified paid-status check")
                    page.get_by_label("Export source project",exact=True).select_option(pid)
                    page.get_by_label("Export source job",exact=True).select_option(jid)
                    page.get_by_label("Export source drawing",exact=True).select_option(fid)
                    page.get_by_role("button",name="Queue CAD export",exact=True).click()
                    expect(page.get_by_text("Export queued. It will run when a dedicated export worker is configured and online.",exact=True)).to_be_visible()
                    rows=check(requests.get(API+"/api/v1/exports/",headers=browser_headers,timeout=20))
                    assert len(rows)==1 and rows[0]["status"]=="queued"
                    eid=rows[0]["id"]
                    note("Authenticated browser queues export on API-only backend")
                    finish(eid,pid,fid,raw,browser_headers,headers,worker_log)
                    note("Browser-created export completes through separate worker; private bytes and isolation verified")
                    page.get_by_role("button",name="Refresh export statuses",exact=True).click()
                    expect(page.get_by_text("Completed",exact=True)).to_be_visible()
                    with page.expect_response(lambda r: "/api/v1/exports/"+eid+"/artifact" in r.url) as response:
                        page.get_by_role("button",name="Download",exact=True).click()
                    assert response.value.status==200
                    note("Real frontend renders completed status and invokes authenticated download endpoint")
                browser.close()
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
