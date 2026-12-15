param(
  [string]$Version = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Version) {
  $VerFile = Join-Path $Root "VERSION"
  if (Test-Path $VerFile) { $Version = (Get-Content $VerFile -TotalCount 1).Trim() } else { $Version = "1.0.0" }
}

$Proj = Join-Path $Root "platform\windows\LinkPod.csproj"
$BuildOut = Join-Path $Root "build-win"
$Dist = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
if (Test-Path $BuildOut) { Remove-Item -Recurse -Force $BuildOut }

Write-Host "==> 1. Đang build LinkPod v$Version (WinForms .NET 4.8)..."
dotnet build $Proj -c Release "-p:Version=$Version" -o $BuildOut
Get-ChildItem -Path $BuildOut -Filter "*.pdb" -Recurse | Remove-Item -Force -ErrorAction SilentlyContinue

$ZipPath = Join-Path $Dist "LinkPod-Portable-$Version-win64.zip"
if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
Compress-Archive -Path "$BuildOut\*" -DestinationPath $ZipPath -CompressionLevel Optimal
Write-Host "    [OK] Portable: $ZipPath"

$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $Iscc) {
  foreach ($c in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "${env:ProgramFiles}\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
    if (Test-Path $c) { $Iscc = $c; break }
  }
} else { $Iscc = $Iscc.Source }

if ($Iscc) {
  Write-Host "==> 2. Đang đóng gói LinkPod-Setup-$Version.exe..."
  & $Iscc "/DAppVersion=$Version" (Join-Path $Root "packaging\windows\LinkPod.iss")
}
