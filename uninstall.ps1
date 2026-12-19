<#
.SYNOPSIS
    Désinstalleur utilisateur Windows 10/11 pour Pokepet (sans droits administrateur, idempotent).
.DESCRIPTION
    Arrête Pokepet si actif, supprime le lanceur du dossier Startup, retire .venv\Scripts
    du PATH utilisateur, supprime .venv (sauf -KeepVenv), et supprime optionnellement les
    données utilisateur (%LOCALAPPDATA%\pokepet et %APPDATA%\pokepet) avec -PurgeData.
.EXAMPLE
    .\uninstall.ps1
.EXAMPLE
    .\uninstall.ps1 -PurgeData
#>
[CmdletBinding()]
param(
    [switch]$PurgeData,
    [switch]$KeepVenv
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvScripts = Join-Path $VenvDir "Scripts"
$VenvPython = Join-Path $VenvScripts "python.exe"
$DataDir = Join-Path $env:LOCALAPPDATA "pokepet"
$ConfigDir = Join-Path $env:APPDATA "pokepet"
$StartupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

Write-Step "Arrêt de Pokepet (si en cours d'exécution)"
if (Test-Path $VenvPython) {
    try {
        & $VenvPython -m pokepet.cli stop 2>$null
    } catch {
        # Déjà arrêté
    }
}

Write-Step "Suppression du démarrage automatique Windows"
if (Test-Path $VenvPython) {
    try {
        & $VenvPython -m pokepet.cli autostart disable 2>$null
    } catch {
        # Fallback nettoyage direct ci-dessous
    }
}
foreach ($fname in @("pokepet.vbs", "pokepet.cmd")) {
    $fpath = Join-Path $StartupDir $fname
    if (Test-Path $fpath) {
        Remove-Item -Force $fpath
        Write-Host "  Supprimé : $fpath" -ForegroundColor Green
    }
}

Write-Step "Nettoyage du PATH utilisateur Windows"
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($null -ne $UserPath -and $UserPath -ne "") {
    $TargetNorm = $VenvScripts.TrimEnd("\")
    $Kept = @($UserPath -split ";" | Where-Object {
        $_.Trim() -ne "" -and ($_.TrimEnd("\") -ine $TargetNorm)
    })
    $NewUserPath = $Kept -join ";"
    if ($NewUserPath -ne $UserPath) {
        [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
        Write-Host "  Retiré du PATH utilisateur : $VenvScripts" -ForegroundColor Green
    } else {
        Write-Host "  Entrée déjà absente du PATH utilisateur."
    }
}

if (-not $KeepVenv) {
    Write-Step "Suppression de l'environnement virtuel (.venv)"
    if (Test-Path $VenvDir) {
        Remove-Item -Recurse -Force $VenvDir
        Write-Host "  Supprimé : $VenvDir" -ForegroundColor Green
    } else {
        Write-Host "  .venv déjà absent."
    }
}

if ($PurgeData) {
    Write-Step "Suppression complète des données utilisateur (-PurgeData)"
    foreach ($dir in @($DataDir, $ConfigDir)) {
        if (Test-Path $dir) {
            Remove-Item -Recurse -Force $dir
            Write-Host "  Supprimé : $dir" -ForegroundColor Green
        }
    }
} else {
    Write-Host "`nDonnées conservées (ajoute -PurgeData pour les effacer) :" -ForegroundColor Yellow
    Write-Host "  Sprites / Pokédex : $DataDir"
    Write-Host "  Configuration     : $ConfigDir"
}

Write-Host "`nDésinstallation de Pokepet terminée." -ForegroundColor Green
