param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet("up", "down", "psql", "migrate", "test")]
    [string]$Command
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RepoRoot

try {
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

    switch ($Command) {
        "up" {
            docker compose up -d
        }
        "down" {
            docker compose down
        }
        "psql" {
            docker compose exec postgis psql -U $PgUser -d $PgDb
        }
        "migrate" {
            alembic -c db/alembic.ini upgrade head
        }
        "test" {
            pytest -q tests/db
        }
    }
} finally {
    Pop-Location
}
