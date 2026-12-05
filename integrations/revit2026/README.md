# KRAFZEN Revit 2026 local desktop bridge

This is a genuine Autodesk Revit API integration source project, NOT a Linux RVT writer, renamed IFC, commercial runtime redistribution, or verified executable. No Autodesk installation or license is available in CI. Build and desktop execution remain NOT RUN.

Prerequisites: Windows, licensed Revit 2026 with IFC importer/exporter, .NET 8 SDK, permitted local source files. Close Revit and run build-install.ps1 from this directory after inspecting the source. It compiles against the locally installed RevitAPI.dll and RevitAPIUI.dll; does not distribute Autodesk assemblies. Installs a per-user manifest. Review the add-in trust prompt.

## Workflow A: native RVT source to KRAFZEN
Open a saved, unmodified standalone local RVT (not family, cloud or workshared), run the snapshot command under Add-ins. The connector copies the actual source RVT, exports IFC4 using Revit Document.Export inside a transaction and rolls back the export transaction, checks the unchanged original hash and creates an evidence manifest. Import the two actual files using the existing KRAFZEN Revit bridge. The platform still treats their relationship as user declared: this manifest is not an attestation or server-trusted proof.

## Workflow B: KRAFZEN IFC to native RVT
Download actual generated IFC from KRAFZEN. In Revit run the native IFC-to-RVT command. It uses Revit Application.OpenIFCDocument, Document.SaveAs, and reopens the output through Revit to compare element count. Outputs actual source IFC, native RVT and evidence manifest in a unique local folder. No automatic network transfer, overwrite or server RVT export claim. Do not assume preservation of original parametric families, worksharing, all geometry or properties.

## Desktop acceptance (NOT RUN)
1. Compile using installed Revit 2026 and record build logs.
2. Create a standalone architectural/structural/MEP sample with known quantities and save it.
3. Run snapshot; verify source hash unchanged and actual IFC geometry/properties through independent IFC parser; import through KRAFZEN with real scanner.
4. Export a generated IFC from KRAFZEN; run native IFC-to-RVT conversion; reopen in a separate Revit session and verify coordinates, units, representative geometry, properties and missing data against source.
5. Verify failed/cancelled operations do not overwrite original, create misleading output, or upload files.
6. Record Revit version and complete QA evidence. Until then, the bridge source is experimental and native RVT execution remains unverified.

Autodesk documentation:
- https://help.autodesk.com/cloudhelp/2026/ENU/Revit-API-MainReference/files/html/7efa4eb3-8d94-b8e7-f608-3dbae751331d.htm
- https://help.autodesk.com/cloudhelp/2026/ENU/Revit-API-MainReference/files/html/84e92ca4-6c6a-af82-454e-1c0b7b145398.htm
- https://help.autodesk.com/cloudhelp/2026/ENU/Revit-API-MainReference/files/html/df74c7e1-a98a-7751-676a-e9b074566f62.htm
