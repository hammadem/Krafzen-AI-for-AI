# Bounded real Gemini acceptance

This runner checks the actual configured provider, not mocked output. It does not require a customer account or mutate a database. Use a separate restricted QA provider key, with quota/billing limits established in its provider account. Do not paste secrets into GitHub, the report, or chat.

Prerequisites: install backend requirements in a disposable environment and install a working Potrace binary. Export the configured GEMINI_API_KEY and model identifiers using a secret manager or local environment; set GEMINI_ALLOW_PAID_IMAGE_GENERATION=true only if the image request is approved. From the repository root:

```sh
python backend/scripts/verify_live_gemini.py --mode text --allow-provider-spend --output /tmp/gemini-text-qa.json
python backend/scripts/verify_live_gemini.py --mode image --allow-provider-spend --output /tmp/gemini-image-qa.json
```

Each invocation performs at most one requested provider call, without application retries. The image mode verifies an actual returned image, a nonempty parseable Potrace DXF, and a clean DXF audit. It does not verify dimensions, scale, geometry semantics, or building compliance. The text mode independently checks a synthetic room, ceiling, door and egress measurements plus abstention on absent stairs. A provider smoke pass is not an independent model accuracy study.

Save the sanitized JSON reports with the tested commit and provider model/version. Any failed or absent test remains a release blocker. Actual key availability, costs and provider responses have not been verified by adding this runner.
