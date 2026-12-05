# Expanded engineering calculations

Five explicit SI-input models are available through the existing authenticated CAD/BIM chat /calc route. They use deterministic physics rather than a learned routing prediction. The benchmark's numerical oracle is also run against the actual runtime command path. All ranges are intentionally bounded to the tested idealized domain. These are not engineering approval or unrestricted real-project design.

Example: `/calc physics ideal_euler_buckling {"length_m":3,"E_Pa":200000000000,"I_m4":0.00001}`

Other model names and their required exact field names are listed in backend/app/services/engineering_physics_runtime.py and tests/unit/test_engineering_physics_runtime.py. Missing or extra fields, duplicate keys, unsupported model names, nonfinite values and out-of-domain inputs are rejected. Existing saved chat calculation evidence carries inputs, outputs, formulas, reference, limitations, and SHA-256. The offline learned classifier remains experimental.
