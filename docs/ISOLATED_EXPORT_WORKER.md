# Isolated export worker — deployment gate

The API must remain in API-only mode. Deploy the standalone worker in a separate
process, with its own approved staging Supabase project and private storage.
Do not point it at a production or shared customer queue. One worker instance
and concurrency one are the initial deployment limits; this is not a claim of
distributed leases or crash recovery.

From the backend directory, run `python -m app.export_worker` with the backend
requirements and native conversion tools installed. Set the following through
the deployment secret store (never commit credentials):

- KRAFZEN_DEDICATED_EXPORT_WORKER=1
- KRAFZEN_WORKER_EXPECTED_SUPABASE_URL=<approved staging HTTPS origin>
- SUPABASE_URL=<same approved staging HTTPS origin>
- SUPABASE_SERVICE_ROLE_KEY=<staging-only secret>
- CURRENT_REGION_CODE=global
- WORKER_POOL_NAME=render-default-nodes
- KRAFZEN_EXPORT_WORKER_ENABLED=0
- KRAFZEN_EXPORT_WORKER_CONCURRENCY=1

The entry point checks explicit opt-in and endpoint equality, not database
ownership or actual regional processing. The operator must independently verify
that the staging project, storage and access credentials are isolated. US-only
tenant exports remain gated; a Virginia deployment alone does not certify them.
No shared or production queue is activated by this change.

Acceptance: the real browser queues a source-bound imported DXF export; a
separate worker process reads the disposable local queue, completes validation,
persists the artifact, and the test parses the signed download and checks the
browser download control. CI must pass before claiming this evidence. Native
DWG conversion, worker interruption/recovery and load remain separate gates.
