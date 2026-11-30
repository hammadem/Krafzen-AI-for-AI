# Release acceptance evidence — 2026-12-01 (Asia/Karachi)

**Release decision: NOT APPROVED.** This is an evidence ledger, not a claim of completion. All observations below apply only to the indicated commit, fixture and environment. A green CI job is not equivalent to passing every requirement.

## Baseline and sources

Baseline tested commit: [bf4279d12824aab5266caf5321d655903d268aef](https://github.com/hammadem/Krafzen-AI-for-AI/commit/bf4279d12824aab5266caf5321d655903d268aef).

- [Backend CI 46445938701](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445938701): 746 tests passed; 202 warnings; isolated schema migration checks passed.
- [Customer acceptance 46445938778](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445938778): isolated API, local Supabase and actual browser checkpoints.
- [Frontend journeys 46445938904](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445938904): local API/browser/account and trained-model journeys.
- [Worker acceptance 46445938884](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445938884): independent worker, actual private DXF bytes and authorization.
- [Language experiment 46445939045](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445939045): reference holdout 8/8; independent IFC exact answers 10/19.
- [Geometry experiment 46445939319](https://github.com/hammadem/Krafzen-AI-for-AI/actions/runs/46445939319): building-disjoint 73.14%; external IFC 63/69, of which 60 truth labels are walls. Not sufficient for general geometry approval.
- Current candidate: [draft PR 127](https://github.com/hammadem/Krafzen-AI-for-AI/pull/127). Baseline results must not be attributed to this changed candidate. All CI must rerun.

## Module acceptance ledger

| Module | Baseline isolated evidence | Release gap |
|---|---|---|
| Projects | Three projects survive new browser login; metadata and account isolation | Hosted persistence, restore and concurrent usage |
| Archive | Archive, restore, reopen | Hosted retention and permission cases |
| Activity | Real events and project filtering | Full event coverage and hosted retention |
| Exports | Real DXF bytes, units, signed download, independent worker | Hosted worker; DWG native round-trip, all advertised formats, performance |
| Members | Real invitation, role and assignment operations | Actual email delivery, role/permission coverage |
| Notifications | Persisted inbox and read-state | Actual delivery and full event matrix |
| Billing | Unpaid/anonymous and direct REST denial | Real test-mode checkout, signed webhooks, renewal, cancellation, invoice and usage |
| Imports | Scanned DXF, IFC, image and OCR | Remaining formats, hostile archives, size/load and hosted scanner |
| Reviews/redlines | Source diagnostic, saved markups, state change | Multiple real discipline drawings and coordinate/export checks |
| BIM | Native mesh, quantity queries, model validation and clash checks | Diverse schemas and large/federated models, real Revit workflow |
| As-built | Aligned imported DXF comparisons and saved reports | Independent revised BIM and field/survey verification |
| Compliance | Bounded measured checks, review declaration and PDF | Adopted jurisdiction editions, licensed rules and qualified review |
| Field | Observation, corrective action and PDF | Real site evidence and concurrent team workflow |
| USA residency | Truthful incomplete evidence; no unsupported guarantee | Verify every data path, providers, backups, logs, telemetry and region controls |

## Mandatory customer journeys

A residential, B commercial, C BIM and D as-built have isolated checkpoints, not full independent professional acceptance. E paid customer is blocked on a real provider sandbox workflow. A local paid fixture is not evidence of verified payment. Complete all five journeys using approved samples on staging, including re-login and cross-account checks.

## New candidate verification

The geometry models retain the fitted state used for development confidence selection. Promotion fails if no eligible threshold exists, no safe model format is available, or any class fails 50% coverage and 98% accepted accuracy. The existing external sample support and macro F1/recall gates remain. The additional per-class gates are intentionally conservative engineering review decisions, not measured achievements.

The new pure-Python selective metrics helper and test file were copied byte-for-byte into an isolated local environment; eight regression tests passed. Git blob hashes: helper 92ca820d065aeececc818186eb8c67af04347ac1; tests 00b2b8b5d4c443a73d2d059a9085c0cd151867eb. Full training and application regression results for PR 127 are pending.

The revised CI triggers cover the candidate's experimental base, including model quality, backend, frontend, browser acceptance, worker and runtime replay. No model weights activated and no production release performed.

## Release blockers

- Complete and retain candidate CI logs and artifacts; diagnose failures without lowering thresholds or reusing final test data for tuning.
- Obtain an authorized independent publisher dataset with the same eight-class polygon taxonomy; Swiss fresh sites alone cannot satisfy this gate.
- Obtain controlled staging credentials and test-mode provider configuration; validate live AI, payment and email with minimal authorized consumption.
- Confirm hosting workspace, inspect worker/scanner capacity and execute real hosted QA; do not change billing plans without approval.
- Execute native DWG/Revit acceptance with supported licensed runtimes and approved sample files.
- Obtain professional compliance review and independently verify enterprise residency; do not certify engineering or residency based on fixture success.
- Investigate external_dxf_service import warning from baseline backend log.
- Review the integration branch diff before any merge or deployment; never bulk-merge experimental work solely on the basis of older successful CI.
