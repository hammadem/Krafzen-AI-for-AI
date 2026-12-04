# US residency verification update — 2026-11-29 (PKT)

Scope: read-only provider inventory and code-path review of integration
commit eb87ea834b113bed330f45a597f880cf38d094e4. No customer files, row data,
secrets, migrations or cross-region transfers were used.

| Path | Observed evidence | Remaining gate |
|---|---|---|
| Database and Auth | Connected Supabase inventory returned Krafzen-AI in us-east-1, ACTIVE_HEALTHY; PostgreSQL 17.11 read-only check succeeded. Only one project visible. | Separate regional/staging project and contractual handling, control plane and Auth subprocessors not established. |
| Storage origin | Four existing bucket metadata rows (dxf-files, global, krafzen-us-files, reports) all public=false. | A private bucket is not a separate regional database or US-only delivery path. Signed URLs may be cached globally. |
| API and frontend compute | Both integration Render services in Virginia and live on the same integration commit. | Provider control plane/support and independent egress verification. |
| Temporary processing | Revit source uses a temporary directory with cleanup; IFC imports scan before private persistence. | Audit all parser, crash, queue and temporary-file paths under actual hosted operation. |
| Backups | Provider docs distinguish database backups from Storage objects. | Independently approved US object and database backup destinations, retention and isolated restore drill. |
| Render logs | Services recorded in Virginia. | Confirm log forwarding, retention, access, support and subprocessors; do not expose tokens or files. |
| Supabase logs | Not independently verified. | Confirm access, forwarding, retention and regions. |
| Background jobs | Standalone global worker change under review; no dedicated regional worker currently provisioned. | Isolated DB, worker deployment, actual execution evidence, recovery and regional policy. |
| External inference | Local intent/symbol inference bounded; configuration supports Gemini/OpenAI. | Verify provider processing and contracts, external tool egress, fail closed where unapproved. |
| Third parties | Resend, Stripe, OAuth and R2 build artifact configuration exist. | Verify each actual destination, retention, purpose and contractual region. |
| Telemetry | Sentry configuration exists; activation and destinations not verified. | Inventory runtime log/telemetry egress, not merely dependencies. |
| Desktop Revit | User-declared local IFC exchange, not native server conversion. | Authorized Revit host, region and data-handling evidence. |

The regional registry still marks US provisioning; do not activate it on
this evidence. The application must continue reporting residency_verified=false.
A geographic region, a private bucket, UTC timezone, and a successful CI run
are not an exclusive-US-processing attestation.

Provider references:
- https://supabase.com/docs/guides/platform/regions
- https://supabase.com/docs/guides/platform/backups
- https://supabase.com/docs/guides/storage/cdn/smart-cdn
- https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq
- https://render.com/docs/regions
- https://render.com/docs/logging

Before sign-off collect the provider contracts/configuration evidence for each
path, test region denial and isolation, document backups and recovery, and
record qualified independent review. No production certification is granted.
