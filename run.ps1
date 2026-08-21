param(
    [string]$InputDirectory = ".\data\raw",
    [string]$SystemId = "",
    [string]$Revision = "",
    [switch]$Batch,
    [switch]$FullCheck
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$WebDirectory = Join-Path $ProjectRoot "web"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Write-Host "[1/6] Creando entorno virtual Python..." -ForegroundColor Cyan
    $PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($PythonLauncher) {
        & py -3.11 -m venv (Join-Path $ProjectRoot ".venv")
    }
    else {
        $SystemPython = Get-Command python -ErrorAction SilentlyContinue
        if (-not $SystemPython) { throw "No se encontró Python 3.11" }
        & python -m venv (Join-Path $ProjectRoot ".venv")
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw "No se pudo crear .venv con Python 3.11"
    }
}

Write-Host "[2/6] Instalando dependencias Python..." -ForegroundColor Cyan
$EditableTarget = "${ProjectRoot}[ml,dev,gis]"
& $Python -m pip install -e $EditableTarget
if ($LASTEXITCODE -ne 0) { throw "Falló la instalación de dependencias Python" }

Write-Host "[3/6] Verificando dependencias Python..." -ForegroundColor Cyan
& $Python -m pip check
if ($LASTEXITCODE -ne 0) { throw "pip check detectó dependencias incompatibles" }
& $Python -c "import pandas,numpy,scipy,openpyxl,xlrd,yaml,dotenv,pandapower,sklearn,torch,fastapi,uvicorn,multipart,geopandas,fiona,pyogrio,shapely,networkx,osmnx,folium; print('Dependencias Python, GIS y trabajador API: OK')"
if ($LASTEXITCODE -ne 0) { throw "Falló la importación de una dependencia Python" }

Write-Host "[4/6] Verificando GridLAB-D..." -ForegroundColor Cyan
$Gridlabd = Get-Command gridlabd -ErrorAction SilentlyContinue
if (-not $Gridlabd) { throw "GridLAB-D no está instalado o no está disponible en PATH" }
& gridlabd --version
if ($LASTEXITCODE -ne 0) { throw "GridLAB-D no respondió correctamente" }

Write-Host "[5/6] Instalando y auditando la interfaz..." -ForegroundColor Cyan
if (-not (Test-Path -LiteralPath (Join-Path $WebDirectory "package.json") -PathType Leaf)) {
    throw "No existe package.json en $WebDirectory"
}
$Npm = Get-Command npm -ErrorAction SilentlyContinue
if (-not $Npm) { throw "Node.js/npm no está instalado o no está disponible en PATH" }
Push-Location $WebDirectory
try {
    & npm install
    if ($LASTEXITCODE -ne 0) { throw "Falló npm install" }
    & npm audit --omit=dev
    if ($LASTEXITCODE -ne 0) { throw "npm audit detectó vulnerabilidades de producción" }
}
finally {
    Pop-Location
}

if ($FullCheck) {
    Write-Host "Ejecutando pruebas, Ruff y Mypy..." -ForegroundColor Cyan
    & $Python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Fallaron las pruebas Python" }
    & $Python -m ruff check src tests scripts
    if ($LASTEXITCODE -ne 0) { throw "Ruff encontró errores" }
    & $Python -m mypy src
    if ($LASTEXITCODE -ne 0) { throw "Mypy encontró errores" }
}

Write-Host "[6/6] Dependencias y motores verificados." -ForegroundColor Green

function Start-ComputeWorker {
    $HealthUrl = "http://127.0.0.1:8765/health"
    try {
        $Health = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 2
        if ($Health.status -eq "ok" -and $Health.service -eq "flujos-worker") {
            $LatestSource = Get-ChildItem -LiteralPath (Join-Path $ProjectRoot "src\flujos") -Filter "*.py" -Recurse |
                Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
            $WorkerCurrent = $Health.pythonExecutable -eq $Python -and $Health.startedAt -and `
                ([DateTimeOffset]::Parse($Health.startedAt).UtcDateTime -ge $LatestSource.LastWriteTimeUtc)
            if ($WorkerCurrent) {
                Write-Host "Trabajador de cálculo ya activo y actualizado en http://127.0.0.1:8765" -ForegroundColor Yellow
                return
            }
            Write-Host "Reiniciando trabajador obsoleto o iniciado fuera de .venv..." -ForegroundColor Yellow
            $WorkerPid = if ($Health.processId) { [int]$Health.processId } else {
                (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
                    Select-Object -First 1).OwningProcess
            }
            if ($WorkerPid) {
                Stop-Process -Id $WorkerPid -Force -ErrorAction Stop
                Start-Sleep -Milliseconds 500
            }
        }
    }
    catch { }
    Write-Host "Iniciando trabajador Python/GridLAB-D..." -ForegroundColor Cyan
    Start-Process -FilePath $Python -ArgumentList @("-m", "uvicorn", "flujos.worker_api:app", "--host", "127.0.0.1", "--port", "8765") -WorkingDirectory $ProjectRoot -WindowStyle Hidden
    for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
        Start-Sleep -Milliseconds 500
        try {
            $Health = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 2
            if ($Health.status -eq "ok" -and $Health.service -eq "flujos-worker") {
                Write-Host "Trabajador listo." -ForegroundColor Green
                return
            }
        }
        catch { }
    }
    throw "El trabajador de cálculo no inició en el puerto 8765"
}

$ResolvedInput = Join-Path $ProjectRoot $InputDirectory
$SupportedExtensions = @(".csv", ".txt", ".xls", ".xlsx", ".json", ".geojson", ".xml", ".dgs", ".gpkg", ".zip")
$InputDirectoryExists = Test-Path -LiteralPath $ResolvedInput -PathType Container
$InputFiles = @(
    if ($InputDirectoryExists) {
        Get-ChildItem -LiteralPath $ResolvedInput -File -ErrorAction SilentlyContinue |
            Where-Object { $SupportedExtensions -contains $_.Extension.ToLowerInvariant() }
    }
)

if ($InputFiles.Count -eq 0 -and $Batch) {
    Write-Host "[AVISO] No hay archivos de entrada para ejecutar en modo lote." -ForegroundColor Yellow
    Write-Host "Coloque archivos compatibles en: $ResolvedInput" -ForegroundColor Yellow
    Write-Host "Formatos del flujo automático: $($SupportedExtensions -join ', ')" -ForegroundColor Yellow
    Write-Host "Para abrir la interfaz de carga ejecute: .\run.ps1" -ForegroundColor Cyan
    exit 0
}

if ($InputFiles.Count -eq 0) {
    Start-ComputeWorker
    $PackageJson = Join-Path $WebDirectory "package.json"
    if (-not (Test-Path -LiteralPath $PackageJson -PathType Leaf)) {
        throw "No existe la aplicación web en $WebDirectory"
    }
    Write-Host "No hay lote local. Iniciando la interfaz de carga..." -ForegroundColor Cyan
    Write-Host "La interfaz se abrirá automáticamente en el navegador." -ForegroundColor Green
    $InterfaceUrl = "http://localhost:3000/"
    try {
        $ExistingServer = Invoke-WebRequest -Uri $InterfaceUrl -UseBasicParsing -TimeoutSec 2
        if ($ExistingServer.StatusCode -ge 200 -and $ExistingServer.StatusCode -lt 500) {
            Write-Host "La interfaz ya está activa. Abriendo el servidor existente..." -ForegroundColor Yellow
            Start-Process $InterfaceUrl
            exit 0
        }
    }
    catch {
        # No hay servidor accesible; se inicia uno nuevo a continuación.
    }
    $BrowserJob = Start-Job -ScriptBlock {
        param($Url)
        for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
            try {
                $Response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
                if ($Response.StatusCode -ge 200 -and $Response.StatusCode -lt 500) {
                    Start-Process $Url
                    return
                }
            }
            catch {
                Start-Sleep -Milliseconds 500
            }
        }
    } -ArgumentList $InterfaceUrl
    Push-Location $WebDirectory
    try {
        & npm run dev
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
        Stop-Job -Job $BrowserJob -ErrorAction SilentlyContinue
        Remove-Job -Job $BrowserJob -Force -ErrorAction SilentlyContinue
    }
}

$Arguments = @(
    (Join-Path $ProjectRoot "scripts\run_automatic_pipeline.py"),
    "--input-dir", $ResolvedInput,
    "--unified-output", (Join-Path $ProjectRoot "data\processed\unified_model.json"),
    "--output", (Join-Path $ProjectRoot "outputs\json\open_study_result.json")
)
if ($SystemId) { $Arguments += @("--system-id", $SystemId) }
if ($Revision) { $Arguments += @("--revision", $Revision) }

& $Python @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "El flujo automático terminó con código $LASTEXITCODE"
}
