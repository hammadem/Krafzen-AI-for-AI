param(
    [ValidateSet('2025','2026')][string]$RevitYear = '2025',
    [string]$RevitInstallDir = "",
    [switch]$BuildOnly
)
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -and $env:OS -ne 'Windows_NT') { throw 'Windows with licensed Revit is required.' }
if (-not $RevitInstallDir) { $RevitInstallDir = Join-Path $env:ProgramFiles "Autodesk\Revit $RevitYear" }
if (-not (Test-Path (Join-Path $RevitInstallDir 'RevitAPI.dll')) -or
    -not (Test-Path (Join-Path $RevitInstallDir 'RevitAPIUI.dll'))) {
    throw 'Actual installed Revit API DLLs are required.'
}
$project = Join-Path $PSScriptRoot 'Krafzen.RevitBridge.csproj'
dotnet build $project --configuration Release "-p:RevitInstallDir=$RevitInstallDir"
if ($LASTEXITCODE -ne 0) { throw 'Native bridge build failed.' }
$dll = Join-Path $PSScriptRoot 'bin\Release\net8.0-windows\Krafzen.RevitBridge.dll'
if (-not (Test-Path $dll)) { throw 'Build output missing.' }
if ($BuildOnly) { Write-Output $dll; exit 0 }
if (Get-Process Revit -ErrorAction SilentlyContinue) { throw 'Close Revit before installing the bridge.' }
$target = Join-Path $env:LOCALAPPDATA "KRAFZEN\RevitBridge\$RevitYear"
$addins = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$RevitYear"
New-Item -ItemType Directory -Force -Path $target,$addins | Out-Null
$installed = Join-Path $target 'Krafzen.RevitBridge.dll'
Copy-Item $dll $installed -Force
$assembly = [System.Security.SecurityElement]::Escape($installed)
$manifest = @"
<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Command">
    <Text>KRAFZEN Export IFC Exchange</Text>
    <Assembly>$assembly</Assembly>
    <AddInId>e39711af-6b6d-42f7-a2ee-427263584136</AddInId>
    <FullClassName>Krafzen.RevitBridge.ExportToKrafzen</FullClassName>
    <VendorId>KRAFZEN</VendorId>
    <VendorDescription>KRAFZEN AI</VendorDescription>
  </AddIn>
  <AddIn Type="Command">
    <Text>KRAFZEN Import IFC to Native RVT</Text>
    <Assembly>$assembly</Assembly>
    <AddInId>969c88b7-bca8-49e3-8ac0-3707d07d2479</AddInId>
    <FullClassName>Krafzen.RevitBridge.ImportFromKrafzen</FullClassName>
    <VendorId>KRAFZEN</VendorId>
    <VendorDescription>KRAFZEN AI</VendorDescription>
  </AddIn>
</RevitAddIns>
"@
$manifestPath = Join-Path $addins 'Krafzen.RevitBridge.addin'
[System.IO.File]::WriteAllText($manifestPath, $manifest, [System.Text.UTF8Encoding]::new($false))
Write-Output "Installed local manifest: $manifestPath"
Write-Output 'Restart Revit. Native acceptance is still required.'
