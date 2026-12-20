<#
.SYNOPSIS
    Compile Pokepet en executable Windows autonome (dist\Pokepet\Pokepet.exe) et installeur Inno Setup (dist\Pokepet-Setup.exe).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\packaging\windows\build_exe.ps1
#>
[CmdletBinding()]
param(
    [switch]$Clean,
    [switch]$RequireInstaller
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..\..")).Path
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$MakeIcon = Join-Path $ScriptDir "make_icon.py"
$IconPath = Join-Path $ScriptDir "pokepet.ico"
$SpecPath = Join-Path $ScriptDir "pokepet.spec"
$IssPath = Join-Path $ScriptDir "pokepet.iss"
$DistDir = Join-Path $RepoRoot "dist"
$BuildDir = Join-Path $RepoRoot "build"

function Write-Step([string]$Msg) {
    Write-Host "`n==> $Msg" -ForegroundColor Cyan
}

if (-not (Test-Path $VenvPython)) {
    throw "Environnement virtuel introuvable ($VenvPython). Lance d'abord .\install.ps1."
}

Write-Step "Verification / installation de PyInstaller dans .venv"
$hasPyInstaller = $true
try {
    & $VenvPython -m PyInstaller --version 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { $hasPyInstaller = $false }
} catch {
    $hasPyInstaller = $false
}
if (-not $hasPyInstaller) {
    & $VenvPython -m pip install "pyinstaller>=6.6" --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Impossible d'installer PyInstaller dans .venv."
    }
}
$pyiVer = (& $VenvPython -m PyInstaller --version | Out-String).Trim()
Write-Host "  PyInstaller : $pyiVer" -ForegroundColor Green

Write-Step "Generation de l'icone multi-tailles Pokepet ($IconPath)"
& $VenvPython $MakeIcon --output $IconPath
if ($LASTEXITCODE -ne 0) {
    throw "Echec de la generation de pokepet.ico."
}

if ($Clean) {
    if (Test-Path $BuildDir) { Remove-Item -Recurse -Force $BuildDir }
    if (Test-Path (Join-Path $DistDir "Pokepet")) { Remove-Item -Recurse -Force (Join-Path $DistDir "Pokepet") }
}

Write-Step "Compilation PyInstaller -> dist\Pokepet\Pokepet.exe"
Push-Location $RepoRoot
try {
    & $VenvPython -m PyInstaller --noconfirm --clean $SpecPath
    if ($LASTEXITCODE -ne 0) {
        throw "Echec de la compilation PyInstaller."
    }
} finally {
    Pop-Location
}

$ExePath = Join-Path $DistDir "Pokepet\Pokepet.exe"
if (-not (Test-Path $ExePath)) {
    throw "Binaire attendu introuvable : $ExePath"
}
$ExeSizeMB = [Math]::Round((Get-Item $ExePath).Length / 1MB, 2)
$DirSizeMB = [Math]::Round(((Get-ChildItem -Recurse -File (Join-Path $DistDir "Pokepet") | Measure-Object -Property Length -Sum).Sum) / 1MB, 2)
Write-Host "  Pokepet.exe genere : $ExePath ($ExeSizeMB Mo, dossier total : $DirSizeMB Mo)" -ForegroundColor Green

Write-Step "Recherche d'Inno Setup (ISCC.exe) pour compiler dist\Pokepet-Setup.exe"
$IsccCmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
$IsccPath = if ($IsccCmd) { $IsccCmd.Source } else { $null }
if (-not $IsccPath) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) {
            $IsccPath = $c
            break
        }
    }
}

if ($IsccPath) {
    Write-Host "  ISCC trouve : $IsccPath" -ForegroundColor Green
    & $IsccPath $IssPath
    if ($LASTEXITCODE -ne 0) {
        throw "Echec de la compilation Inno Setup."
    }
    $SetupExe = Join-Path $DistDir "Pokepet-Setup.exe"
    if (-not (Test-Path $SetupExe)) {
        throw "Installeur attendu introuvable : $SetupExe"
    }
    $SetupMB = [Math]::Round((Get-Item $SetupExe).Length / 1MB, 2)
    Write-Host "  Installeur genere : $SetupExe ($SetupMB Mo)" -ForegroundColor Green
} else {
    Write-Host "  Inno Setup (ISCC.exe) n'est pas installe sur ce PC." -ForegroundColor Yellow
    Write-Host "  Pour generer dist\Pokepet-Setup.exe, installe Inno Setup 6 avec :" -ForegroundColor Yellow
    Write-Host "    winget install --id JRSoftware.InnoSetup -e --source winget" -ForegroundColor White
    Write-Host "  Puis relance .\packaging\windows\build_exe.ps1." -ForegroundColor Yellow
    if ($RequireInstaller) {
        throw "Inno Setup (ISCC.exe) est requis (-RequireInstaller) mais introuvable."
    }
}

Write-Host "`nBuild Windows termine avec succes !" -ForegroundColor Green
