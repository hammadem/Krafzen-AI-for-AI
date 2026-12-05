# Hosted integration readiness

The staging API and UI use separate Render free web services in Virginia and an isolated US-east-1 Supabase QA project. The production database is not the QA database.

## Scanner capacity

Official ClamAV full-signature guidance recommends 3 GiB minimum and 4 GiB preferred: https://docs.clamav.net/manual/Installing/Docker.html. A 512 MiB web service cannot safely host this engine. The API now rejects a known undersized local container before starting the process. No signature subsets, fake scanners, or external public malware uploads are permitted.

Use an authorized operator-controlled scanner with current signatures, adequate memory and confirmed US processing. The existing standalone scanner supports authenticated HTTPS, byte identity verification and a genuine benign/EICAR health check. Provisioning capacity or supplying a verified existing endpoint is an operator prerequisite. Do not set regional approval merely to pass readiness.

## Billing

Keep test credentials separate from live credentials; provider configuration is not a verified transaction. Do not add placeholder credentials or grant paid entitlements manually to claim checkout acceptance.

## Deployment evidence

Readiness must cover the new billing lifecycle, notification events, member assignments, and BIM validation schemas. Public liveness performs a bounded query and no longer returns a customer project count. Release remains blocked until the scanner, live payment flow, security, all customer scenarios, and professional approval are verified.
