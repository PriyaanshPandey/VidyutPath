param(
    [switch]$NoServer,
    [string]$PythonExe = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RepoRoot

try {
    $env:PYTHONPATH = "$RepoRoot"

    if (-not $PythonExe) {
        $CondaPython = "C:\Users\Vikra\anaconda3\envs\evplan\python.exe"
        if ($env:VIRTUAL_ENV -and (Test-Path (Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"))) {
            $PythonExe = Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"
        } elseif ($env:CONDA_PREFIX -and ($env:CONDA_DEFAULT_ENV -eq "evplan") -and (Test-Path (Join-Path $env:CONDA_PREFIX "python.exe"))) {
            $PythonExe = Join-Path $env:CONDA_PREFIX "python.exe"
        } elseif (Test-Path $CondaPython) {
            $PythonExe = $CondaPython
        } else {
            $PythonExe = "python"
        }
    }

    if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
        Write-Host "[demo] .env not found; copying .env.example -> .env"
        Copy-Item ".env.example" ".env"
    }

    if (Test-Path ".env") {
        Get-Content ".env" | ForEach-Object {
            if ($_ -match '^\s*([^#][^=]*)\s*=\s*(.*)\s*$') {
                $k = $Matches[1].Trim()
                $v = $Matches[2].Trim()
                if (-not [Environment]::GetEnvironmentVariable($k)) {
                    [Environment]::SetEnvironmentVariable($k, $v, "Process")
                }
            }
        }
    }

    $PgUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "urjax" }
    $PgDb = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "urjax" }

    Write-Host "[1/7] Starting PostGIS Docker container..."
    docker compose up -d postgis
    if ($LASTEXITCODE -ne 0) { throw "docker compose up -d postgis failed" }

    Write-Host "[2/7] Waiting for PostGIS healthcheck..."
    $Ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        docker compose exec -T postgis pg_isready -U $PgUser -d $PgDb | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $Ready = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $Ready) { throw "PostGIS did not become ready in time." }

    Write-Host "[3/7] Running Alembic migrations..."
    & $PythonExe -m alembic -c db/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade head failed" }

    Write-Host "[4/7] Loading boundaries (36 states, 735 districts) & seeding vehicle classes..."
    & $PythonExe -m pipeline.run --load-boundaries
    if ($LASTEXITCODE -ne 0) { throw "Loading boundaries failed" }

    if (Test-Path "data_lake/reference/district_alias_approved.csv") {
        & $PythonExe -m pipeline.run --import-approved-aliases
        if ($LASTEXITCODE -ne 0) { throw "Importing approved district aliases failed" }
    }

    & $PythonExe -m db.seeds.seed_vehicle_class_map
    if ($LASTEXITCODE -ne 0) { throw "Seeding vehicle_class_map failed" }

    Write-Host "[5/7] Running idempotent URJA-X full pipeline (chargers, ev, traffic, derived, DQ report)..."
    & $PythonExe -m pipeline.run all
    if ($LASTEXITCODE -ne 0) { throw "pipeline.run all failed" }

    Write-Host "[6/7] Seeding demo users/proposals & draining job queue..."
    & $PythonExe -m db.seeds.seed_demo_users
    if ($LASTEXITCODE -ne 0) { throw "Seeding demo users failed" }

    & $PythonExe -m pipeline.worker --once
    if ($LASTEXITCODE -ne 0) { throw "Worker --once failed" }

    Write-Host ""
    Write-Host "URJA-X Demo DB Ready:"
    Write-Host "  API Swagger UI : http://localhost:8000/docs"
    Write-Host "  DQ Dashboard   : http://localhost:8000/data/quality/dashboard?format=html"
    Write-Host "  Demo logins    : admin@urjax.gov.in | mhi.officer@urjax.gov.in | nodal.mh@urjax.gov.in | nodal.ka@urjax.gov.in"

    if (-not $NoServer) {
        Write-Host "[7/7] Starting FastAPI server on http://0.0.0.0:8000 ..."
        & $PythonExe -m uvicorn api.app:app --host 0.0.0.0 --port 8000
    } else {
        Write-Host "[7/7] -NoServer specified; skipping uvicorn startup."
    }
} finally {
    Pop-Location
}
