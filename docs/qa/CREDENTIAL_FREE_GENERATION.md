# Credential-free workflow QA mode

This mode substitutes only the chat prompt-enhancement and image-generation provider boundary. It produces a **fixed synthetic test drawing**, not a prompt-dependent AI-generated design. The assistant response and raster carry prominent QA labels, and the response and audit evidence identify the synthetic mode. No external AI calls, keys or GPU are needed. Existing real persistence, project linkage, authentication, entitlements, request deductions, local DXF conversion and available DWG conversion remain unchanged.

## Enable only in integration QA

The default is disabled. The server refuses fixture generation unless the opt-in is enabled AND the configured database is the dedicated Krafzen-Integration-QA project and its exact HTTPS endpoint, in staging/test mode. Disposable CI is allowed only with ENVIRONMENT=test, project ID local-ci and a loopback HTTP URL with port. Production, other databases and malformed targets are denied. Never point this at customer data or turn on fake billing.

On the integration backend only:

```env
QA_SYNTHETIC_GENERATION=true
```

The existing environment must already identify staging/test and the dedicated QA database. Check `GET /health/qa-generation` for fixture_enabled=true. This endpoint does not certify readiness; `/health/ready` retains its live-provider requirements.

Sign in using the existing authorized QA account, enter a test prompt in the design chat, confirm the response visibly says SYNTHETIC QA ONLY, reload the project/history and export the drawing. Authentication and paid entitlement are still enforced. Any balance deductions are on the isolated QA account; this mode does not grant free credits or simulate a payment. Independently verify actual CAD/BIM, review, field and billing workflows using the existing acceptance runners. Compliance in generated chat is intentionally null. Voice transcription and other independent provider routes are not substituted.

To restore live behavior, set QA_SYNTHETIC_GENERATION=false and redeploy. Existing synthetic history remains labelled; do not reuse fixture files as real designs or migrate them into production.

## Evidence boundary

Passing this test confirms downstream workflows using synthetic input. It cannot establish real Gemini quality, actual interpretation, dimensional accuracy, model or design certification, provider billing, delivery, or residency. A genuine provider outage never automatically enables synthetic mode.
