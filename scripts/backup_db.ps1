param(
    [int]$Keep = 7,
    [string]$BackupDir = "data_lake/backups"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RepoRoot
try {
    $py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "C:\Users\Vikra\anaconda3\envs\evplan\python.exe" }
    & $py -m pipeline.backup --dir $BackupDir --keep $Keep
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
