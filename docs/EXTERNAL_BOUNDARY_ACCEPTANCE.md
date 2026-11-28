# External provider and native Revit acceptance

## Invitation email

Existing application uses Resend HTTPS API, rejects sovereign workspace mail,
requires an explicit enable flag and verified HTTPS frontend origin, and never
claims inbox delivery on provider acceptance. The provider's validated UUID is
now retained in the invitation audit event for reconciliation.

1. In Resend, verify the authorized sender domain and configure DNS per the
   provider. Create a restricted sending key; set RESEND_API_KEY,
   INVITE_EMAIL_FROM, INVITE_EMAIL_ENABLED and FRONTEND_URL on the intended
   non-sovereign staging service via the secret store. Never commit the key.
2. Start a disposable local Supabase stack as in customer-acceptance.yml.
   Set LOCAL_SUPABASE_STATUS_FILE, PYTHONPATH=., RESEND_API_KEY, INVITE_EMAIL_FROM
   and an approved HTTPS FRONTEND_URL. From backend run:
   `python scripts/verify_external_boundaries.py resend --output provider.json`.
   This sends only to delivered@resend.dev, the provider's simulated delivery
   address. It verifies the real application call, provider receipt, audit
   correlation and denial of another user. It does not prove inbox delivery.
3. In the provider dashboard reconcile the UUID and check the simulated
   delivered event. Separately invite an operator-controlled real mailbox from
   staging, verify message arrival and code acceptance, verify failure/retry
   and revoked-code denial. No customer recipients may be used for QA.
4. Keep provider credentials secret and the sovereign-workspace mail gate
   closed pending approved regional processing.

Reference: https://resend.com/changelog/sending-test-emails

## Native Revit desktop exchange

Use a licensed, authorized Windows Revit installation. In a non-customer test
model create measured walls, openings, slab and levels. Save the original
RVT, export the matching IFC via the genuine Autodesk exporter, and capture
the Revit build, exporter setup, wall schedule/count and screenshots. Do not
rename an IFC file to RVT or substitute a fabricated compound container.

Copy both fixtures (each <=40 MiB) to an approved local QA machine with current
ClamAV signatures. Run against the disposable local Supabase stack:
```
python scripts/verify_external_boundaries.py revit --rvt sample.rvt --ifc sample.ifc --revit-version "actual build" --expected-wall-count 4 --output revit.json
```
Supply the measured count, not the example 4. The harness verifies scanning,
both file hashes, persisted declared provenance, source-grounded wall count,
geometry and tenant denial. The script does not execute Revit and cannot
independently attest that the files correspond. Compare dimensions, levels,
openings, material/property mappings and exported quantities with the native
Revit schedule and test a second revision; manually verify the UI import,
viewer, property inspection and reports. Retain approved evidence securely.
No proprietary model is committed or uploaded to third-party services.

Reference: https://help.autodesk.com/cloudhelp/2027/ENU/Revit-Model/files/GUID-6708CFD6-0AD7-461F-ADE8-6527423EC895.htm

## Evidence status

Provider credentials/domain access and a licensed Windows Revit runtime were
not available to the integration automation. These operator tests remain
unexecuted; passing mocked provider tests or invalid-RVT rejection is not
equivalent to successful external acceptance.
