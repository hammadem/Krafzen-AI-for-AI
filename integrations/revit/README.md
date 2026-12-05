# KRAFZEN native Revit desktop exchange

**Implementation candidate — not compiled or executed against a licensed Revit installation by the server CI.**

Build on Windows with .NET 8 and a licensed Revit 2025 or 2026 installation. Use the actual installed Revit API assemblies, not mocked SDKs or redistributed proprietary DLLs.

```powershell
.\Install-Bridge.ps1 -RevitYear 2025 -BuildOnly
.\Install-Bridge.ps1 -RevitYear 2025
```

The installer writes only the current user's local add-in files. Run Revit's Add-Ins / External Tools commands after restart.

- Export: open a saved, unchanged, local, non-workshared RVT; select a local exchange directory. The command copies the source and uses Revit's IFC exporter within a transaction, rolls back document changes, and records SHA-256 for both files. Upload the paired RVT and IFC using the existing KRAFZEN Imports Revit desktop bridge.
- Import: download the actual IFC from KRAFZEN, review it, then select it in the native import command. Revit opens the IFC and saves a new RVT using its own SaveAs API. The original IFC and output hash are recorded. No existing project is overwritten.
- The native desktop API may lose or transform families, parameters, connections and representations during IFC conversion. The manifest is a local record, not a signed proof of correspondence or an engineering approval. Files are not uploaded automatically.

## Required licensed Windows acceptance

1. Compile against each installed supported Revit version; record the actual product version and assembly SHA-256.
2. Export a small native RVT test project with known wall, door, column and MEP elements. Compare source hashes before/after. Verify the IFC parses and contains expected elements and units, then import the pair into KRAFZEN.
3. Export a generated KRAFZEN IFC with spaces and structural/MEP objects. Run the import command; reopen the actual saved RVT in Revit. Inspect model categories, geometry, dimensions, parameters and unsupported entities.
4. Verify cancel, unsaved/modified source, workshared source, oversized files, invalid IFC, exporter failure and no-overwrite behavior.
5. Do not claim native interoperability verified until all checks pass on each declared supported version.

Official references:
- https://help.autodesk.com/cloudhelp/2025/ENU/Revit-API/files/Revit_API_Developers_Guide/Introduction/Getting_Started/Using_the_Autodesk_Revit_API/Revit_API_Revit_API_Developers_Guide_Introduction_Getting_Started_Using_the_Autodesk_Revit_API_NET8_Update_html.html
- https://help.autodesk.com/view/RVT/2025/ENU/?contextId=HID_DEV_GUIDE_IFC_EXPORT
- https://help.autodesk.com/cloudhelp/2026/ENU/Revit-API-MainReference/files/html/7efa4eb3-8d94-b8e7-f608-3dbae751331d.htm
- https://help.autodesk.com/cloudhelp/2026/ENU/Revit-API-MainReference/files/html/596a3b91-4647-a3b6-818f-17f722f13c53.htm
