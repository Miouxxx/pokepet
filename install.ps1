<#
.SYNOPSIS
    Installeur utilisateur Windows 10/11 pour Pokepet (sans droits administrateur, idempotent).
.DESCRIPTION
    Vérifie Python 3.11+ et Git, crée .venv, installe Pokepet avec les dépendances Windows
    (PySide6, Pillow, psutil), récupère PMD SpriteCollab en sparse-checkout dans
    %LOCALAPPDATA%\pokepet\SpriteCollab, génère index.json, ajoute .venv\Scripts au PATH
    utilisateur, et configure optionnellement le démarrage automatique (-Autostart).
.EXAMPLE
    .\install.ps1
.EXAMPLE
    .\install.ps1 -Autostart
#>
[CmdletBinding()]
param(
    [switch]$Autostart,
    [int]$Count = 10,
    [double]$Shuffle = 2.0,
    [switch]$NoSound,
    [switch]$SkipSprites
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvScripts = Join-Path $VenvDir "Scripts"
$VenvPython = Join-Path $VenvScripts "python.exe"
$DataDir = Join-Path $env:LOCALAPPDATA "pokepet"
$ConfigDir = Join-Path $env:APPDATA "pokepet"
$SpriteRepo = Join-Path $DataDir "SpriteCollab"

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Find-Python311 {
    $candidates = @(
        @{ Exe = "py"; Args = @("-3") },
        @{ Exe = "python"; Args = @() },
        @{ Exe = "python3"; Args = @() }
    )
    foreach ($c in $candidates) {
        $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            $checkArgs = @($c.Args) + @("-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}'); sys.exit(0 if sys.version_info >= (3, 11) else 1)")
            $ver = & $c.Exe @checkArgs 2>$null
            if ($LASTEXITCODE -eq 0) {
                return @{ Exe = $c.Exe; Args = $c.Args; Version = ($ver | Out-String).Trim() }
            }
        } catch {
            continue
        }
    }
    return $null
}

Write-Step "Vérification des prérequis (Python 3.11+ et Git)"

$GitCmd = Get-Command git -ErrorAction SilentlyContinue
if (-not $GitCmd) {
    throw "Git est introuvable dans le PATH. Installe Git pour Windows (https://git-scm.com/download/win) puis relance .\install.ps1."
}
$GitVer = (& git --version | Out-String).Trim()
Write-Host "  Git    : $GitVer" -ForegroundColor Green

$PyInfo = Find-Python311
if (-not $PyInfo) {
    throw "Python 3.11+ est introuvable. Installe Python 3.11+ (https://www.python.org/downloads/windows/) puis relance .\install.ps1."
}
Write-Host "  Python : $($PyInfo.Version) ($($PyInfo.Exe))" -ForegroundColor Green

Write-Step "Préparation de l'environnement virtuel (.venv)"
if (-not (Test-Path $VenvPython)) {
    $venvArgs = @($PyInfo.Args) + @("-m", "venv", $VenvDir)
    & $PyInfo.Exe @venvArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Impossible de créer l'environnement virtuel dans $VenvDir."
    }
} else {
    Write-Host "  .venv déjà présent, réutilisation."
}

Write-Step "Installation de Pokepet + extras Windows (PySide6, Pillow, psutil)"
& $VenvPython -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Mise à jour pip ignorée, poursuite de l'installation..."
}
Push-Location $RepoRoot
try {
    & $VenvPython -m pip install -e ".[windows]"
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de l'installation pip install -e .[windows]."
    }
} finally {
    Pop-Location
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null

# Copie du cache PokéAPI FR/EN local si disponible dans le dépôt
$RepoMeta = Join-Path $RepoRoot "pokeapi_meta.json"
$DataMeta = Join-Path $DataDir "pokeapi_meta.json"
if ((Test-Path $RepoMeta) -and (-not (Test-Path $DataMeta))) {
    Copy-Item -Path $RepoMeta -Destination $DataMeta -Force
}

if (-not $SkipSprites) {
    Write-Step "Synchronisation PMD SpriteCollab (sparse-checkout) dans $SpriteRepo"
    if (-not (Test-Path (Join-Path $SpriteRepo ".git"))) {
        if (Test-Path $SpriteRepo) {
            Remove-Item -Recurse -Force $SpriteRepo
        }
        & git clone --filter=blob:none --no-checkout --depth=1 "https://github.com/PMDCollab/SpriteCollab.git" $SpriteRepo
        if ($LASTEXITCODE -ne 0) {
            throw "Échec du clonage de PMD SpriteCollab."
        }
        & git -C $SpriteRepo sparse-checkout init --cone
        & git -C $SpriteRepo sparse-checkout set sprite tracker.json
        & git -C $SpriteRepo checkout
        if ($LASTEXITCODE -ne 0) {
            throw "Échec du sparse-checkout de PMD SpriteCollab."
        }
    } else {
        Write-Host "  SpriteCollab déjà cloné, mise à jour rapide..."
        & git -C $SpriteRepo pull --ff-only
    }

    Write-Step "Génération de l'index ($DataDir\index.json)"
    $BuildIndex = Join-Path $RepoRoot "build_index.py"
    & $VenvPython $BuildIndex --data-dir $DataDir
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de la génération de index.json."
    }
}

Write-Step "Ajout de .venv\Scripts au PATH utilisateur Windows"
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($null -eq $UserPath) { $UserPath = "" }
$PathEntries = @($UserPath -split ";" | Where-Object { $_.Trim() -ne "" })
$AlreadyInPath = $false
foreach ($entry in $PathEntries) {
    if ($entry.TrimEnd("\") -ieq $VenvScripts.TrimEnd("\")) {
        $AlreadyInPath = $true
        break
    }
}
if (-not $AlreadyInPath) {
    $NewUserPath = (@($PathEntries) + @($VenvScripts)) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
    Write-Host "  Ajouté au PATH utilisateur : $VenvScripts" -ForegroundColor Green
} else {
    Write-Host "  Déjà présent dans le PATH utilisateur : $VenvScripts"
}
if (-not ($env:PATH -like "*$VenvScripts*")) {
    $env:PATH = "$VenvScripts;$env:PATH"
}

if ($Autostart) {
    Write-Step "Configuration de config.toml et du démarrage automatique Windows"
    $SoundEnabled = -not $NoSound
    $SoundToml = if ($SoundEnabled) { "true" } else { "false" }
    $CfgScript = @'
import re
import sys
from pokepet.config import ensure_default_config

count_val = int(sys.argv[1])
shuffle_val = float(sys.argv[2].replace(",", "."))
sound_toml = sys.argv[3].strip().lower()
cfg_path = ensure_default_config()
text = cfg_path.read_text(encoding="utf-8")
text = re.sub(r"(?m)^count\s*=\s*.*$", f"count = {count_val}", text)
text = re.sub(r"(?m)^shuffle_minutes\s*=\s*.*$", f"shuffle_minutes = {shuffle_val}", text)
text = re.sub(r"(?m)^shiny_sound\s*=\s*.*$", f"shiny_sound = {sound_toml}", text)
cfg_path.write_text(text, encoding="utf-8")
print(f"config.toml mis a jour : {cfg_path}")
'@
    $CfgScript | & $VenvPython - "$Count" "$Shuffle" "$SoundToml"
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de la mise à jour de config.toml."
    }

    $AutoArgs = @("-m", "pokepet.cli", "autostart", "enable", "--count", "$Count", "--shuffle", "$Shuffle")
    if ($SoundEnabled) {
        $AutoArgs += "--sound"
    } else {
        $AutoArgs += "--no-sound"
    }
    & $VenvPython @AutoArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de la configuration du démarrage automatique Windows."
    }
}

Write-Host "`nInstallation de Pokepet terminée avec succès !" -ForegroundColor Green
Write-Host "Commandes utiles (ouvre un nouveau terminal si le PATH vient d'être mis à jour) :"
Write-Host "  pokepet start --count 10 --shuffle 2 --sound"
Write-Host "  pokepet status"
Write-Host "  pokepet menu"
Write-Host "  pokepet autostart status"
Write-Host "  pokepet stop"
