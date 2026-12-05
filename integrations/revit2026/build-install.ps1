param([string]$RevitInstallDir = "C:\Program Files\Autodesk\Revit 2026")
$ErrorActionPreference = "Stop"
if (-not (Test-Path (Join-Path $RevitInstallDir "RevitAPI.dll")) -or -not (Test-Path (Join-Path $RevitInstallDir "RevitAPIUI.dll"))) { throw "Licensed Revit 2026 installation required." }
$project = Join-Path $PSScriptRoot "Krafzen.RevitBridge.csproj"
dotnet build $project --configuration Release "-p:RevitInstallDir=$RevitInstallDir"
if ($LASTEXITCODE -ne 0) { throw "Revit bridge build failed" }
$dll = Join-Path $PSScriptRoot "bin\Release\net8.0-windows\Krafzen.RevitBridge.dll"
if (-not (Test-Path $dll)) { throw "Build did not produce expected assembly" }
$install = Join-Path $env:LOCALAPPDATA "Krafzen\RevitBridge\2026"
New-Item -ItemType Directory -Force -Path $install | Out-Null
Copy-Item $dll $install -Force
$assembly = [System.Security.SecurityElement]::Escape((Join-Path $install "Krafzen.RevitBridge.dll"))
$manifestDir = Join-Path $env:APPDATA "Autodesk\Revit\Addins\2026"
New-Item -ItemType Directory -Force -Path $manifestDir | Out-Null
$manifest = @"
<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Command"><Assembly>$assembly</Assembly><AddInId>e1147fc0-46b0-453c-b42d-821c9db0be07</AddInId><FullClassName>Krafzen.RevitBridge.ExportRevitSnapshot</FullClassName><Text>KRAFZEN: Export RVT/IFC snapshot</Text><VendorId>KRAF</VendorId><VendorDescription>KRAFZEN local bridge</VendorDescription></AddIn>
  <AddIn Type="Command"><Assembly>$assembly</Assembly><AddInId>3c42680b-2672-4afd-af2d-eb899fe4b536</AddInId><FullClassName>Krafzen.RevitBridge.CreateNativeRvtFromIfc</FullClassName><Text>KRAFZEN: Create native RVT from IFC</Text><VendorId>KRAF</VendorId><VendorDescription>KRAFZEN local bridge</VendorDescription></AddIn>
</RevitAddIns>
"@
Set-Content -LiteralPath (Join-Path $manifestDir "Krafzen.RevitBridge.addin") -Value $manifest -Encoding UTF8
Write-Host "Installed for current user. Restart Revit, review the add-in trust prompt and run the documented QA fixture."
