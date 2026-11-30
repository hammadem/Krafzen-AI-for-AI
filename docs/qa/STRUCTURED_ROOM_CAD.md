# Structured room-to-native-CAD workflow

Open **Workspace → CAD Room**. Choose an owned project and job. In "Interpret room requirements", enter a fully explicit command, for example:

```
room Office width 5000 mm length 4 m wall 20 cm; door south at 1 m width 900 mm; window north at 2 m width 1200 mm
```

Click Preview room specification. The local interpreter converts explicit mm/cm/m/ft/in measurements into metres, validates all clauses and populates the editable form. Unrecognized clauses, missing units, unsupported geometries, overlapping openings or missing dimensions are rejected. Nothing is stored by this preview. Review the fields and click Generate and save DXF to create real project-linked, private native DXF geometry. Use the authenticated download or existing file review/export workflow. No paid AI call is needed.

Optional Gemini text candidate mode: outside synthetic QA, set GEMINI_ALLOW_PAID_ROOM_INTERPRETATION=true, configure the Gemini API key and text model only after explicit spend authorization. Each enabled provider attempt reserves one existing package request before the external call (including invalid/failed provider responses); there is no automatic retry. The local interpreter consumes no AI requests. This paid-attempt policy is proposed for review before enablement. The model returns a strict schema candidate; the same geometry validator is applied. Model fidelity to user intent is unverified, so every field must be checked and confirmed. No image-generation call is needed in this route. There is no fallback to synthetic or invented dimensions.

Scope: one rectangular room, one optional door and one optional window in this UI. Existing structured API supports additional explicitly measured openings. Native geometry is not a building-wide layout, MEP, structural or construction approval. Existing chat raster generation is a separate workflow and does not establish native geometry accuracy. Native Revit, live provider billing, external delivery and professional review remain independent release gates.
