$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "venv python missing: $python"
}
& $python -m explainer_media serve
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
