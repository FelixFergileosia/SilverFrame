# Registers scheduled task ExplainerMedia at logon.
# Run this only when the daemon should start on every login.
$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "venv python missing: $python"
}
$action = New-ScheduledTaskAction -Execute $python -Argument "-m explainer_media serve" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "ExplainerMedia" -Action $action -Trigger $trigger -Description "Explainer media daemon on 127.0.0.1:3196" | Out-Null
Write-Output "registered ExplainerMedia"
