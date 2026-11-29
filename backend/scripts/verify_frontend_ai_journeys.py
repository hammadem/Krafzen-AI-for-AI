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
                    expect(page.get_by_role("heading",name="Template catalog unavailable",exact=True)).to_be_visible()
                    expect(page.get_by_role("link",name="Open CAD Room",exact=True)).to_have_attribute("href","/workspace/cad")
                    note("Unimplemented template catalog presents honest state and functioning route")
                    page.set_viewport_size({"width":390,"height":844})
                    page.get_by_role("button",name="Open menu",exact=True).click()
                    expect(page.get_by_role("link",name="Projects",exact=True)).to_be_visible()
                    page.get_by_role("link",name="Projects",exact=True).click()
                    expect(page.get_by_role("heading",name="Your Projects",exact=True)).to_be_visible(timeout=60000)
                    expect(page.get_by_role("button",name="Close menu",exact=True)).to_have_count(0)
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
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
