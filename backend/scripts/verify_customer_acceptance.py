"""Real isolated acceptance checkpoint, never connected to a customer cloud DB.

No Stripe requests, fake scanner, mocked API, or production entitlement writes.
The paid fixture is created only inside a disposable local Supabase stack.
"""
import io
import base64
import hashlib
import hmac
import time
import json
import os
import secrets
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import ezdxf
import psycopg2
import requests


def local_url(value, scheme):
    p = urlsplit(value or "")
    if p.scheme != scheme or p.hostname not in {"127.0.0.1", "localhost"} or p.query or p.fragment:
        raise RuntimeError("Acceptance requires a local disposable stack")
    return value


def configure():
    info = {}
    for line in Path(os.environ["LOCAL_SUPABASE_STATUS_FILE"]).read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip().strip('"').strip("'")
    api = local_url(info.get("API_URL") or info.get("PROJECT_URL") or info.get("SUPABASE_URL"), "http")
    db_url = local_url(info["DB_URL"], "postgresql")
    role = info.get("SERVICE_ROLE_KEY") or info.get("SECRET_KEY")
    anon = info.get("ANON_KEY") or info.get("PUBLISHABLE_KEY")
    assert role and anon
    os.environ.update(SUPABASE_URL=api.rstrip("/"), SUPABASE_PROJECT_ID="local-ci",
                      SUPABASE_SERVICE_ROLE_KEY=role, SUPABASE_ANON_KEY=anon,
                      SUPABASE_JWT_SECRET="", ENVIRONMENT="test",
                      KRAFZEN_EXPORT_WORKER_ENABLED="0", GEMINI_API_KEY="",
                      STRIPE_SECRET_KEY="", STRIPE_WEBHOOK_SECRET="")
    return api.rstrip("/"), db_url, role, anon


def main():
    api, dsn, role, anon = configure()
    from fastapi.testclient import TestClient
    from app.main import app
    from tests.unit.test_ifc_native_coordination import create_real_solid
    from pypdf import PdfReader
    from app.core.config import settings
    from app.services.subscription_service import PLAN_CONFIG

    evidence = []
    def save_evidence():
        Path(os.environ.get("ACCEPTANCE_RESULT_FILE","customer-acceptance.json")).write_text(json.dumps({"scope":"isolated backend API checkpoints; not full customer acceptance","payment":"signed local lifecycle verified; external transaction and invoices deferred","checks":evidence},indent=2))
    def note(case, step, status="PASS"):
        evidence.append(dict(case=case, step=step, status=status))
        print(f"{status}: {case} | {step}", flush=True)
        save_evidence()

    def user():
        email = "qa-" + secrets.token_hex(8) + "@example.com"
        password = secrets.token_urlsafe(32)
        r = requests.post(api + "/auth/v1/admin/users",
                          headers={"apikey": role, "Authorization": "Bearer " + role},
                          json={"email": email, "password": password, "email_confirm": True}, timeout=20)
        assert r.status_code in (200, 201), f"Auth account creation HTTP {r.status_code}"
        uid = r.json()["id"]
        r = requests.post(api + "/auth/v1/token?grant_type=password",
                          headers={"apikey": anon}, json={"email": email, "password": password}, timeout=20)
        assert r.status_code == 200, f"Auth sign-in HTTP {r.status_code}"
        return uid, {"Authorization": "Bearer " + r.json()["access_token"]}

    def paid_fixture(uid):
        # A local-only test prerequisite, NOT verified payment or Stripe acceptance.
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("""UPDATE public.user_subscriptions SET plan_name='starter',
                plan_tier='starter', billing_cycle='monthly', subscription_status='active',
                stripe_subscription_id=%s, plan_requests_total=50, plan_requests_remaining=50,
                plan_requests_reset_date=%s WHERE user_id=%s""",
                        ("qa-fixture-" + uid, datetime.now(timezone.utc) + timedelta(days=30), uid))
            assert cur.rowcount == 1, "Missing local signup subscription"

    def check(resp, status=200):
        # All inputs and accounts in this runner are disposable local fixtures.
        detail = ""
        if resp.status_code != status and "/files/import-" in resp.request.url.path:
            try:
                detail = str(resp.json().get("detail", ""))[:240]
            except (ValueError, AttributeError):
                pass
        assert resp.status_code == status, f"{resp.request.method} {resp.request.url.path}: HTTP {resp.status_code}, expected {status}; {detail}"
        return resp

    def pdf(resp):
        check(resp)
        assert resp.content.startswith(b"%PDF-") and len(PdfReader(io.BytesIO(resp.content)).pages) >= 1

    def drawing(dx=0, dy=0, revised=False):
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        m = doc.modelspace()
        m.add_line((dx, dy), (dx+5000, dy))
        m.add_circle((dx+1000, dy+1000), 200)
        if revised:
            m.add_line((dx+2000, dy+1000), (dx+2000, dy+3000))
        out = io.StringIO()
        doc.write(out)
        return out.getvalue().encode()

    def scanner_available():
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp)/"clean.txt"
                p.write_text("Isolated acceptance clean input.")
                return subprocess.run(["clamscan","--no-summary",str(p)],
                    capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    with TestClient(app) as client:
        base = "/api/v1"
        uid, headers = user()
        other_uid, other = user()
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("SELECT trial_requests_remaining, plan_requests_remaining FROM public.user_subscriptions WHERE user_id=%s", (uid,))
            balance = cur.fetchone()
            assert balance == (0, 0), f"Expected zero signup balance; subscription row={balance is not None}"
        check(client.post(base+"/projects/", json={"input_text":"unauthenticated"}),401)
        check(client.post(base+"/projects/", headers=headers, json={"input_text":"unpaid"}),402)
        note("E", "Real Auth account + login; signup credits zero; unpaid and anonymous access rejected")
        # Exercise the real signed HTTP handler, service-role RPC and database.
        # Only a new local account and a fresh ephemeral key are involved.
        # Never contacts Dodo or Stripe; no charge or invoice is represented.
        billing_uid, billing_headers = user()
        payment_secret=secrets.token_bytes(32)
        previous_secret=settings.DODO_PAYMENTS_WEBHOOK_SECRET
        settings.DODO_PAYMENTS_WEBHOOK_SECRET="whsec_"+base64.b64encode(payment_secret).decode()
        subscription_id="sub_qa_"+secrets.token_hex(8)
        payment_id="pay_qa_"+secrets.token_hex(8)
        stamp=datetime.now(timezone.utc)-timedelta(seconds=30)
        def deliver(kind,event_id,when,payment=payment_id,sub=subscription_id,tampered=False):
            data={"subscription_id":sub,"payment_id":payment,
                  "product_id":PLAN_CONFIG["starter"]["monthly"]["dodo_product_id"],
                  "total_amount":14900,"metadata":{"user_id":billing_uid},
                  "customer":{"customer_id":"cus_local_qa"}}
            body=json.dumps({"type":kind,"timestamp":when.isoformat(),"data":data}).encode()
            signed_at=str(int(time.time()))
            mac=hmac.new(payment_secret,f"{event_id}.{signed_at}.".encode()+body,hashlib.sha256).digest()
            signature="v1,"+base64.b64encode(mac).decode()
            return client.post(base+"/payments/dodo-webhook",content=body,
                headers={"webhook-id":event_id,"webhook-timestamp":signed_at,
                         "webhook-signature":"v1,invalid" if tampered else signature})
        def state():
            with psycopg2.connect(dsn) as con, con.cursor() as cur:
                cur.execute("SELECT subscription_status,plan_requests_remaining FROM public.user_subscriptions WHERE user_id=%s",(billing_uid,))
                return cur.fetchone()
        try:
            check(deliver("payment.succeeded","evt_invalid",stamp,tampered=True),400)
            assert state()[1]==0
            check(client.post(base+"/projects/",headers=billing_headers,json={"input_text":"unpaid"}),402)
            assert check(deliver("subscription.active","evt_active",stamp)).json()["status"]=="ignored"
            assert state()[1]==0
            assert check(deliver("payment.succeeded","evt_paid",stamp)).json()["outcome"]=="applied"
            assert state()==("active",50)
            # Same invoice with a different delivery ID does not reset quota.
            assert check(deliver("payment.succeeded","evt_duplicate",stamp)).json()["outcome"]=="duplicate"
            assert check(deliver("payment.failed","evt_failed",stamp+timedelta(seconds=10),payment="pay_failed")).json()["outcome"]=="applied"
            assert state()[0]=="past_due"
            check(client.post(base+"/projects/",headers=billing_headers,json={"input_text":"past due"}),402)
            assert check(deliver("payment.succeeded","evt_stale",stamp+timedelta(seconds=5),payment="pay_stale")).json()["outcome"]=="ignored"
            assert state()[0]=="past_due"
            assert check(deliver("payment.succeeded","evt_renew",stamp+timedelta(seconds=20),payment="pay_renew")).json()["outcome"]=="applied"
            assert state()==("active",50)
            assert check(deliver("subscription.cancelled","evt_cancel",stamp+timedelta(seconds=25))).json()["outcome"]=="applied"
            assert state()[0]=="canceled"
            check(client.post(base+"/projects/",headers=billing_headers,json={"input_text":"canceled"}),402)
            note("E","Real signed local Dodo HTTP events, atomic database grant, duplicate, failed payment, stale event, renewal, cancellation and paid API denial")
        finally:
            settings.DODO_PAYMENTS_WEBHOOK_SECRET=previous_secret
        note("E", "External provider checkout, actual transaction, invoice, actual usage billing", "DEFERRED")
        paid_fixture(uid)
        paid_fixture(other_uid)

        # Explicit fixture mode runs through real chat, project and export code.
        # Existing provider mocks are not used, and the QA balance stays local.
        from app.core.config import settings
        original_qa = settings.QA_SYNTHETIC_GENERATION
        try:
            settings.QA_SYNTHETIC_GENERATION = True
            check(client.post(base+"/chat/generate", json={"message":"QA fixture"}),401)
            result = check(client.post(base+"/chat/generate", headers=headers,
                json={"message":"Synthetic workflow QA sample only",
                      "jurisdiction":"US_IRC_BASELINE"})).json()
            assert result["generation_mode"] == "synthetic_qa"
            assert result["compliance"] is None
            assert "NOT AI-GENERATED" in result["validated_response"]
            uri = result["image_url"]
            assert uri.startswith("data:image/png;base64,")
            sid = result["session_id"]
            saved = check(client.get(base+"/chat/history/"+sid,headers=headers)).json()["messages"]
            assert any(m["role"]=="assistant" and m["image_url"]==uri and
                       "NOT AI-GENERATED" in m["content"] for m in saved)
            check(client.get(base+"/chat/history/"+sid,headers=other),403)
            artifact = check(client.post(base+"/chat/design-file", headers=headers,
                json={"image_url":uri,"file_type":"dxf"}))
            parsed = ezdxf.read(io.StringIO(artifact.content.decode("utf-8",errors="replace")))
            from app.services.qa_generation import QA_LAYERS
            assert parsed.units == 6
            assert set(QA_LAYERS).issubset({e.dxf.layer for e in parsed.modelspace()})
            assert len(parsed.modelspace().query("DIMENSION")) == 2
            assert not parsed.audit().errors
            evidence_path=base+"/chat/message/"+result["message_id"]+"/drawing-evidence"
            drawing_evidence=check(client.get(evidence_path,headers=headers)).json()
            assert drawing_evidence["mode"]=="synthetic_qa" and drawing_evidence["engineering_accuracy_verified"] is False
            from collections import Counter
            assert {x["name"]:x["entity_count"] for x in drawing_evidence["layers"]}==dict(Counter(e.dxf.layer for e in parsed.modelspace()))
            check(client.get(evidence_path,headers=other),404)
            check(client.get(evidence_path),401)
            note("Synthetic QA","Credential-free chat fixture persisted and reopened; native layered DXF with metre units and dimensions parsed; cross-account denial; no live AI or compliance claim")
            # Same original chat API, actual prompt-dependent geometry and source-bound revisions.
            measured=check(client.post(base+"/chat/generate",headers=headers,json={
                "session_id":sid,"message":"room Kitchen width 12 ft length 10 ft wall 200 mm; door south at 1 m width 900 mm"})).json()
            assert measured["generation_mode"]=="native_measured" and measured["compliance"] is None
            measured_path=base+"/chat/message/"+measured["message_id"]+"/drawing-evidence"
            original=check(client.get(measured_path,headers=headers)).json()
            assert original["geometry"]["exterior_width_m"]==3.6576
            assert original["geometry"]["exterior_length_m"]==3.048
            assert original["mode"]=="native_measured" and original["insunits"]==6
            assert {"WALLS","DOORS","DIMENSIONS"}.issubset({l["name"] for l in original["layers"]})
            export_payload={"image_url":measured["image_url"],"message_id":measured["message_id"],"file_type":"dxf"}
            actual=check(client.post(base+"/chat/design-file",headers=headers,json=export_payload)).content
            from hashlib import sha256
            assert sha256(actual).hexdigest()==original["source_sha256"]
            doc=ezdxf.read(io.StringIO(actual.decode("utf-8")))
            assert doc.units==6 and len(doc.modelspace().query("DIMENSION"))==2
            check(client.post(base+"/chat/design-file",headers=other,json=export_payload),404)
            check(client.post(base+"/chat/design-file",headers=headers,json={**export_payload,"image_url":uri}),409)
            check(client.post(base+"/chat/generate",headers=headers,json={"session_id":sid,"message":"/cad room Incomplete width 4 m length 3 m"}),422)
            revised=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":sid,
                 "message":"/edit set width to 5 m","previous_image_url":measured["image_url"]})).json()
            updated=check(client.get(base+"/chat/message/"+revised["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert updated["geometry"]["exterior_width_m"]==5 and updated["file_id"]!=original["file_id"]
            assert check(client.get(measured_path,headers=headers)).json()["source_sha256"]==original["source_sha256"]
            check(client.get(measured_path,headers=other),404)
            assert check(client.post(base+"/chat/design-file",headers=headers,json=export_payload)).content==actual
            note("Original CAD chat","Real measured prompt creates native CAD, same canvas source inventory and exact download, source-linked edit, no invented dimensions and original bytes retained")

            calc_request={"session_id":sid,"question":"/calc beam span 6 m udl 10 kN/m E 200 GPa I 0.0003 m4"}
            calculated=check(client.post(base+"/chat/project-file-query",headers=headers,json=calc_request)).json()
            assert calculated["mode"]=="local_engineering_calculation" and "file_id" not in calculated
            assert calculated["calculation"]["results"]["max_sagging_moment_Nm"]==45000
            assert calculated["calculation"]["requires_professional_review"] is True
            assert calculated["calculation_sha256"] in calculated["validated_response"]
            assert any(m["id"]==calculated["message_id"] and calculated["calculation_sha256"] in m["content"] for m in check(client.get(base+"/chat/history/"+sid,headers=headers)).json()["messages"])
            check(client.post(base+"/chat/project-file-query",headers=other,json=calc_request),404)
            check(client.post(base+"/chat/project-file-query",headers=headers,json={**calc_request,"question":"/calc beam span 6 m"}),422)
            note("Engineering calculation","Explicit beam statics computed and retained in owned project chat, incomplete inputs and cross-account access denied")
            layout_prompt="layout Chat Office; room A at x 0 m y 0 m width 5 m length 4 m wall 200 mm; room B at x 5 m y 0 m width 4 m length 4 m wall 200 mm"
            layout_chat=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":sid,"message":layout_prompt})).json()
            assert layout_chat["generation_mode"]=="native_measured"
            layout_evidence=check(client.get(base+"/chat/message/"+layout_chat["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert layout_evidence["geometry"]["room_count"]==2 and layout_evidence["geometry"]["interior_clear_area_m2"]==29.52
            assert "exterior_width_m" not in layout_evidence["geometry"]
            model_request={"session_id":sid,"question":"/ifc height 2.8 m; walls","previous_image_url":layout_chat["image_url"]}
            model_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json=model_request)).json()
            generated_ifc_id=model_answer["file_id"]
            generated_query=check(client.post(base+"/bim/files/"+generated_ifc_id+"/query",headers=headers,json={"mode":"count","entity_class":"IfcWall"})).json()
            assert generated_query["result"]["match_count"]==8 and generated_query["source_sha256"]==model_answer["source_sha256"]
            floors=generated_query["result"]["storeys"]
            assert len(floors)==1 and floors[0]["name"]
            named=check(client.post(base+"/bim/files/"+generated_ifc_id+"/query",headers=headers,json={"mode":"count","entity_class":"IfcWall","storey_name":floors[0]["name"]})).json()["result"]
            by_guid=check(client.post(base+"/bim/files/"+generated_ifc_id+"/query",headers=headers,json={"mode":"count","entity_class":"IfcWall","storey_guid":floors[0]["guid"]})).json()["result"]
            assert named["match_count"]==by_guid["match_count"] and named["selected_storey"]["guid"]==floors[0]["guid"]
            question="How many walls are on floor "+json.dumps(floors[0]["name"])+" in this model?"
            floor_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json={"session_id":sid,"question":question})).json()
            assert floor_answer["file_id"]==generated_ifc_id and floor_answer["source_sha256"]==model_answer["source_sha256"]
            check(client.post(base+"/chat/project-file-query",headers=other,json={"session_id":sid,"question":question}),404)
            missing=check(client.post(base+"/bim/files/"+generated_ifc_id+"/query",headers=headers,json={"mode":"count","entity_class":"IfcWall","storey_name":"Nonexistent QA floor"})).json()["result"]
            assert missing["status"]=="not_found_or_ambiguous" and missing["match_count"] is None
            note("Source storeys","Named storey matches explicit GlobalId filter; chat retains source hash; absent storey is not a zero-count result")
            check(client.post(base+"/chat/project-file-query",headers=other,json=model_request),404)
            generated_mesh=check(client.get(base+"/bim/files/"+generated_ifc_id+"/mesh",headers=headers)).json()
            assert len(generated_mesh["mesh"]["elements"])==10

            dimensions=check(client.post(base+"/bim/files/"+generated_ifc_id+"/query",headers=headers,json={"mode":"room_dimensions","entity_class":"IfcSpace","element_name":"A"})).json()
            assert dimensions["source_sha256"]==model_answer["source_sha256"]
            assert dimensions["result"]["geometry_status"]=="mesh_local_axis_aligned_bounds"
            assert abs(dimensions["result"]["local_geometry_extents_m"]["x"]-4.6)<1e-6
            room_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json={"session_id":sid,"question":"What are the dimensions of room \"A\" in this model?"})).json()
            assert room_answer["file_id"]==generated_ifc_id and "local_geometry_extents_m" in room_answer["validated_response"]
            note("IFC room dimensions","Actual source mesh extents and declared space quantities available from original chat")
            component_request={**model_request,"question":"/ifc height 2.8 m; walls; column C1 at x 1 m y 1 m z 0 m width 300 mm length 300 mm height 2.8 m; beam B1 at x 0 m y 1 m z 2.8 m width 4 m length 300 mm height 400 mm; slab S1 at x 0 m y 0 m z -150 mm width 4 m length 4 m height 150 mm; pipe P1 from x 0 m y 1 m z 2 m along +x length 4 m diameter 50 mm wall 2 mm; duct D1 from x 1 m y 0 m z 2.3 m along +y length 3 m width 400 mm height 250 mm wall 2 mm"}
            component_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json=component_request)).json()
            component_id=component_answer["file_id"]
            assert component_id!=generated_ifc_id and component_answer["source_sha256"]!=model_answer["source_sha256"]
            for kind,count in {"IfcColumn":1,"IfcBeam":1,"IfcSlab":1,"IfcDistributionElement":2}.items():
                result=check(client.post(base+"/bim/files/"+component_id+"/query",headers=headers,json={"mode":"count","entity_class":kind})).json()
                assert result["result"]["match_count"]==count and result["source_sha256"]==component_answer["source_sha256"]
            components_mesh=check(client.get(base+"/bim/files/"+component_id+"/mesh",headers=headers)).json()
            assert {e["ifc_type"] for e in components_mesh["mesh"]["elements"]}>={"IfcColumn","IfcBeam","IfcSlab","IfcPipeSegment","IfcDuctSegment"}
            check(client.post(base+"/chat/project-file-query",headers=other,json=component_request),404)
            check(client.post(base+"/chat/project-file-query",headers=headers,json={**component_request,"question":"/ifc height 2.8 m; pipe P1 from x 0 m y 1 m z 2 m along +x length 4 m diameter 50 mm wall 30 mm"}),422)
            layout_revision=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":sid,"message":"/edit move room 2 to x 6 m y 0 m","previous_image_url":layout_chat["image_url"]})).json()
            updated_layout=check(client.get(base+"/chat/message/"+layout_revision["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert updated_layout["geometry"]["rooms"][1]["x_m"]==6
            assert check(client.get(base+"/chat/message/"+layout_chat["message_id"]+"/drawing-evidence",headers=headers)).json()["source_sha256"]==layout_evidence["source_sha256"]
            packed=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":sid,"message":"/arrange layout Packed envelope width 10 m length 5 m gap 1 m rotation no; room A width 5 m length 4 m wall 200 mm; room B width 4 m length 4 m wall 200 mm"})).json()
            packed_evidence=check(client.get(base+"/chat/message/"+packed["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert packed_evidence["geometry"]["rooms"][1]["x_m"]==6
            note("Original layout and BIM chat","Measured multi-room native drawing, immutable placement revision, bounded arrangement and generated IFC4 model opened by real BIM query and mesh routes")


        finally:
            settings.QA_SYNTHETIC_GENERATION = original_qa

        def project(name):
            p = check(client.post(base+"/projects/", headers=headers,json={"input_text":name}),201).json()["id"]
            j = check(client.post(base+"/jobs/",headers=headers,json={"project_id":p}),201).json()["id"]
            return p,j

        def upload(job, filename, data):
            kind = filename.rsplit(".",1)[-1]
            return check(client.post(base+"/files/import-"+kind,headers=headers,
                data={"job_id":job},files={"upload":(filename,data,"application/octet-stream")}),201).json()["id"]

        template={"name":"Private QA preset","category":"residential","spec":{"room_name":"Kitchen","exterior_width_m":5,"exterior_length_m":4,"wall_thickness_m":0.2,"openings":[{"kind":"door","side":"south","offset_m":1,"clear_width_m":0.9}]}}
        check(client.get(base+"/templates"),401)
        row=check(client.post(base+"/templates",headers=headers,json=template),201).json()
        tid=row["id"]
        assert check(client.get(base+"/templates",headers=headers)).json()["templates"][0]["id"]==tid
        assert check(client.get(base+"/templates",headers=other)).json()["templates"]==[]
        for method in ("get","put","delete"):
            kwargs={"json":template} if method=="put" else {}
            check(getattr(client,method)(base+"/templates/"+tid,headers=other,**kwargs),404)
        check(client.post(base+"/templates",headers=headers,json=template),409)
        invalid={**template,"spec":{**template["spec"],"wall_thickness_m":2}}
        check(client.put(base+"/templates/"+tid,headers=headers,json=invalid),422)
        template["spec"]["exterior_width_m"]=6
        assert check(client.put(base+"/templates/"+tid,headers=headers,json=template)).json()["spec"]["exterior_width_m"]==6
        check(client.delete(base+"/templates/"+tid,headers=headers))
        check(client.get(base+"/templates/"+tid,headers=headers),404)
        note("Templates","Private measured template CRUD, duplicate and invalid geometry rejection, cross-account isolation")
        check(client.put(base+"/users/avatar/initials",headers=headers,json={"text":"QA","color":"blue"}))
        avatar=check(client.get(base+"/users/avatar",headers=headers))
        assert avatar.content.startswith(bytes.fromhex("89504e470d0a1a0a")) and avatar.headers["cache-control"]=="private, no-store"
        check(client.get(base+"/users/avatar",headers=other),204)
        check(client.put(base+"/users/avatar",headers={**headers,"Content-Type":"image/svg+xml"},content=b"<svg/>"),415)
        check(client.put(base+"/users/avatar",headers={**headers,"Content-Type":"image/png"},content=b"x"*(2*1024*1024+1)),413)
        if scanner_available():
            from PIL import Image
            from PIL.PngImagePlugin import PngInfo
            photo=Image.new("RGB",(300,200),"blue")
            info=PngInfo();info.add_text("private","strip this metadata")
            buf=io.BytesIO();photo.save(buf,format="PNG",pnginfo=info)
            check(client.put(base+"/users/avatar",headers={**headers,"Content-Type":"image/png"},content=buf.getvalue()))
            actual=check(client.get(base+"/users/avatar",headers=headers))
            with Image.open(io.BytesIO(actual.content)) as img:
                assert img.size==(256,256) and img.mode=="RGB" and "private" not in img.info
            check(client.put(base+"/users/avatar",headers={**headers,"Content-Type":"image/png"},content=b"not an image"),422)
            check(client.get(base+"/users/avatar",headers=other),204)
            assert check(client.get(base+"/users/avatar",headers=headers)).content==actual.content
            note("Avatar","Actual scanned PNG photo normalization, metadata stripping, invalid input and owner isolation")
        else:
            check(client.put(base+"/users/avatar",headers={**headers,"Content-Type":"image/png"},content=b"not an image"),503)
            note("Avatar","Photo upload fails closed without scanner","BLOCKED")
        check(client.delete(base+"/users/avatar",headers=headers))
        check(client.get(base+"/users/avatar",headers=headers),204)
        note("Avatar","Generated private avatar saved and deleted; format and size constraints")
        p,j=project("Residential QA fixture")
        note("A","Create project and job")
        # Disposable local QA data only: exercise real PostgREST join and
        # customer queue scoping with two distinct paid fixture accounts.
        other_project = check(client.post(base+"/projects/",headers=other,json={"input_text":"Other account queue fixture"}),201).json()["id"]
        # Queue monitoring is for export_jobs, not ordinary import/source jobs.
        # Use isolated SQL fixtures so no export worker or paid provider is invoked.
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("INSERT INTO public.export_jobs(project_id,requested_by,format,status,updated_at) VALUES (%s,%s,'dxf','queued',now()-interval '1 hour') RETURNING id", (p,uid))
            own_export = str(cur.fetchone()[0])
            cur.execute("INSERT INTO public.export_jobs(project_id,requested_by,format,status,updated_at) VALUES (%s,%s,'dxf','queued',now()-interval '1 hour') RETURNING id", (other_project,other_uid))
            other_export = str(cur.fetchone()[0])
        own_queue = check(client.get(base+"/dashboard/queue-health",headers=headers)).json()
        other_queue = check(client.get(base+"/dashboard/queue-health",headers=other)).json()
        assert own_export in own_queue["stuck_job_ids"] and other_export not in own_queue["stuck_job_ids"]
        assert other_export in other_queue["stuck_job_ids"] and own_export not in other_queue["stuck_job_ids"]
        assert own_queue["counts_by_status"]["queued"] == other_queue["counts_by_status"]["queued"] == 1
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("DELETE FROM public.export_jobs WHERE id IN (%s,%s)", (own_export,other_export))
        note("Security","Real two-account export queue monitoring isolates job IDs and counts through PostgREST")
        session_path = base + "/chat/session"
        linked = check(client.post(session_path,headers=headers,json={"project_id":p})).json()
        assert linked["project_id"] == p
        assert check(client.post(session_path,headers=headers,json={"project_id":p})).json()["id"] == linked["id"]
        check(client.post(session_path,headers=other,json={"project_id":p}),403)
        check(client.get(base+"/chat/history/"+linked["id"],headers=other),403)
        assert check(client.get(base+"/chat/history/"+linked["id"],headers=headers)).json()["messages"] == []
        check(client.get(base+"/chat/history/"+linked["id"],headers=headers,params={"limit":101}),422)
        note("Chat","Existing project links to persistent owner-scoped design session; reuse and tenant isolation verified without paid AI calls")
        register = check(client.get(base+"/chat/reference-register",headers=headers)).json()
        assert register["dataset_count"] >= 13
        intent=check(client.post(base+"/chat/intent-preview",headers=headers,json={"text":"count IFC model elements and IFC quantities"})).json()
        assert intent["label"]=="bim" and intent["advisory_only"] is True
        assert check(client.post(base+"/chat/intent-preview",headers=headers,json={"text":"banana recipe"})).json()["label"]=="unknown"
        check(client.post(base+"/chat/intent-preview",json={"text":"IFC model"}),401)
        residency=check(client.get(base+"/enterprise/region/evidence",headers=headers)).json()
        assert residency["residency_verified"] is False
        assert any(row["name"]=="Storage CDN and downloads" and row["status"]=="unverified" for row in residency["paths"])
        note("AI/Residency","Real authenticated trained intent endpoint, unknown abstention, expanded source register and non-certified residency evidence")
        ref_answer = check(client.post(base+"/chat/reference",headers=headers,json={"session_id":linked["id"],"question":"IFC wall opening window"})).json()
        assert ref_answer["mode"] == "local_approved_reference_retrieval" and ref_answer["references"]
        assert "CC BY 4.0" in ref_answer["validated_response"] and "buildingSMART" in ref_answer["validated_response"]
        assert ref_answer["image_url"] == ""
        check(client.post(base+"/chat/reference",headers=other,json={"session_id":linked["id"],"question":"IFC walls"}),404)

        pointer_request={"session_id":linked["id"],"question":'in "ifc4_wall_opening_window.ifc": How many IfcWindow product instances are in this reference model?'}
        trained=check(client.post(base+"/chat/reference",headers=headers,json=pointer_request)).json()
        assert trained["mode"]=="local_trained_reference_pointer" and trained["evidence_pointer"]["answer"]=="1"
        assert trained["evidence_pointer"]["method"]=="ifc_evidence_pointer_v2"
        assert trained["references"][0]["sha256"] in trained["validated_response"]
        check(client.post(base+"/chat/reference",headers=other,json=pointer_request),404)
        pointer_request["question"]='in "ifc4_wall_opening_window.ifc": How many IfcWindow are on the second floor?'
        abstained=check(client.post(base+"/chat/reference",headers=headers,json=pointer_request)).json()
        assert abstained["evidence_pointer"]["answer"]=="UNKNOWN" and "No number is inferred" in abstained["validated_response"]
        note("Trained IFC source selection","Actual fitted evidence pointer in the existing reference chat returns the exact named source count and refuses unsupported filtered counts; cross-account access denied")
        saved = check(client.get(base+"/chat/history/"+linked["id"],headers=headers)).json()["messages"]
        assert any(row["id"] == ref_answer["message_id"] and "buildingSMART" in row["content"] for row in saved)
        unknown = check(client.post(base+"/chat/reference",headers=headers,json={"session_id":linked["id"],"question":"IFC model qzxvunknownmaterial"})).json()
        assert unknown["references"] == [] and "No matching approved reference" in unknown["validated_response"]
        note("Knowledge","Approved IFC source index, licensed references, saved chat response, abstention and tenant isolation verified without paid AI")
        check(client.post(base+"/projects/",headers=headers,json={"input_text":"   "}),422)
        check(client.post(base+"/projects/",headers=headers,json={"input_text":""}),422)
        check(client.post(base+"/projects/",headers=headers,json={"input_text":"x"*20001}),422)
        own_search=check(client.get(base+"/projects/",headers=headers,params={"q":"Residential QA"})).json()
        assert {row["id"] for row in own_search} == {p}
        assert check(client.get(base+"/projects/",headers=other,params={"q":"Residential QA"})).json() == []
        check(client.delete(base+"/projects/"+p,headers=other),403)
        note("Projects","Reject blank/oversized inputs, search only owned rows and deny cross-account deletion")
        metadata = {"title":"Campus, Phase (2)", "description":"Detailed commercial design", "project_type":"commercial", "lifecycle_stage":"in_review"}
        detailed = check(client.post(base+"/projects/",headers=headers,json={**metadata,"input_text":"Campus structured project"}),201).json()
        detailed_id = detailed["id"]
        assert all(detailed[key] == value for key,value in metadata.items())
        check(client.patch(base+"/projects/"+detailed_id,headers=other,json={"title":"Unauthorized"}),403)
        changed = check(client.patch(base+"/projects/"+detailed_id,headers=headers,json={"title":"Campus, Phase (3)","lifecycle_stage":"completed"})).json()
        assert changed["title"] == "Campus, Phase (3)" and changed["lifecycle_stage"] == "completed"
        assert check(client.get(base+"/projects/"+detailed_id,headers=headers)).json()["description"] == metadata["description"]
        assert {row["id"] for row in check(client.get(base+"/projects/",headers=headers,params={"q":"Campus, Phase (3)","project_type":"commercial","lifecycle_stage":"completed"})).json()} == {detailed_id}
        assert check(client.get(base+"/projects/",headers=other,params={"q":"Campus, Phase (3)"})).json() == []
        check(client.patch(base+"/projects/"+detailed_id,headers=headers,json={"title":"   "}),422)
        check(client.patch(base+"/projects/"+detailed_id,headers=headers,json={"lifecycle_stage":"fake"}),422)
        check(client.patch(base+"/projects/"+detailed_id,headers=headers,json={"dxf_url":"https://fake.example/dxf"}),422)
        check(client.post(base+"/projects/"+detailed_id+"/archive",headers=headers))
        check(client.patch(base+"/projects/"+detailed_id,headers=headers,json={"title":"Archived edit"}),409)
        check(client.post(base+"/projects/"+detailed_id+"/restore",headers=headers))
        assert check(client.get(base+"/projects/"+detailed_id,headers=headers)).json()["title"] == "Campus, Phase (3)"
        check(client.delete(base+"/projects/"+detailed_id,headers=headers))
        note("Projects","Structured project metadata persists, filters correctly, and remains protected by owner and archive rules")
        check(client.post(base+"/workspaces/",headers=headers,json={"name":"   "}),422)
        created = check(client.post(base+"/workspaces/",headers=headers,json={"name":"Isolated collaboration QA"}),201).json()
        ws = created["id"]
        assert created["owner_id"] == uid
        assert any(row["id"] == ws for row in check(client.get(base+"/workspaces/",headers=headers)).json())
        assert all(row["id"] != ws for row in check(client.get(base+"/workspaces/",headers=other)).json())
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("SELECT email FROM auth.users WHERE id=%s", (other_uid,))
            invite_email = cur.fetchone()[0]
        workspace = base + "/workspaces/" + ws
        check(client.get(workspace, headers=other),403)
        invite = check(client.post(workspace+"/invites",headers=headers,
            json={"email":invite_email,"role":"viewer"}),201).json()
        assert invite["email_delivery"]=="not_configured"
        check(client.post(workspace+"/invites/"+invite["id"]+"/email",headers=other),403)
        assert check(client.post(workspace+"/invites/"+invite["id"]+"/email",headers=headers)).json()["email_delivery"]=="not_configured"
        invite_list=check(client.get(workspace+"/invites",headers=headers)).json()
        assert any(row["id"]==invite["id"] and row["email_delivery"]=="not_configured" for row in invite_list)
        note("Email","Real invitation email retry and reloaded persisted missing configuration status; denies non-owner; no external mail sent")
        check(client.post(workspace+"/invites",headers=headers,
            json={"email":invite_email,"role":"viewer"}),409)
        revoke_path = workspace+"/invites/"+invite["id"]+"/revoke"
        check(client.patch(revoke_path,headers=other),403)
        check(client.patch(revoke_path,headers=headers))
        reissued = check(client.post(workspace+"/invites",headers=headers,
            json={"email":invite_email,"role":"viewer"}),201).json()
        assert reissued["id"] == invite["id"] and reissued["token"] != invite["token"]
        assert check(client.get(base+"/workspaces/invites/validate",headers=other,
            params={"token":invite["token"]})).json()["valid"] is False
        check(client.post(base+"/workspaces/invites/accept",headers=other,
            json={"token":reissued["token"]}))
        assert check(client.get(workspace,headers=other)).json()["id"] == ws
        assert any(row["id"] == ws for row in check(client.get(base+"/workspaces/",headers=other)).json())
        members = check(client.get(workspace+"/members",headers=headers)).json()["members"]
        assert any(row["user_id"] == other_uid and row["role"] == "viewer" for row in members)
        member_path = workspace+"/members/"+other_uid
        check(client.patch(member_path,headers=other,json={"role":"admin"}),403)
        assert check(client.patch(member_path,headers=headers,json={"role":"member"})).json()["role"] == "member"
        tasks=base+"/assignments/"
        task=check(client.post(tasks,headers=headers,json={"project_id":p,"workspace_id":ws,"assignee_id":other_uid,"title":"Check structural coordination","discipline":"structural"}),201).json()
        task_url=base+"/assignments/"+task["id"]
        assert any(x["id"]==task["id"] for x in check(client.get(tasks,headers=other)).json())
        check(client.post(tasks,headers=other,json={"project_id":p,"workspace_id":ws,"assignee_id":other_uid,"title":"Unauthorized task","discipline":"structural"}),403)
        check(client.patch(task_url,headers=other,json={"expected_status":"assigned","status":"completed"}),409)
        check(client.patch(task_url,headers=other,json={"expected_status":"assigned","status":"in_progress"}))
        check(client.patch(task_url,headers=other,json={"expected_status":"in_progress","status":"submitted"}))
        check(client.patch(task_url,headers=headers,json={"expected_status":"submitted","status":"completed"}))
        check(client.patch(member_path,headers=headers,json={"role":"viewer"}))
        check(client.patch(task_url,headers=headers,json={"expected_status":"completed","status":"in_progress"}))
        check(client.patch(task_url,headers=other,json={"expected_status":"in_progress","status":"submitted"}),409)
        check(client.get(base+"/projects/"+p,headers=other),403)
        # Verify all discipline roles through real membership changes and actual task RPCs.
        for specialized,discipline in (("project_manager","other"),("architect","architecture"),("engineer","structural"),("bim_coordinator","mechanical"),("reviewer","electrical")):
            assert check(client.patch(member_path,headers=headers,json={"role":specialized})).json()["role"]==specialized
            payload={"project_id":p,"workspace_id":ws,"assignee_id":other_uid,"title":"Role-specific review","discipline":discipline}
            new_task=check(client.post(tasks,headers=headers,json=payload),201).json()
            new_url=base+"/assignments/"+new_task["id"]
            if specialized in ("architect","engineer"):
                disallowed="structural" if specialized=="architect" else "architecture"
                check(client.post(tasks,headers=headers,json={**payload,"discipline":disallowed}),403)
            check(client.patch(new_url,headers=other,json={"expected_status":"assigned","status":"in_progress"}))
            check(client.patch(member_path,headers=headers,json={"role":"viewer"}))
            check(client.patch(new_url,headers=other,json={"expected_status":"in_progress","status":"submitted"}),409)
            check(client.delete(new_url,headers=headers))
        check(client.patch(member_path,headers=headers,json={"role":"owner"}),400)
        note("Discipline roles","Actual project manager, architect, engineer, BIM coordinator and reviewer assignments; discipline rejection and immediate role downgrade")
        # Explicit file collaboration with actual scanned DXF and real live roles.
        if scanner_available():
            source_bytes=drawing()
            source=check(client.post(base+"/files/import-dxf",headers=headers,data={"job_id":j},files={"upload":("share-source.dxf",source_bytes,"application/dxf")}),201).json()
            share_path=base+"/file-shares/"
            payload={"workspace_id":ws,"project_id":p,"file_id":source["id"],"member_id":other_uid,"discipline":"structural","permission":"edit"}
            check(client.post(share_path,headers=headers,json=payload),403)  # viewer cannot receive edit
            check(client.patch(member_path,headers=headers,json={"role":"engineer"}))
            check(client.post(share_path,headers=other,json=payload),403)
            check(client.post(share_path,headers=headers,json={**payload,"discipline":"architecture"}),403)
            shared=check(client.post(share_path,headers=headers,json=payload),201).json()
            assert "bucket" not in shared and "path" not in shared
            share_url=share_path+shared["id"]
            assert check(client.get(share_url+"/download",headers=other)).content==source_bytes
            check(client.get(base+"/files/"+source["id"],headers=other),403)
            check(client.post(share_url+"/comments",headers=other,json={"body":"Check shared structural source"}),201)
            revised_bytes=drawing(revised=True)
            submitted=check(client.post(share_url+"/revisions",headers=other,files={"upload":("share-revision.dxf",revised_bytes,"application/dxf")}),201).json()
            assert submitted["version"]>source["version"] and submitted["approval_state"]=="pending_review"
            owner_version=check(client.get(base+"/files/"+submitted["id"],headers=headers)).json()
            assert owner_version["import_metadata"]["submitted_by"]==other_uid and owner_version["import_metadata"]["source_file_id"]==source["id"]
            assert len(check(client.get(share_url+"/history",headers=headers)).json()["comments"])==1
            assert check(client.get(share_url+"/history",headers=other)).json()["revisions"][0]["revision_file_id"]==submitted["id"]
            check(client.patch(member_path,headers=headers,json={"role":"viewer"}))
            check(client.get(share_url+"/download",headers=other))
            check(client.post(share_url+"/comments",headers=other,json={"body":"Forbidden edit"}),403)
            check(client.post(share_url+"/revisions",headers=other,files={"upload":("forbidden.dxf",revised_bytes,"application/dxf")}),403)
            check(client.delete(share_url,headers=other),404)
            check(client.delete(share_url,headers=headers))
            check(client.get(share_url+"/download",headers=other),404)
            check(client.get(share_url+"/history",headers=other),404)
            note("Shared CAD","Actual explicit file share, verified private download, live role downgrade, saved comment, real scanned revision with author, owner review and revocation")
        else:
            note("Shared CAD","Scanner unavailable; delegated upload not exercised","BLOCKED")
        check(client.delete(member_path,headers=headers))
        assert not any(x["id"]==task["id"] for x in check(client.get(tasks,headers=other)).json())
        note("Assignments","Real member assignment, role downgrade, owner approval, membership revocation and no implicit file access")
        check(client.get(workspace,headers=other),403)
        workspace_events = check(client.get(base+"/activity/workspace/"+ws,headers=headers)).json()
        assert {"team.member_invited","team.member_joined","permissions.access_granted","permissions.access_revoked"} <= {e["action"] for e in workspace_events}
        assert check(client.get(base+"/activity/workspace/"+ws,headers=other)).json() == []
        note("B/Members","Real API workspace creation, catalog, invite, revoke, reissue, accept, role change, removal and scoped audit history")

        email_path=base+"/notifications/email-preference"
        assert check(client.get(email_path,headers=headers)).json()["enabled"] is False
        assert check(client.put(email_path,headers=headers,json={"enabled":True})).json()["enabled"] is True
        assert check(client.get(email_path,headers=other)).json()["enabled"] is False
        # Actual database trigger and claim/finish lifecycle. No email provider
        # is invoked; the opt-out is checked before a worker could send.
        with psycopg2.connect(dsn) as con,con.cursor() as cur:
            cur.execute("INSERT INTO public.notifications(user_id,type,message) VALUES(%s,'billing_update','QA notification') RETURNING id",(uid,))
            nid=cur.fetchone()[0]
            cur.execute("SELECT notification_id,status FROM public.notification_email_outbox WHERE notification_id=%s",(nid,))
            assert cur.fetchone()==(nid,"pending")
            cur.execute("SELECT notification_id,claim_token FROM public.krafzen_claim_notification_email()")
            claimed,token=cur.fetchone()
            assert claimed==nid
        check(client.put(email_path,headers=headers,json={"enabled":False}))
        with psycopg2.connect(dsn) as con,con.cursor() as cur:
            cur.execute("SELECT public.krafzen_notification_email_allowed(%s,%s)",(uid,nid))
            assert cur.fetchone()[0] is False
            cur.execute("SELECT status FROM public.krafzen_finish_notification_email(%s,%s,'suppressed',NULL)",(nid,token))
            assert cur.fetchone()[0]=="suppressed"
        assert any(x["notification_id"]==str(nid) and x["status"]=="suppressed" for x in check(client.get(email_path,headers=headers)).json()["history"])
        assert not check(client.get(email_path,headers=other)).json()["history"]
        note("Email alerts","Real opt-in, database outbox, claim token, opt-out suppression, persisted status and tenant isolation; external delivery not exercised")
        prefs_path=base+"/notifications/preferences"
        defaults=check(client.get(prefs_path,headers=headers)).json()
        assert all(defaults.values())
        assert check(client.put(prefs_path,headers=headers,json={**defaults,"field":False})).json()["field"] is False
        assert check(client.get(prefs_path,headers=other)).json()["field"] is True
        inspection = check(client.post(base+"/field/inspections",headers=headers,json={
            "project_id":p,"title":"QA observation","description":"Recorded site observation",
            "discipline":"architecture","severity":"medium"}),201).json()
        inspection_id = inspection["id"]
        assert inspection["audit_recorded"] is True
        notes_path = base+"/field/inspections/"+inspection_id+"/notes"
        note_data = check(client.post(notes_path,headers=headers,json={"kind":"corrective_action","body":"Recheck measured clearance","due_date":"2027-01-15"}),201).json()
        check(client.post(notes_path,headers=headers,json={"kind":"comment","body":"Awaiting site confirmation"}),201)
        check(client.post(notes_path,headers=headers,json={"kind":"comment","body":"Invalid due date","due_date":"2027-01-15"}),422)
        assert any(row["id"]==note_data["id"] and row["due_date"]=="2027-01-15" for row in check(client.get(notes_path,headers=headers)).json())
        assert client.get(notes_path,headers=other).status_code in (403,404)
        assert client.post(notes_path,headers=other,json={"kind":"comment","body":"Forbidden"}).status_code in (403,404)
        note("Field","Persisted comments and due-dated corrective action, tenant isolation verified")
        status_path = base+"/field/inspections/"+inspection_id+"/status"
        check(client.patch(status_path,headers=headers,json={"status":"verified"}),409)
        denied = client.patch(status_path,headers=other,json={"status":"resolved"})
        assert denied.status_code in (403,404)
        check(client.patch(status_path,headers=headers,json={"status":"in_progress"}))
        check(client.patch(status_path,headers=headers,json={"status":"resolved"}))
        assert check(client.patch(status_path,headers=headers,json={"status":"verified"})).json()["status"] == "verified"
        records = check(client.get(base+"/field/projects/"+p+"/inspections",headers=headers)).json()
        assert any(row["id"] == inspection_id and row["status"] == "verified" for row in records)
        denied = client.get(base+"/field/projects/"+p+"/report.pdf",headers=other)
        assert denied.status_code in (403,404)
        report = client.get(base+"/field/projects/"+p+"/report.pdf",headers=headers)
        pdf(report)
        extracted = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(report.content)).pages)
        for expected in ("QA observation", "Recheck measured clearance", "2027-01-15", "Awaiting site confirmation"):
            assert expected in extracted, "Field report omitted saved observation evidence"
        note("Field","Real observation persistence, status transitions, authorization and parsed PDF report")
        assert not any(row["type"]=="field_update" for row in check(client.get(base+"/notifications/",headers=headers)).json())
        check(client.put(prefs_path,headers=headers,json=defaults))
        check(client.patch(status_path,headers=headers,json={"status":"open"}))
        assert any(row["type"]=="field_update" and row["metadata"]["source_id"]==inspection_id for row in check(client.get(base+"/notifications/",headers=headers)).json())
        check(client.post(base+"/notifications/read-all",headers=headers))
        assert check(client.get(base+"/notifications/",headers=headers,params={"unread_only":True})).json()==[]
        own_inbox = check(client.get(base+"/notifications/",headers=headers)).json()
        n_id = next(row["id"] for row in own_inbox if row["type"]=="field_update" and row["metadata"]["source_id"]==inspection_id)
        unread_path = base+"/dashboard/notifications/"+n_id+"/unread"
        check(client.patch(unread_path,headers=other),404)
        assert check(client.patch(unread_path,headers=headers)).json()["read"] is False
        assert any(row["id"]==n_id and not row["is_read"] for row in check(client.get(base+"/notifications/",headers=headers,params={"unread_only":True})).json())
        check(client.patch(base+"/dashboard/notifications/"+n_id+"/read",headers=headers))
        note("Notifications","Persistent preferences, real field events, read/unread transitions and tenant isolation verified")
        forbidden=client.get(base+"/projects/"+p,headers=other)
        assert forbidden.status_code in (403,404)
        note("A","Different paid account cannot open project")
        command_path=base+"/cad/rooms/interpret"
        command={"project_id":p,"command":"room QA Office width 5000 mm length 4 m wall 200 mm; door south at 1 m width 900 mm; window north at 2 m width 1.2 m"}
        check(client.post(command_path,json=command),401)
        assert client.post(command_path,headers=other,json=command).status_code in (403,404)
        check(client.post(command_path,headers=headers,json={**command,"command":"room without explicit units"}),422)
        from app.core.config import settings
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("SELECT plan_requests_remaining FROM public.user_subscriptions WHERE user_id=%s",(uid,))
            before_interpret=cur.fetchone()[0]
        assert not settings.GEMINI_ALLOW_PAID_ROOM_INTERPRETATION
        check(client.post(command_path,headers=headers,json={**command,"mode":"gemini"}),503)
        candidate=check(client.post(command_path,headers=headers,json=command)).json()
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("SELECT plan_requests_remaining FROM public.user_subscriptions WHERE user_id=%s",(uid,))
            assert cur.fetchone()[0]==before_interpret
        assert candidate["mode"]=="local" and candidate["requires_confirmation"] is True
        assert candidate["engineering_accuracy_verified"] is False
        assert candidate["spec"]["exterior_width_m"]==5 and len(candidate["spec"]["openings"])==2
        native=check(client.post(base+"/cad/rooms",headers=headers,json={"project_id":p,"job_id":j,**candidate["spec"]}),201).json()
        native_id=native["file"]["id"]
        native_signed=check(client.get(base+"/files/"+native_id+"/signed-url",headers=headers)).json()["signed_url"]
        assert urlsplit(native_signed).hostname in {"localhost","127.0.0.1"}
        native_bytes=requests.get(native_signed,timeout=20)
        assert native_bytes.status_code==200
        native_doc=ezdxf.read(io.StringIO(native_bytes.content.decode("utf-8")))
        assert native_doc.units==6
        assert {"WALLS","DOORS","WINDOWS","JAMBS","DIMENSIONS","NOTES"}.issubset({e.dxf.layer for e in native_doc.modelspace()})
        assert len(native_doc.modelspace().query("DIMENSION"))>=2
        assert not native_doc.audit().errors
        note("Structured CAD","Explicit command interpreted; review required; confirmed native layered file persisted and parsed; unauthorized/invalid request rejected")
        cad=check(client.post(base+"/cad/rooms",headers=headers,json={
            "project_id":p,"job_id":j,"room_name":"QA room","exterior_width_m":5,
            "exterior_length_m":4,"wall_thickness_m":0.2}),201).json()
        assert cad["geometry"]["autocad_insunits"]==6
        fid=cad["file"]["id"]
        file=check(client.get(base+"/files/"+fid,headers=headers)).json()
        assert file["id"]==fid
        signed=check(client.get(base+"/files/"+fid+"/signed-url",headers=headers)).json()
        assert signed.get("signed_url") or signed.get("signedUrl") or signed.get("url")
        # Verify browser REST writes cannot replace trusted storage metadata.
        browser = requests.patch(api + "/rest/v1/files?id=eq." + fid,
            headers={"apikey": anon, **headers, "Prefer": "return=representation"},
            json={"path": "untrusted/replacement.dxf"}, timeout=20)
        assert browser.status_code in (401, 403), f"Browser metadata mutation HTTP {browser.status_code}"
        note("A","Direct browser metadata modification rejected")
        events=check(client.get(base+"/dashboard/activity",headers=headers,params={"project_id":p})).json()["events"]
        assert any(e.get("action") == "file.uploaded" and e.get("entity_id") == fid for e in events)
        assert any(e.get("action") == "revision.created" and e.get("entity_id") == fid for e in events)
        assert check(client.get(base+"/dashboard/activity",headers=other,params={"project_id":p})).json()["events"] == []
        note("A","Real canonical file and revision audit events; cross-account isolation")
        note("A","Real dimensioned CAD generation persisted in private storage; signed link")
        # Check actual signed storage bytes and dimensional DXF entities.
        signed_path = signed.get("signed_url") or signed.get("signedUrl") or signed.get("url")
        signed_parsed = urlsplit(signed_path)
        assert signed_parsed.hostname in {"127.0.0.1", "localhost"}
        downloaded = requests.get(signed_path, timeout=20)
        assert downloaded.status_code == 200
        doc = ezdxf.read(io.StringIO(downloaded.content.decode("utf-8")))
        assert doc.header["$INSUNITS"] == 6
        assert len(doc.modelspace().query("DIMENSION")) >= 2
        note("A","Downloaded private DXF parses with real dimension entities and metre units")
        question={"session_id":linked["id"],"question":'/drawing inspect '+json.dumps(file["name"])}
        source_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json=question)).json()
        assert source_answer["file_id"]==fid and source_answer["mode"]=="local_project_file_query"
        assert source_answer["source_sha256"]==__import__("hashlib").sha256(downloaded.content).hexdigest()
        assert '"dimension_count": 2' in source_answer["validated_response"]
        assert any(m["id"]==source_answer["message_id"] for m in check(client.get(base+"/chat/history/"+linked["id"],headers=headers)).json()["messages"])
        check(client.post(base+"/chat/project-file-query",headers=other,json=question),404)
        check(client.post(base+"/chat/project-file-query",headers=headers,json={**question,"question":'/drawing inspect "missing.dxf"'}),404)
        note("Source CAD chat","Named actual DXF inspection returns source hash, dimension evidence and persistent response; tenant denial")

        # Brand-new project must support native drawing without pre-created jobs.
        fresh=check(client.post(base+"/projects/",headers=headers,json={"input_text":"Project-first QA"}),201).json()["id"]
        assert check(client.get(base+"/jobs/",headers=headers,params={"project_id":fresh})).json()==[]
        simple_room={"project_id":fresh,"room_name":"Project-first room","exterior_width_m":5,"exterior_length_m":4,"wall_thickness_m":.2,"openings":[]}
        assert client.post(base+"/cad/rooms",headers=other,json=simple_room).status_code in (403,404)
        check(client.post(base+"/cad/rooms",headers=headers,json={**simple_room,"exterior_width_m":0.1}),422)
        assert check(client.get(base+"/jobs/",headers=headers,params={"project_id":fresh})).json()==[]
        new_room=check(client.post(base+"/cad/rooms",headers=headers,json=simple_room),201).json()["file"]
        assert new_room["job_id"] and new_room["project_id"]==fresh
        layers=check(client.get(base+"/reviews/files/"+new_room["id"]+"/layers",headers=headers)).json()
        assert layers["file_id"]==new_room["id"] and layers["insunits"]==6
        assert {"WALLS","DIMENSIONS","NOTES"}.issubset({row["name"] for row in layers["layers"]})
        assert layers["engineering_accuracy_verified"] is False
        assert client.get(base+"/reviews/files/"+new_room["id"]+"/layers",headers=other).status_code in (403,404)
        note("CAD layer viewer","Actual private saved geometry inspected with real layers, units, and cross-account denial")
        wall=next(s for layer in layers["layers"] if layer["name"]=="WALLS" for s in layer["shapes"])
        edit_path=base+"/reviews/files/"+new_room["id"]+"/entity-edit"
        operation={"source_sha256":layers["source_sha256"],"operation":{"action":"copy","handle":wall["handle"],"dx":0.3,"dy":0.2}}
        assert client.post(edit_path+"/preview",headers=other,json=operation).status_code in (403,404)
        candidate=check(client.post(edit_path+"/preview",headers=headers,json=operation)).json()
        assert candidate["requires_confirmation"] and candidate["drawing"]["entity_count"]==layers["entity_count"]+1
        check(client.post(edit_path,headers=headers,json={**operation,"expected_edit_sha256":"0"*64}),409)
        revision=check(client.post(edit_path,headers=headers,json={**operation,"expected_edit_sha256":candidate["edit_sha256"]}),201).json()
        assert revision["file"]["version"]==2 and revision["geometry"]["parent_file_id"]==new_room["id"]
        assert check(client.get(base+"/reviews/files/"+new_room["id"]+"/layers",headers=headers)).json()["source_sha256"]==layers["source_sha256"]
        note("Entity edit","Native copy preview and actual private immutable DXF revision, wrong hash and cross-account denied")
        revision_inbox=check(client.get(base+"/notifications/",headers=headers)).json()
        assert any(n["type"]=="revision_update" and n["metadata"]["source_id"]==revision["file"]["id"] for n in revision_inbox)
        assert not any(n["type"]=="revision_update" and n["metadata"]["source_id"]==revision["file"]["id"] for n in check(client.get(base+"/notifications/",headers=other)).json())
        note("Notifications","Saved native revision emits owner-only persisted notification")


        catalog=check(client.get(base+"/files/project/"+fresh,headers=headers)).json()
        assert {row["id"] for row in catalog}=={new_room["id"],revision["file"]["id"]}
        check(client.get(base+"/files/project/"+fresh,headers=other),404)
        check(client.post(base+"/cad/rooms",headers=headers,json={**simple_room,"job_id":j}),404)
        if scanner_available():
            scanned=check(client.post(base+"/files/import-dxf",headers=headers,
                data={"project_id":fresh},files={"upload":("project-first-source.dxf",drawing(),"application/dxf")}),201).json()
            assert scanned["project_id"]==fresh and scanned["job_id"]!=new_room["job_id"]
            catalog=check(client.get(base+"/files/project/"+fresh,headers=headers)).json()
            assert {row["id"] for row in catalog}=={new_room["id"],revision["file"]["id"],scanned["id"]}
            assert check(client.get(base+"/files/project/"+fresh,headers=headers,params={"limit":1,"offset":1})).json()
            assert client.post(base+"/files/import-dxf",headers=other,data={"project_id":fresh},
                files={"upload":("foreign.dxf",drawing(),"application/dxf")}).status_code in (403,404)
        check(client.post(base+"/projects/"+fresh+"/archive",headers=headers))
        check(client.post(base+"/cad/rooms",headers=headers,json=simple_room),409)
        check(client.post(base+"/projects/"+fresh+"/restore",headers=headers))
        note("Project-first","Actual no-job project generates native CAD, automatic source records, canonical file catalog and tenant/archive isolation")

        layout_spec={"name":"Native layout QA","rooms":[
            {"room_name":"Office","x_m":0,"y_m":0,"exterior_width_m":5,"exterior_length_m":4,"wall_thickness_m":.2,
             "openings":[{"kind":"door","side":"east","offset_m":1,"clear_width_m":.9},{"kind":"window","side":"north","offset_m":2,"clear_width_m":1.2}]},
            {"room_name":"Meeting","x_m":5,"y_m":0,"exterior_width_m":4,"exterior_length_m":4,"wall_thickness_m":.2,
             "openings":[{"kind":"door","side":"west","offset_m":1,"clear_width_m":.9}]}
        ]}
        layout_path=base+"/cad/layouts"
        layout_request={"project_id":p,"spec":layout_spec}
        check(client.post(layout_path+"/preview",json=layout_request),401)
        assert client.post(layout_path+"/preview",headers=other,json=layout_request).status_code in (403,404)
        layout=check(client.post(layout_path+"/preview",headers=headers,json=layout_request)).json()
        assert layout["requires_confirmation"] and layout["geometry"]["room_count"]==2
        assert layout["geometry"]["adjacencies"][0]["paired_door_count"]==1
        create_layout={**layout_request,"expected_spec_sha256":layout["geometry"]["spec_sha256"]}
        check(client.post(layout_path,headers=headers,json={**create_layout,"expected_spec_sha256":"0"*64}),409)
        saved_layout=check(client.post(layout_path,headers=headers,json=create_layout),201).json()
        layout_id=saved_layout["file"]["id"]
        assert client.get(base+"/files/"+layout_id,headers=other).status_code in (403,404)
        layout_url=check(client.get(base+"/files/"+layout_id+"/signed-url",headers=headers)).json()["signed_url"]
        assert urlsplit(layout_url).hostname in {"127.0.0.1","localhost"}
        layout_bytes=requests.get(layout_url,timeout=20)
        assert layout_bytes.status_code==200
        layout_doc=ezdxf.read(io.StringIO(layout_bytes.content.decode("utf-8")))
        assert layout_doc.units==6 and len(layout_doc.modelspace().query("DIMENSION"))==4
        assert not layout_doc.audit().errors
        note("Native layout","Actual two-room shared-door geometry, explicit confirmation, private persisted CAD artifact and tenant denial")

        edit_path=base+"/cad/rooms/"+fid
        command={"command":"set width to 6000 mm"}
        proposed=check(client.post(edit_path+"/edit-preview",headers=headers,json=command)).json()
        assert proposed["geometry"]["exterior_width_m"]==6
        check(client.post(edit_path+"/edit",headers=headers,json=command),422)
        assert client.post(edit_path+"/edit-preview",headers=other,json=command).status_code in (403,404)
        revised=check(client.post(edit_path+"/edit",headers=headers,json={**command,"expected_sha256":proposed["source_sha256"]}),201).json()
        assert revised["file"]["id"]!=fid and revised["geometry"]["parent_file_id"]==fid
        assert revised["geometry"]["exterior_width_m"]==6
        assert check(client.get(base+"/files/"+fid,headers=headers)).json()["import_metadata"]["exterior_width_m"]==5
        note("CAD","Explicit-unit command preview, confirmed source-linked revision, original preserved and tenant denial")

        preview=check(client.get(base+"/reviews/files/"+fid+"/preview.svg",headers=headers))
        assert b"<svg" in preview.content
        note("A","Actual CAD preview SVG")
        red=check(client.post(base+"/reviews/files/"+fid+"/redlines",headers=headers,json={
            "kind":"comment","x":0.25,"y":0.25,"comment":"Review fixture","severity":"info"}),201).json()["id"]
        assert any(x["id"]==red for x in check(client.get(base+"/reviews/files/"+fid+"/redlines",headers=headers)).json())
        check(client.patch(base+"/reviews/redlines/"+red,headers=headers,json={"status":"resolved"}))
        note("A","Saved redline, reopened and resolved")
        engineering_events=check(client.get(base+"/dashboard/activity",headers=headers,params={"project_id":p,"limit":100})).json()["events"]
        assert any(e["action"]=="redline.created" and e["entity_id"]==red and e["actor_user_id"]==inspection["created_by"] for e in engineering_events)
        assert any(e["action"]=="redline.status_changed" and e["entity_id"]==red and e["metadata"]["previous_status"]=="open" and e["metadata"]["updated_status"]=="resolved" for e in engineering_events)
        assert any(e["action"]=="field.status_changed" and e["entity_id"]==inspection_id and e["metadata"]["updated_status"]=="verified" for e in engineering_events)
        assert any(e["action"]=="field.note_created" and e["entity_id"]==note_data["id"] for e in engineering_events)
        assert any(e["action"]=="report.field_generated" for e in engineering_events)
        note("Activity","Real redline and field status transitions and generated report persisted in project timeline")

        assessment=check(client.post(base+"/compliance/ada-measurements",headers=headers,json={
            "project_id":p,"source_file_id":fid,
            "jurisdiction":{"state":"Test State","municipality":"Test City",
              "project_address":"123 QA Test Street","occupancy":"Residential","building_type":"Residential",
              "standard_edition":"2010_ADA","ada_applicability_confirmed":True},
            "measurements":{"door_kind":"manual_swinging","door_clear_width_in":32,
              "doorway_depth_in":10,"door_measured_at_90_degrees":True,
              "accessible_route_clear_width_in":36,"route_exception_applies":False,
              "ramp_rise_in":6,"ramp_horizontal_run_in":72,"new_construction":True,
              "ramp_alteration_exception_applies":False}}),201).json()
        assert assessment["result"]["complete_code_compliance_determined"] is False
        assert assessment["result"]["counts"]["pass"]==3
        assert any(x["id"]==assessment["id"] for x in check(client.get(base+"/compliance/projects/"+p+"/ada-measurements",headers=headers)).json())
        note("A","ADA measurement screening and persisted findings (test applicability only)")
        catalog=check(client.get(base+"/compliance/multidiscipline/catalog",headers=headers)).json()["rules"]
        assert len(catalog)>=22 and len({row["code_family"] for row in catalog})==9
        entries=[{"rule_id":"ADA-305.3-width","adopted_edition":"2010","element_reference":"QA clear space","applicability_confirmed":True,"measured":30},
                 {"rule_id":"NEC-110.26A2-width","adopted_edition":"2023","element_reference":"QA panel","applicability_confirmed":True,"measured":30,"extra_value":40},
                 {"rule_id":"IPC-405.3.1-front","adopted_edition":"unknown","element_reference":"QA fixture","applicability_confirmed":True,"measured":21}]
        payload={"project_id":p,"source_file_id":fid,"jurisdiction":{"state":"QA State","municipality":"QA City","project_address":"123 QA Test Street","occupancy":"B","building_type":"Office","adoption_reference":"Synthetic QA reference only","reviewer_name":"QA reviewer","reviewer_credential":"Synthetic test, not a professional credential","local_amendments_reviewed_no_conflict":True},"entries":entries}
        path=base+"/compliance/multidiscipline/assessments"
        multi=check(client.post(path,headers=headers,json=payload),201).json()
        assert multi["result"]["counts"]=={"pass":1,"fail":1,"unknown":1}
        assert multi["result"]["rule_results"][0]["evidence"]["source_file_version"]==1
        assert client.post(path,headers=other,json=payload).status_code in (403,404)
        check(client.post(path,headers=headers,json={**payload,"entries":[entries[0],entries[0]]}),422)
        review_path=base+"/compliance/assessments/"+multi["id"]+"/review"
        declaration={"disposition":"reviewed","reviewer_name":"QA reviewer","reviewer_credential":"Synthetic QA only","review_reference":"QA-REVIEW-001","notes":"Isolated acceptance fixture, not professional approval.","record_is_reviewer_supplied":True}
        assert client.post(review_path,headers=other,json=declaration).status_code in (403,404)
        reviewed=check(client.post(review_path,headers=headers,json=declaration)).json()
        assert reviewed["result"]["rule_results"]==multi["result"]["rule_results"]
        assert reviewed["result"]["review_attestation"]["credential_independently_verified"] is False
        check(client.post(review_path,headers=headers,json=declaration),409)
        report=check(client.get(base+"/compliance/assessments/"+multi["id"]+"/report.pdf",headers=headers))
        extracted=" ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(report.content)).pages)
        assert "QA-REVIEW-001" in extracted and "QA reviewer" in extracted
        note("Compliance","Real catalog, pass/fail/unknown, duplicate rejection, owner isolation, atomic review declaration, retained rules and report PDF")
        assert multi["audit_recorded"] and reviewed["audit_recorded"]
        assert report.headers.get("X-Krafzen-Audit-Recorded")=="true"
        events=check(client.get(base+"/dashboard/activity",headers=headers,params={"project_id":p,"limit":100})).json()["events"]
        assert any(e["action"]=="compliance.review_recorded" and e["entity_id"]==multi["id"] for e in events)

        # Additional compliance routes become available after their separate PR is merged.
        paths=client.get("/openapi.json").json()["paths"]
        if base+"/compliance/assessments/{assessment_id}/report.pdf" in paths:
            pdf(client.get(base+"/compliance/assessments/"+assessment["id"]+"/report.pdf",headers=headers))
            note("A","Saved compliance PDF download and parse")
        else:
            note("A","Saved compliance PDF route not yet in this revision","BLOCKED")
        check(client.post(base+"/projects/"+p+"/archive",headers=headers))
        check(client.post(base+"/projects/"+p+"/restore",headers=headers))
        assert check(client.get(base+"/projects/"+p,headers=headers)).json()["id"]==p
        note("A","Project archive, restore and reopen")
        note("A","Full browser drawing dimensions and queued CAD/DWG export","NOT_RUN")

        if scanner_available():
            a=upload(j,"original.dxf",drawing())
            b=upload(j,"revised.dxf",drawing(100,-50,True))
            note("A/D","Actual scanned original and revised DXF imports")
            # Open actual imported DXF in the original chat, preserving bytes and version.
            editing_doc=ezdxf.new("R2010");editing_doc.units=6
            editing_line=editing_doc.modelspace().add_line((0,0),(3,0))
            stream=io.StringIO();editing_doc.write(stream);editing_raw=stream.getvalue().encode()
            editing_id=upload(j,"chat-edit-source.dxf",editing_raw)
            opened=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":linked["id"],"message":'/open "chat-edit-source.dxf"'})).json()
            opened_evidence=check(client.get(base+"/chat/message/"+opened["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert opened_evidence["mode"]=="native_measured" and opened_evidence["geometry"]=={}
            assert opened_evidence["source_sha256"]==__import__("hashlib").sha256(editing_raw).hexdigest()
            payload={"image_url":opened["image_url"],"message_id":opened["message_id"],"file_type":"dxf"}
            assert check(client.post(base+"/chat/design-file",headers=headers,json=payload)).content==editing_raw
            annotated=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":linked["id"],"message":'/entity text "Review required" at 1 1 height 0.2 drawing units layer "NOTES"',"previous_image_url":opened["image_url"]})).json()
            annotated_evidence=check(client.get(base+"/chat/message/"+annotated["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert annotated_evidence["file_id"]!=opened_evidence["file_id"]
            assert annotated_evidence["geometry"]=={} and annotated_evidence["insunits"]==6
            assert any(l["name"]=="NOTES" and any(s.get("text")=="Review required" for s in l["shapes"]) for l in annotated_evidence["layers"])
            assert check(client.post(base+"/chat/design-file",headers=headers,json=payload)).content==editing_raw
            check(client.get(base+"/chat/message/"+opened["message_id"]+"/drawing-evidence",headers=other),404)
            note("Imported CAD chat","Actual scanned DXF opens in original canvas, exact original export, native text annotation persisted separately, units and access retained")
            rectangle=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":linked["id"],"message":'/entity rectangle from 0 0 to 4 3 drawing units layer "GEOMETRY"',"previous_image_url":annotated["image_url"]})).json()
            offset=check(client.post(base+"/chat/generate",headers=headers,json={"session_id":linked["id"],"message":f'/entity offset line {editing_line.dxf.handle} by 0.5 drawing units',"previous_image_url":rectangle["image_url"]})).json()
            offset_evidence=check(client.get(base+"/chat/message/"+offset["message_id"]+"/drawing-evidence",headers=headers)).json()
            assert offset_evidence["insunits"]==6 and offset_evidence["geometry"]=={}
            assert any(l["name"]=="GEOMETRY" and any(s.get("entity_type")=="LWPOLYLINE" for s in l["shapes"]) for l in offset_evidence["layers"])
            revised_bytes=check(client.post(base+"/chat/design-file",headers=headers,json={"image_url":offset["image_url"],"message_id":offset["message_id"],"file_type":"dxf"})).content
            revised_doc=ezdxf.read(io.StringIO(revised_bytes.decode()))
            assert len(revised_doc.modelspace().query("LINE"))==2
            assert any(tuple(e.dxf.start)==(0,0.5,0) and tuple(e.dxf.end)==(3,0.5,0) for e in revised_doc.modelspace().query("LINE"))
            assert len(revised_doc.modelspace().query("LWPOLYLINE"))==1
            assert check(client.post(base+"/chat/design-file",headers=headers,json=payload)).content==editing_raw
            note("Native CAD tools","Real rectangle and parallel line offset persisted as native DXF entities in a new revision; original byte export unchanged")



            from PIL import Image,ImageDraw,ImageFont
            crop=Image.new("RGB",(1000,400),"white")
            ImageDraw.Draw(crop).text((80,80),"ROOM 101 WIDTH 3200 MM",font=ImageFont.truetype("DejaVuSans.ttf",42),fill="black")
            buf=io.BytesIO();crop.save(buf,format="PNG")
            image=check(client.post(base+"/files/import-document",headers=headers,data={"job_id":j},files={"upload":("ocr-fixture.png",buf.getvalue(),"image/png")}),201).json()
            meta=check(client.get(base+"/files/"+image["id"],headers=headers)).json()["import_metadata"]
            assert meta["optical_character_recognition_performed"] and "3200" in meta["ocr_text_excerpt"] and meta["ocr_measurements_verified"] is False
            assert client.get(base+"/files/"+image["id"],headers=other).status_code in (403,404)
            note("OCR","Actual scanned drawing image, Tesseract evidence and persisted text; source remains unverified")
            invalid=client.post(base+"/files/import-revit-bridge",headers=headers,data={"job_id":j,"confirmed":"true"},files={"source":("invalid.rvt",b"not a Revit file"*80,"application/octet-stream"),"upload":("invalid.ifc",b"not IFC","application/octet-stream")})
            check(invalid,422)
            note("RVT","Invalid native source rejected; real Autodesk desktop export remains NOT_RUN")
            duplicate=ezdxf.new("R2000");duplicate.header["$INSUNITS"]=4
            duplicate.modelspace().add_line((0,0),(1000,0));duplicate.modelspace().add_line((1000,0),(0,0))
            stream=io.StringIO();duplicate.write(stream)
            did=upload(j,"duplicate-lines.dxf",stream.getvalue().encode())
            found=check(client.get(base+"/reviews/files/"+did+"/findings",headers=headers)).json()
            assert found["finding_count"]==1 and found["findings"][0]["kind"]=="coincident_line"
            assert client.get(base+"/reviews/files/"+did+"/findings",headers=other).status_code in (403,404)
            note("Reviews","Real scanned duplicate-line drawing with exact source-backed diagnostic and tenant denial")
            check(client.get(base+"/reviews/files/"+did+"/findings",headers=headers))
            review_inbox=check(client.get(base+"/notifications/",headers=headers)).json()
            assert sum(n["type"]=="review_completed" and n["metadata"]["source_id"]==did for n in review_inbox)==1
            assert any(n["type"]=="import_failed" and n["metadata"]["http_status"]==422 for n in review_inbox)
            note("Notifications","Real failed import and source review notify; repeated same-source review deduplicates")
            inbox_path = base + "/dashboard/notifications"
            unread = check(client.get(inbox_path,headers=headers,params={"unread_only":True,"limit":1})).json()
            assert unread["total"] >= 2 and len(unread["notifications"]) == 1
            notification = next(n for n in check(client.get(inbox_path,headers=headers,params={"unread_only":True,"limit":100})).json()["notifications"] if n["title"]=="Import completed")
            assert notification["read"] is False
            second = check(client.get(inbox_path,headers=headers,params={"unread_only":True,"limit":1,"offset":1})).json()
            assert second["notifications"][0]["id"] != unread["notifications"][0]["id"]
            notification_id = notification["id"]
            check(client.patch(inbox_path+"/"+notification_id+"/read",headers=other),404)
            assert all(row["id"] != notification_id for row in check(client.get(inbox_path,headers=other)).json()["notifications"])
            check(client.patch(inbox_path+"/"+notification_id+"/read",headers=headers))
            refreshed = check(client.get(inbox_path,headers=headers)).json()["notifications"]
            assert any(row["id"] == notification_id and row["read"] for row in refreshed)
            assert all(row["id"] != notification_id for row in check(client.get(inbox_path,headers=headers,params={"unread_only":True})).json()["notifications"])
            direct = check(client.get(base+"/notifications/",headers=headers)).json()
            assert any(row["id"] == notification_id and row["is_read"] for row in direct)
            note("Notifications","Real scanned import emits a persisted inbox notification; pagination, read-state persistence and tenant isolation verified")
            result=check(client.post(base+"/asbuilt/compare",headers=headers,json={
              "project_id":p,"original_file_id":a,"revised_file_id":b,
              "alignment":{"original":{"x":0,"y":0},"revised":{"x":100,"y":-50},
                "same_reference_point_confirmed":True}}),201).json()
            assert result["result"]["added_count"]==1 and result["result"]["unchanged_count"]==2
            assert result["result"]["removed_count"]==0
            assert any(x["id"]==result["id"] for x in check(client.get(base+"/asbuilt/projects/"+p+"/comparisons",headers=headers)).json())
            pdf(client.get(base+"/asbuilt/comparisons/"+result["id"]+"/report.pdf",headers=headers))
            note("A/D","Aligned comparison, expected geometry difference, saved history and parsed PDF")
            comment_path=base+"/asbuilt/comparisons/"+result["id"]+"/comments"
            comment=check(client.post(comment_path,headers=headers,json={"body":"QA review: remeasure revised drawing"}),201).json()
            assert comment["audit_recorded"] is True
            assert any(x["id"]==comment["id"] for x in check(client.get(comment_path,headers=headers)).json())
            check(client.post(comment_path,headers=headers,json={"body":"   "}),422)
            assert client.get(comment_path,headers=other).status_code in (403,404)
            assert client.post(comment_path,headers=other,json={"body":"Forbidden"}).status_code in (403,404)
            report=client.get(base+"/asbuilt/comparisons/"+result["id"]+"/report.pdf",headers=headers)
            pdf(report)
            assert "QA review: remeasure revised drawing" in "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(report.content)).pages)
            note("As-built comments","Actual saved review comment, audit, tenant isolation and parsed report evidence")

            from reportlab.pdfgen import canvas as pdf_canvas
            from zipfile import ZipFile
            def fixture_pdf(label):
                output=io.BytesIO()
                drawing_pdf=pdf_canvas.Canvas(output,pagesize=(200,200))
                drawing_pdf.drawString(20,150,label)
                drawing_pdf.showPage()
                drawing_pdf.save()
                return output.getvalue()
            def import_document(name,raw,mime):
                record=check(client.post(base+"/files/import-document",headers=headers,
                    data={"job_id":j},files={"upload":(name,raw,mime)}),201).json()
                assert record["file_type"]==name.rsplit(".",1)[-1]
                assert record["import_metadata"]["malware_scan_completed"] is True
                assert record["import_metadata"]["format"]==record["file_type"]
                return record["id"]
            pdf_a=import_document("original.pdf",fixture_pdf("Revision A"),"application/pdf")
            pdf_b=import_document("revised.pdf",fixture_pdf("Revision B"),"application/pdf")
            payload={"project_id":p,"original_file_id":pdf_a,"revised_file_id":pdf_b,"drawing_format":"pdf"}
            comparison=check(client.post(base+"/asbuilt/compare",headers=headers,json=payload),201).json()
            assert comparison["result"]["changed_count"]==1
            assert comparison["result"]["pages"][0]["changed_pixels"]>0
            assert comparison["result"]["comparison_complete"] is False
            assert comparison["audit_recorded"]
            report_path=base+"/asbuilt/comparisons/"+comparison["id"]+"/report.pdf"
            pdf(client.get(report_path,headers=headers))
            check(client.get(report_path,headers=other),404)
            assert any(x["id"]==comparison["id"] for x in check(client.get(base+"/asbuilt/projects/"+p+"/comparisons",headers=headers)).json())
            assert client.post(base+"/asbuilt/compare",headers=other,json=payload).status_code in (403,404)
            check(client.post(base+"/asbuilt/compare",headers=headers,json={**payload,"revised_file_id":a}),415)
            note("As-built PDF","Actual scanned PDF pair, raster changes, saved source evidence, PDF report and tenant denial")
            # Standards-based OOXML fixtures, using only the standard library.
            # No heavyweight test-only office dependencies on the deployed backend.
            doc_buffer=io.BytesIO()
            with ZipFile(doc_buffer,"w") as archive:
                archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
                archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
                archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Engineering inspection record</w:t></w:r></w:p><w:sectPr/></w:body></w:document>')
            sheet_buffer=io.BytesIO()
            with ZipFile(sheet_buffer,"w") as archive:
                archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
                archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
                archive.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Quantities" sheetId="1" r:id="rId1"/></sheets></workbook>')
                archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
                archive.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Element</t></is></c><c r="B1" t="inlineStr"><is><t>Length_mm</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Wall</t></is></c><c r="B2"><v>1000</v></c></row></sheetData></worksheet>')
            zip_buffer=io.BytesIO()
            with ZipFile(zip_buffer,"w") as archive:
                archive.writestr("inspection.txt","Inspection fixture")
            for name,raw,mime in [
                ("inspection.docx",doc_buffer.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                ("quantities.xlsx",sheet_buffer.getvalue(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                ("quantities.csv",b"Element,Length_mm\nWall,1000\n","text/csv"),
                ("inspection.zip",zip_buffer.getvalue(),"application/zip")]:
                imported=import_document(name,raw,mime)
                denied=client.get(base+"/files/"+imported,headers=other)
                assert denied.status_code in (403,404)
            check(client.post(base+"/files/import-document",headers=headers,data={"job_id":j},
                files={"upload":("corrupt.pdf",b"not a PDF","application/pdf")}),422)
            note("Document imports","Real scanned PDF, DOCX, XLSX, CSV and ZIP imports with metadata persistence and access checks; corrupt PDF rejected")

            assert result["audit_recorded"]
            events=check(client.get(base+"/dashboard/activity",headers=headers,params={"project_id":p,"limit":100})).json()["events"]
            assert any(e["action"]=="asbuilt.comparison_created" and e["entity_id"]==result["id"] for e in events)
            assert any(e["action"]=="report.asbuilt_generated" and e["entity_id"]==result["id"] for e in events)

            bp,bj=project("BIM QA fixture")
            with tempfile.TemporaryDirectory() as tmp:
                first,_=create_real_solid(Path(tmp)/"a.ifc")
                second,_=create_real_solid(Path(tmp)/"b.ifc",offset=(0.2,0.02,0.5),dims=(0.8,0.08,1))
            a=upload(bj,"a.ifc",first)
            b=upload(bj,"b.ifc",second)
            note("C","Real IFC scanned import and second model")
            query_path = base+"/bim/files/"+a+"/query"
            answer = check(client.post(query_path,headers=headers,json={"mode":"count","entity_class":"IfcWall"})).json()
            assert answer["result"]["match_count"] == 1 and answer["source_sha256"]
            elements = check(client.post(query_path,headers=headers,json={"mode":"elements","entity_class":"IfcWall"})).json()["result"]["elements"]
            assert len(elements) == 1 and elements[0]["name"] == "Measured 2m wall"
            assert check(client.post(query_path,headers=headers,json={"mode":"properties","element_guid":elements[0]["guid"]})).json()["result"]["element"]["guid"] == elements[0]["guid"]
            assert client.post(query_path,headers=other,json={"mode":"count"}).status_code in (403,404)
            note("C","Source-bound IFC count, element inventory and property lookup; cross-account access denied")
            bim_session=check(client.post(base+"/chat/session",headers=headers,json={"project_id":bp})).json()
            model_question={"session_id":bim_session["id"],"question":'/model count IfcWall in "a.ifc"'}
            model_answer=check(client.post(base+"/chat/project-file-query",headers=headers,json=model_question)).json()
            assert model_answer["file_id"]==a and model_answer["source_sha256"]==answer["source_sha256"]
            assert "1 matching IfcWall" in model_answer["validated_response"]
            check(client.post(base+"/chat/project-file-query",headers=other,json=model_question),404)
            check(client.post(base+"/chat/project-file-query",headers=headers,json={**model_question,"session_id":linked["id"]}),404)
            note("Source BIM chat","Named saved IFC query counts actual walls, persists source hash and prevents cross-project access")
            natural=check(client.post(base+"/chat/project-file-query",headers=headers,json={**model_question,"question":'How many walls are in "a.ifc"?' })).json()
            assert natural["file_id"]==a and natural["source_sha256"]==answer["source_sha256"]
            check(client.post(base+"/chat/project-file-query",headers=headers,json={**model_question,"question":"How many walls are in this model?"}),409)
            note("Natural BIM questions","Natural-language source count matches actual IFC; multiple model ambiguity rejected")


            mesh=check(client.get(base+"/bim/files/"+a+"/mesh",headers=headers)).json()
            assert mesh["mesh"]["elements"]
            note("C","Actual source-derived 3D geometry")
            clash=check(client.post(base+"/bim/projects/"+bp+"/spatial-screens",headers=headers,json={
                "primary_file_id":a,"secondary_file_id":b,"same_origin_axes_and_scale_confirmed":True,
                "mode":"native_coordination","clearance_m":0.05}),201).json()
            assert clash["result"]["hard_clashes_confirmed"]>=1
            assert any(x["id"]==clash["id"] for x in check(client.get(base+"/bim/projects/"+bp+"/spatial-screens",headers=headers)).json())
            note("C","Native IFC hard clash and persisted result")
            validation_path=base+"/bim/files/"+a+"/validations"
            diagnostic=check(client.post(validation_path,headers=headers),201).json()
            assert diagnostic["result"]["geometry_checked_count"]==1
            assert diagnostic["result"]["geometry_failed_count"]==0
            assert diagnostic["result"]["complete_model_validity_determined"] is False
            assert any(x["id"]==diagnostic["id"] for x in check(client.get(validation_path,headers=headers)).json())
            assert client.get(validation_path,headers=other).status_code in (403,404)
            note("C","Real native IFC validation evidence, history and cross-account isolation")
            revision=check(client.post(base+"/bim/projects/"+bp+"/spatial-screens",headers=headers,json={
                "primary_file_id":a,"secondary_file_id":b,"same_origin_axes_and_scale_confirmed":True,
                "mode":"revision_comparison","include_semantic_evidence":True}),201).json()
            assert revision["result"]["method"]=="ifc_guid_mesh_revision_v1"
            assert revision["result"]["revision"]["counts"]=={"added_to_mesh":1,"removed_from_mesh":1}
            note("C","Actual bounded IFC revision comparison and saved evidence")
            for saved in (clash,revision):
                report_path=base+"/bim/projects/"+bp+"/spatial-screens/"+saved["id"]+"/report.pdf"
                response=check(client.get(report_path,headers=headers))
                pdf(response)
                extracted=" ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(response.content)).pages)
                assert saved["id"] in extracted and saved["result"]["method"] in extracted
                assert all(source["sha256"] in extracted for source in saved["result"]["source_files"])
                assert response.headers.get("X-Krafzen-Audit-Recorded")=="true"
                assert client.get(report_path,headers=other).status_code in (403,404)
                check(client.get(base+"/bim/projects/"+p+"/spatial-screens/"+saved["id"]+"/report.pdf",headers=headers),404)
            validation_path=base+"/bim/files/"+a+"/validations/"+diagnostic["id"]+"/report.pdf"
            response=check(client.get(validation_path,headers=headers))
            pdf(response)
            extracted=" ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(response.content)).pages)
            assert diagnostic["source_sha256"] in extracted and "PROFESSIONAL REVIEW REQUIRED" in extracted
            assert client.get(validation_path,headers=other).status_code in (403,404)
            check(client.get(base+"/bim/files/"+b+"/validations/"+diagnostic["id"]+"/report.pdf",headers=headers),404)
            note("BIM reports","Saved coordination, revision and validation PDFs parse, retain source hashes and enforce record/project/file access")

            assert clash["audit_recorded"] and diagnostic["audit_recorded"] and revision["audit_recorded"]
            events=check(client.get(base+"/dashboard/activity",headers=headers,params={"project_id":bp,"limit":100})).json()["events"]
            assert any(e["action"]=="bim.validation_created" and e["entity_id"]==diagnostic["id"] for e in events)
            assert any(e["action"]=="bim.coordination_created" and e["entity_id"]==clash["id"] for e in events)
            assert check(client.get(base+"/dashboard/activity",headers=other,params={"project_id":bp})).json()["events"]==[]
            note("Activity","Actual compliance, as-built and BIM engineering events saved and owner isolated")

        else:
            # A real scanner failure is evidence of a blocker, not permission to bypass it.
            response=client.post(base+"/files/import-dxf",headers=headers,data={"job_id":j},
                files={"upload":("original.dxf",drawing(),"application/dxf")})
            check(response,503)
            note("A/C/D","Imports and dependent comparison/coordination: real scanner unavailable; import fails closed","BLOCKED")
        if base+"/compliance/building-code-measurements" in paths:
            from tests.unit.test_building_code_measurement_rules import CONTEXT, MEASURES
            commercial,cj=project("Commercial QA fixture")
            commercial_cad=check(client.post(base+"/cad/rooms",headers=headers,json={
                "project_id":commercial,"job_id":cj,"room_name":"Commercial test source","exterior_width_m":10,
                "exterior_length_m":8,"wall_thickness_m":0.2}),201).json()["file"]["id"]
            code=check(client.post(base+"/compliance/building-code-measurements",headers=headers,json={
                "project_id":commercial,"source_file_id":commercial_cad,
                "jurisdiction":CONTEXT,"measurements":MEASURES}),201).json()
            assert code["result"]["counts"]=={"pass":7,"fail":1,"unknown":0}
            assert code["result"]["complete_code_compliance_determined"] is False
            pdf(client.get(base+"/compliance/assessments/"+code["id"]+"/report.pdf",headers=headers))
            note("B","Commercial project; real saved IBC/NFPA numeric screening and report using declared QA measurements")
        else:
            note("B","IBC/NFPA assessment route not in tested revision","BLOCKED")
        note("B","Full multidisciplinary project assignment and adopted-code comprehensive review","NOT_RUN")
        note("C","Browser interaction, full quantities and comprehensive model validity","NOT_RUN")
        note("D","Full review and export workflow","NOT_RUN")

    Path(os.environ.get("ACCEPTANCE_RESULT_FILE","customer-acceptance.json")).write_text(
        json.dumps({"scope":"isolated backend API checkpoints; not full customer acceptance",
                    "payment":"signed local lifecycle verified; external transaction and invoices deferred","checks":evidence},indent=2))


if __name__=="__main__":
    main()
