# Registers scheduled task ExplainerMedia at logon for the current user.
# `pythonw -m explainer_media start` starts the daemon without a console window (output goes to daemon.log in
# the data folder) and exits; when the daemon already answers it does nothing. Running this again replaces the task.
$ErrorActionPreference = "Stop"
$pythonw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path -LiteralPath $pythonw)) {
    throw "venv pythonw missing: $pythonw"
}
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m explainer_media start" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName "ExplainerMedia" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Starts the explainer-media daemon on 127.0.0.1:3196 at logon" -Force | Out-Null
Write-Output "registered ExplainerMedia"
