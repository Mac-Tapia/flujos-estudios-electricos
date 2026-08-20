<#
.SYNOPSIS
  Crea el entorno de trabajo (.venv) con Python 3.11 e instala requirements.

.DESCRIPTION
  PowerFactory exige una versión de Python compatible (3.8–3.12).
  No usa el Python 3.14 del sistema. Instala requirements-dev.txt y el paquete editable.

.EXAMPLE
  .\scripts\setup_env.ps1
  .\scripts\setup_env.ps1 -WithMl
  .\scripts\setup_env.ps1 -PythonVersion 3.10
#>
[CmdletBinding()]
param(
    [string]$PythonVersion = "3.11",
    [switch]$WithMl,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "==> Repo: $Root"
Write-Host "==> Target Python: $PythonVersion"

# Resolve Python launcher
$pyArgs = @("-$PythonVersion")
$pythonCmd = $null

try {
    $out = & py @pyArgs -c "import sys; print(sys.executable)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) {
        $pythonCmd = $out.Trim()
    }
} catch { }

if (-not $pythonCmd) {
    $fallback = "C:\Users\Lenovo Legion\AppData\Local\Programs\Python\Python311\python.exe"
    if (Test-Path $fallback) {
        $pythonCmd = $fallback
    }
}

if (-not $pythonCmd) {
    Write-Error "Python $PythonVersion no encontrado. Instale Python $PythonVersion (64-bit) o use: py -$PythonVersion"
    exit 1
}

$ver = & $pythonCmd -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}'); import struct; print(struct.calcsize('P')*8)"
$lines = $ver -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
$pyVer = $lines[0]
$bits = $lines[1]
Write-Host "==> Using: $pythonCmd ($pyVer, ${bits}-bit)"

if ($bits -ne "64") {
    Write-Error "Se requiere Python 64-bit (PowerFactory). Detectado: ${bits}-bit"
    exit 1
}

$venvPath = Join-Path $Root ".venv"
if ((Test-Path $venvPath) -and $Force) {
    Write-Host "==> Removing existing .venv (-Force)"
    Remove-Item -Recurse -Force $venvPath
}

if (-not (Test-Path $venvPath)) {
    Write-Host "==> Creating .venv"
    & $pythonCmd -m venv $venvPath
} else {
    Write-Host "==> .venv already exists (use -Force to recreate)"
}

$pip = Join-Path $venvPath "Scripts\pip.exe"
$pythonVenv = Join-Path $venvPath "Scripts\python.exe"

Write-Host "==> Upgrading pip"
& $pythonVenv -m pip install --upgrade pip

Write-Host "==> Installing requirements-dev.txt"
& $pip install -r (Join-Path $Root "requirements-dev.txt")

if ($WithMl) {
    Write-Host "==> Installing requirements-ml.txt"
    & $pip install -r (Join-Path $Root "requirements-ml.txt")
}

Write-Host "==> Installing package editable (src layout)"
& $pip install -e "$Root"

if (-not (Test-Path (Join-Path $Root ".env"))) {
    Copy-Item (Join-Path $Root ".env.example") (Join-Path $Root ".env")
    Write-Host "==> Created .env from .env.example"
}

Write-Host ""
Write-Host "Listo. Active el entorno:"
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "Luego:"
Write-Host "  python scripts\detect_powerfactory.py"
Write-Host "  python scripts\run_all_studies.py"
