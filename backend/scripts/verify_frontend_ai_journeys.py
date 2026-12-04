"""Real production-build Chromium journeys using ONLY disposable loopback services.
No scanner bypass, paid AI provider calls, customer files or real billing.
"""
import io
import json
import math
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import psycopg2
import requests
from PIL import Image
from playwright.sync_api import sync_playwright, expect
from verify_customer_acceptance import configure
from qa_workflow_capture import capture_qa_screen
from verify_browser_acceptance import ROOT, API, WEB, wait_http


def main():
    supabase, dsn, role, anon = configure()
    output = Path(os.environ["FRONTEND_AI_JOURNEYS_RESULT"])
    env = {**os.environ, "ALLOWED_ORIGINS": WEB, "INVITE_EMAIL_ENABLED": "false",
           "RESEND_API_KEY": "", "KRAFZEN_EXPORT_WORKER_ENABLED": "0"}
    public_env = {k: env[k] for k in ("PATH", "HOME", "CI") if k in env}
    public_env.update(NEXT_PUBLIC_SUPABASE_URL=supabase, NEXT_PUBLIC_SUPABASE_ANON_KEY=anon,
                      NEXT_PUBLIC_API_URL=API, NEXT_TELEMETRY_DISABLED="1",
                      NEXT_PUBLIC_ENABLE_ANALYTICS="false")
    results = []
    failures = []
    def note(name, status="PASS"):
        results.append({"check": name, "status": status})
        output.write_text(json.dumps({"scope": "Local real production-build browser, API and Supabase; no scanner or external-provider acceptance", "checks": results}, indent=2))
        print("JOURNEY " + status + ": " + name, flush=True)

    def account(paid):
        email = "journey-qa-" + secrets.token_hex(12) + "@example.com"
        password = "Qa!" + secrets.token_urlsafe(32) + "9a"
        r = requests.post(supabase+"/auth/v1/admin/users",
                          headers={"apikey":role,"Authorization":"Bearer "+role},
                          json={"email":email,"password":password,"email_confirm":True},timeout=20)
        assert r.status_code in (200,201)
        uid = r.json()["id"]
        if paid:
            with psycopg2.connect(dsn) as con, con.cursor() as cur:
                cur.execute("""UPDATE public.user_subscriptions SET plan_name='enterprise',
                    plan_tier='enterprise', billing_cycle='monthly', subscription_status='active',
                    stripe_subscription_id=%s, plan_requests_total=2000, plan_requests_remaining=2000,
                    plan_requests_reset_date=%s WHERE user_id=%s""",
                    ("local-journey-fixture-"+uid,datetime.now(timezone.utc)+timedelta(days=30),uid))
                assert cur.rowcount == 1
        return email,password

    def login(page, email, password, paid):
        page.goto(WEB+"/logincred",wait_until="domcontentloaded",timeout=120000)
        expect(page.get_by_role("button",name="Submit",exact=True)).to_be_enabled(timeout=120000)
        page.get_by_placeholder("Email",exact=True).fill(email)
        page.get_by_placeholder("Password",exact=True).fill(password)
        with page.expect_response(lambda r: "/auth/v1/token" in r.url and r.status==200,timeout=30000):
            page.get_by_role("button",name="Submit",exact=True).click()
        page.wait_for_url("**/workspace" if paid else "**/pricing",timeout=120000,wait_until="domcontentloaded")
        note("Automatic credential login and server-verified " + ("Enterprise workspace" if paid else "unpaid pricing") + " redirect")

    processes=[]
    try:
        with output.with_suffix(".api.log").open("w") as api_log, output.with_suffix(".web.log").open("w") as web_log:
            backend=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000"],cwd=ROOT/"backend",env=env,stdout=api_log,stderr=subprocess.STDOUT)
            processes.append(backend)
            wait_http(API+"/health",backend)
            paid=account(True)
            unpaid=account(False)
            subprocess.run(["npm","run","build"],cwd=ROOT/"frontend",env=public_env,check=True,timeout=480)
            frontend=subprocess.Popen(["npm","run","start","--","--hostname","127.0.0.1"],cwd=ROOT/"frontend",env=public_env,stdout=web_log,stderr=subprocess.STDOUT)
            processes.append(frontend)
            wait_http(WEB+"/logincred",frontend)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True)
                with browser.new_context() as context:
                    page=context.new_page()
                    page.set_default_timeout(30000)
                    login(page,*unpaid,False)
                    page.goto(WEB+"/workspace/projects",wait_until="domcontentloaded")
                    expect(page.get_by_role("heading",name="An active paid subscription is required")).to_be_visible(timeout=120000)
                    note("Unpaid workspace gate remains closed")
                with browser.new_context(viewport={"width":1440,"height":900}) as context:
                    page=context.new_page()
                    page.set_default_timeout(30000)
                    errors=[]
                    page.on("pageerror",lambda e: errors.append(str(e)[:200]))
                    login(page,*paid,True)
                    prompt=page.get_by_placeholder("Describe a design, or type /reference IFC walls to search references",exact=True)
                    expect(prompt).to_be_visible(timeout=120000)
                    prompt.fill("count IFC model elements and IFC quantities")
                    before=errors[:]
                    page.get_by_role("button",name="Suggest AEC task",exact=True).click()
                    expect(page.get_by_text("Suggested task: bim · advisory only",exact=True)).to_be_visible()
                    prompt.fill("zzzxxy qqqzzz")
                    page.get_by_role("button",name="Suggest AEC task",exact=True).click()
                    expect(page.get_by_text("No reliable suggestion · advisory only",exact=True)).to_be_visible()
                    assert errors==before
                    note("Real trained server intent: positive BIM classification and OOD abstention")
                    expect(page.get_by_role("button",name="Previous image version")).to_be_disabled()
                    expect(page.get_by_role("button",name="Next image version")).to_be_disabled()
                    expect(page.get_by_role("button",name="Zoom in")).to_be_disabled()
                    expect(page.get_by_role("link",name="Open IFC 3D viewer")).to_have_attribute("href","/workspace/models")
                    expect(page.get_by_role("button",name="ADA turning radius")).to_have_count(0)
                    expect(page.get_by_role("button",name="RVT",exact=True)).to_have_count(0)
                    page.get_by_role("button",name="Drawing layer information").click()
                    expect(page.get_by_text("Generated images contain pixels",exact=False)).to_be_visible()
                    page.get_by_role("button",name="Share",exact=True).click()
                    expect(page.get_by_role("dialog").get_by_text("A copied browser URL does not grant another account access.",exact=False)).to_be_visible()
                    expect(page.get_by_role("link",name="Manage members",exact=True)).to_have_attribute("href","/workspace/members")
                    page.keyboard.press("Escape")
                    page.get_by_role("button",name="Open review workflows").click()
                    expect(page.get_by_role("link",name="Open drawing reviews and redlines")).to_have_attribute("href","/workspace/reviews")
                    page.get_by_role("button",name="Close review workflows").click()
                    note("Editor empty-state guards, truthful layers, native IFC navigation and authorized collaboration links")
                    page.get_by_role("button",name="New design",exact=True).click()
                    expect(page.locator(".ci-title").filter(has_text="New design")).to_be_visible()
                    page.get_by_role("button",name="Chat view").click()
                    prompt.fill("/reference IFC walls")
                    with page.expect_response(lambda r: "/api/v1/chat/reference" in r.url and r.status==200) as answer:
                        prompt.press("Enter")
                    payload=answer.value.json()
                    assert payload["mode"]=="local_approved_reference_retrieval" and payload["references"]
                    sid=payload["session_id"]
                    expect(page.get_by_text(payload["validated_response"],exact=True).first).to_be_visible()
                    page.reload(wait_until="domcontentloaded")
                    expect(page.locator(".ci-title").filter(has_text="/reference IFC walls")).to_be_visible(timeout=60000)
                    page.get_by_role("button",name="Chat view").click()
                    expect(page.get_by_text(payload["validated_response"],exact=True).first).to_be_visible()
                    note("Actual approved-reference response persists through reload without paid generation")
                    # Trusted synthetic display-only rasters are seeded in the disposable
                    # local database, not uploaded and not represented as AI outputs.
                    import base64
                    images=[]
                    for color in ("white","black"):
                        im=Image.new("RGB",(24,24),color)
                        buf=io.BytesIO();im.save(buf,format="PNG")
                        images.append("data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode("ascii"))
                    with psycopg2.connect(dsn) as con,con.cursor() as cur:
                        for i,src in enumerate(images):
                            cur.execute("insert into public.chat_messages(session_id,role,content,image_url,created_at) values (%s,'assistant',%s,%s,now()+%s*interval '1 second')",(sid,"Synthetic display fixture "+str(i+1),src,i))
                    page.reload(wait_until="domcontentloaded")
                    preview=page.get_by_alt_text("Generated raster design preview",exact=True)
                    expect(preview).to_have_attribute("src",images[1],timeout=60000)
                    page.get_by_role("button",name="Previous image version").click()
                    expect(preview).to_have_attribute("src",images[0])
                    page.get_by_role("button",name="Next image version").click()
                    expect(preview).to_have_attribute("src",images[1])
                    page.get_by_role("button",name="Zoom in").click()
                    expect(page.locator(".zoom-val")).to_have_text("125%")
                    assert preview.evaluate("(el)=>el.style.transform")=="scale(1.25)"
                    page.get_by_role("button",name="Zoom out").click()
                    expect(page.locator(".zoom-val")).to_have_text("100%")
                    page.get_by_role("button",name="Saved message details").click()
                    expect(page.get_by_role("heading",name="Saved design message")).to_be_visible()
                    expect(page.get_by_text("Synthetic display fixture 2",exact=True).first).to_be_visible()
                    expect(page.get_by_text("ENTITIES: 24",exact=True)).to_have_count(0)
                    note("Real persisted image history, zoom and message details; synthetic display-only fixture, not AI generation")
                    page.get_by_label("Search designs",exact=True).fill("nonexistent fixture")
                    expect(page.get_by_text("No matching designs",exact=True)).to_be_visible()
                    page.get_by_label("Search designs",exact=True).fill("")
                    page.once("dialog",lambda dialog: dialog.accept())
                    page.get_by_role("button",name="Delete session",exact=True).click()
                    expect(page.get_by_text("No saved designs",exact=True)).to_be_visible(timeout=60000)
                    with psycopg2.connect(dsn) as con,con.cursor() as cur:
                        cur.execute("select count(*) from public.chat_sessions where id=%s",(sid,))
                        assert cur.fetchone()[0]==0
                    note("Editor search and confirmed deletion persist to actual database")
                    routes={"projects":"Your Projects","archive":"Archive","activity":"Activity",
                        "field":"Field inspections","exports":"Exports","members":"Members",
                        "notifications":"Notifications","billings":"Billing & subscription",
                        "ai-knowledge":"AI & Knowledge Evidence","residency":"USA Data Residency",
                        "cad":"Parametric CAD Room","imports":"CAD / BIM Imports",
                        "reviews":"Drawing Reviews & Redlines","models":"IFC Model Inspector",
                        "as-built":"As-Built: DXF comparison","compliance":"Traceable ADA Measurement Screening and Building Codes",
                        "templates":"Templates"}
                    for path,title in routes.items():
                        try:
                            page.goto(WEB+"/workspace/"+path,wait_until="domcontentloaded",timeout=90000)
                            expect(page.get_by_role("heading",name=title,exact=True).first).to_be_visible(timeout=45000)
                            assert urlsplit(page.url).path=="/workspace/"+path
                            note("Desktop protected route renders: "+path)
                        except Exception as exc:
                            failures.append(path+": "+type(exc).__name__)
                            note("Desktop protected route: "+path,"FAIL")
                    page.goto(WEB+"/workspace/reviews",wait_until="domcontentloaded")
                    def crop(circle):
                        image=Image.new("RGB",(24,24),"white")
                        if circle:
                            for i in range(576):
                                if abs(math.hypot((i%24+.5)/12-1,(i//24+.5)/12-1)-.43)<.06:
                                    image.putpixel((i%24,i//24),(0,0,0))
                        out=io.BytesIO();image.save(out,format="PNG")
                        return {"name":"crop.png","mimeType":"image/png","buffer":out.getvalue()}
                    picker=page.get_by_label("Symbol crop",exact=True)
                    expect(picker).to_be_visible(timeout=60000)
                    picker.set_input_files(crop(True))
                    expect(page.get_by_text("Experimental suggestion: pipe circle.",exact=False)).to_be_visible()
                    picker.set_input_files(crop(False))
                    expect(page.get_by_text("Uncertain — no reliable suggestion",exact=False)).to_be_visible()
                    picker.set_input_files({"name":"bad.png","mimeType":"image/png","buffer":b"not an image"})
                    expect(page.get_by_role("alert").filter(has_text="image").first).to_be_visible()
                    note("Actual browser-trained symbol inference, blank abstention and malformed image rejection")
                    page.goto(WEB+"/workspace/ai-knowledge",wait_until="domcontentloaded")
                    card=page.locator("article").filter(has=page.get_by_role("heading",name="CAD symbol classifier",exact=True))
                    expect(card).to_contain_text("206/240",timeout=60000)
                    expect(card).to_contain_text("182/240")
                    expect(card).to_contain_text("182/182")
                    card.get_by_text("Per-class raw evaluation results",exact=True).click()
                    expect(card.get_by_text("annotation arrow: 8/40",exact=True)).to_be_visible()
                    for title in ("Experimental AEC language model","Swiss Dwellings polygon model"):
                        expect(page.locator("article").filter(has=page.get_by_role("heading",name=title,exact=True))).to_contain_text("Runtime not enabled")
                    note("Model evidence distinguishes raw accuracy, accepted coverage, weak class and disabled experiments")
                    page.goto(WEB+"/workspace/settings",wait_until="domcontentloaded")
                    expect(page.get_by_text("Account Profile",exact=True)).to_be_visible(timeout=60000)
                    expect(page.get_by_role("link",name="Open notification preferences",exact=True)).to_have_attribute("href","/workspace/notifications")
                    expect(page.get_by_role("link",name="Import CAD / Revit IFC",exact=True)).to_have_attribute("href","/workspace/imports")
                    expect(page.get_by_role("button",name="Connect",exact=True)).to_have_count(0)
                    page.get_by_label("First Name",exact=True).fill("Journey")
                    page.get_by_label("Last Name",exact=True).fill("Verified")
                    page.get_by_role("button",name="Save Profile Changes",exact=True).click()
                    with psycopg2.connect(dsn) as con,con.cursor() as cur:
                        import time
                        for _ in range(40):
                            cur.execute("select raw_user_meta_data->>'firstname',raw_user_meta_data->>'lastname' from auth.users where email=%s",(paid[0],))
                            if cur.fetchone()==("Journey","Verified"):break
                            time.sleep(.25)
                        else:raise AssertionError("Profile update not persisted in real Auth")
                    page.reload(wait_until="domcontentloaded")
                    expect(page.get_by_label("First Name",exact=True)).to_have_value("Journey",timeout=60000)
                    expect(page.get_by_label("Last Name",exact=True)).to_have_value("Verified")
                    note("Real account profile update persists and unsupported settings controls are absent")
                    page.goto(WEB+"/workspace/id",wait_until="domcontentloaded")
                    page.wait_for_url("**/workspace/projects",timeout=60000)
                    expect(page.get_by_role("heading",name="Your Projects",exact=True)).to_be_visible()
                    note("Incomplete project editor URL redirects to real project catalog")
                    page.goto(WEB+"/workspace/templates",wait_until="domcontentloaded")
                    expect(page.get_by_text("No saved templates.",exact=True)).to_be_visible(timeout=60000)
                    page.get_by_label("Template name",exact=True).fill("QA room preset")
                    page.get_by_label("Room name",exact=True).fill("QA kitchen")
                    page.get_by_label("Exterior width (m)",exact=True).fill("5")
                    page.get_by_label("Exterior length (m)",exact=True).fill("4")
                    page.get_by_label("Wall thickness (m)",exact=True).fill("0.2")
                    page.get_by_role("button",name="Save template",exact=True).click()
                    expect(page.get_by_role("heading",name="QA room preset",exact=True)).to_be_visible(timeout=60000)
                    page.reload(wait_until="domcontentloaded")
                    expect(page.get_by_role("heading",name="QA room preset",exact=True)).to_be_visible(timeout=60000)
                    page.get_by_role("button",name="Edit QA room preset",exact=True).click()
                    page.get_by_label("Exterior width (m)",exact=True).fill("6")
                    page.get_by_role("button",name="Save template",exact=True).click()
                    expect(page.get_by_text("residential · 6 × 4 m",exact=True)).to_be_visible()
                    page.get_by_role("link",name="Use in CAD Room",exact=True).click()
                    expect(page.get_by_label("Exterior width (m)",exact=True)).to_have_value("6",timeout=60000)
                    expect(page.get_by_label("Room name",exact=True)).to_have_value("QA kitchen")
                    page.goto(WEB+"/workspace/templates",wait_until="domcontentloaded")
                    expect(page.get_by_role("heading",name="QA room preset",exact=True)).to_be_visible(timeout=60000)
                    page.once("dialog",lambda dialog:dialog.accept())
                    page.get_by_role("button",name="Delete QA room preset",exact=True).click()
                    expect(page.get_by_text("No saved templates.",exact=True)).to_be_visible()
                    note("Private custom template create, reload, edit, apply measured CAD form and delete")
                    page.goto(WEB+"/workspace/settings",wait_until="domcontentloaded")
                    page.get_by_label("Avatar initials",exact=True).fill("QA")
                    page.get_by_label("Avatar color",exact=True).select_option("blue")
                    page.get_by_role("button",name="Save initials avatar",exact=True).click()
                    expect(page.get_by_text("Avatar saved.",exact=True)).to_be_visible(timeout=60000)
                    page.reload(wait_until="domcontentloaded")
                    expect(page.get_by_role("button",name="Remove avatar",exact=True)).to_be_enabled(timeout=60000)
                    page.get_by_role("button",name="Remove avatar",exact=True).click()
                    expect(page.get_by_text("Avatar removed.",exact=True)).to_be_visible()
                    expect(page.get_by_role("button",name="Remove avatar",exact=True)).to_be_disabled()
                    note("Private generated avatar saves, survives reload and is removed")
                    page.goto(WEB+"/workspace/templates",wait_until="domcontentloaded")
                    page.set_viewport_size({"width":390,"height":844})
                    page.get_by_role("button",name="Open menu",exact=True).click()
                    expect(page.get_by_role("link",name="Projects",exact=True)).to_be_visible()
                    page.get_by_role("link",name="Projects",exact=True).click()
                    expect(page.get_by_role("heading",name="Your Projects",exact=True)).to_be_visible(timeout=60000)
                    expect(page.get_by_role("button",name="Close menu",exact=True)).to_have_count(0)
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
                    capture_qa_screen(page,os.environ.get("QA_WORKFLOW_SCREENSHOTS"),"mobile-projects")
                    note("Mobile navigation drawer closes and projects fit narrow viewport")
                    assert not errors, "Uncaught browser exceptions: " + str(errors[:3])
                    note("No uncaught browser JavaScript exceptions during tested journeys")
                browser.close()
            assert not failures, failures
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
