"""Opt-in external-boundary acceptance; only a disposable loopback database.

No customer data, live billing, or arbitrary mail recipients. A Revit operator
must supply a real matched RVT/IFC pair; this script never claims to run Revit.
"""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets

import psycopg2
import requests

from verify_customer_acceptance import configure


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["resend", "revit"])
    parser.add_argument("--rvt", type=Path)
    parser.add_argument("--ifc", type=Path)
    parser.add_argument("--revit-version")
    parser.add_argument("--expected-wall-count", type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    api, dsn, role, anon = configure()
    if args.mode == "resend":
        if not (os.getenv("RESEND_API_KEY") and os.getenv("INVITE_EMAIL_FROM")):
            raise RuntimeError("Resend staging credentials and verified sender required")
        os.environ["INVITE_EMAIL_ENABLED"] = "true"
    else:
        os.environ["INVITE_EMAIL_ENABLED"] = "false"
        if not (args.rvt and args.ifc and args.revit_version
                and args.expected_wall_count is not None and args.expected_wall_count >= 1):
            parser.error("Native Revit pair, version and independently counted walls required")
        for path, ext in ((args.rvt, ".rvt"), (args.ifc, ".ifc")):
            if path.suffix.lower() != ext or not path.is_file() or not 0 < path.stat().st_size <= 40 * 1024 * 1024:
                parser.error("Invalid or oversized Revit exchange fixture")
    from fastapi.testclient import TestClient
    from app.main import app

    def account():
        email = "external-qa-" + secrets.token_hex(12) + "@example.com"
        password = secrets.token_urlsafe(32)
        response = requests.post(api + "/auth/v1/admin/users",
            headers={"apikey": role, "Authorization": "Bearer " + role},
            json={"email": email, "password": password, "email_confirm": True}, timeout=20)
        assert response.status_code in (200, 201)
        uid = response.json()["id"]
        with psycopg2.connect(dsn) as con, con.cursor() as cur:
            cur.execute("""UPDATE public.user_subscriptions SET plan_name='starter',
                plan_tier='starter', billing_cycle='monthly', subscription_status='active',
                stripe_subscription_id=%s, plan_requests_total=50, plan_requests_remaining=50,
                plan_requests_reset_date=%s WHERE user_id=%s""",
                ("external-qa-" + uid, datetime.now(timezone.utc) + timedelta(days=30), uid))
            assert cur.rowcount == 1
        session = requests.post(api + "/auth/v1/token?grant_type=password",
            headers={"apikey": anon}, json={"email": email, "password": password}, timeout=20)
        assert session.status_code == 200
        return {"Authorization": "Bearer " + session.json()["access_token"]}

    def check(response, status=200):
        assert response.status_code == status, f"Unexpected HTTP {response.status_code}; expected {status}"
        return response.json()

    base = "/api/v1"
    with TestClient(app) as client:
        owner, outsider = account(), account()
        if args.mode == "resend":
            ws = check(client.post(base + "/workspaces/", headers=owner,
                json={"name": "Provider simulator QA"}), 201)["id"]
            root = base + "/workspaces/" + ws
            invite = check(client.post(root + "/invites", headers=owner,
                json={"email": "delivered@resend.dev", "role": "viewer"}), 201)
            assert invite["email_delivery"] == "provider_accepted", invite["email_delivery"]
            assert client.post(root + "/invites/" + invite["id"] + "/email", headers=outsider).status_code == 403
            events = check(client.get(base + "/activity/workspace/" + ws, headers=owner))
            receipts = [e["metadata"]["provider_message_id"] for e in events
                        if e["action"] == "team.invitation_email_attempted"
                        and (e.get("metadata") or {}).get("invite_id") == invite["id"]
                        and (e.get("metadata") or {}).get("provider_message_id")]
            assert receipts
            evidence = {"provider_accepted": True, "provider_message_id": receipts[0],
                        "recipient_type": "provider simulator", "real_inbox_delivery_verified": False}
        else:
            pid = check(client.post(base + "/projects/", headers=owner,
                json={"input_text": "Native Revit exchange QA"}), 201)["id"]
            jid = check(client.post(base + "/jobs/", headers=owner,
                json={"project_id": pid}), 201)["id"]
            rvt, ifc = args.rvt.read_bytes(), args.ifc.read_bytes()
            files = {"source": (args.rvt.name, rvt, "application/octet-stream"),
                     "upload": (args.ifc.name, ifc, "application/octet-stream")}
            record = check(client.post(base + "/files/import-revit-bridge", headers=owner,
                data={"job_id": jid, "confirmed": "true"}, files=files), 201)
            fid = record["id"]
            meta = check(client.get(base + "/files/" + fid, headers=owner))["import_metadata"]["revit_source"]
            assert meta["source_sha256"] == sha256(rvt).hexdigest()
            assert meta["ifc_sha256"] == sha256(ifc).hexdigest()
            assert meta["original_binary_retained"] is False
            assert meta["native_rvt_parsed"] is False
            assert meta["source_relationship_independently_verified"] is False
            query = base + "/bim/files/" + fid + "/query"
            params = {"mode": "count", "entity_class": "IfcWall"}
            answer = check(client.post(query, headers=owner, json=params))
            assert answer["result"]["match_count"] == args.expected_wall_count
            assert client.post(query, headers=outsider, json=params).status_code in (403, 404)
            mesh = check(client.get(base + "/bim/files/" + fid + "/mesh", headers=owner))
            assert mesh["mesh"]["elements"]
            evidence = {"operator_declared_revit_version": args.revit_version,
                        "rvt_sha256": meta["source_sha256"], "ifc_sha256": meta["ifc_sha256"],
                        "wall_count": args.expected_wall_count, "geometry": True,
                        "tenant_isolation": True, "native_revit_executed_by_script": False}
    args.output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print("External boundary acceptance completed within its stated scope")


if __name__ == "__main__":
    main()
