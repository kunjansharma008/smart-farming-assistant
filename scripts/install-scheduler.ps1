$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
$backend = Join-Path $root 'backend'
$taskName = 'SmartFarmingAssistantNewsScheduler'
if (-not (Test-Path -LiteralPath $python)) { throw 'Project virtual environment is missing.' }
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing -and $existing.Actions[0].Execute -ne $python) {
    throw 'A different application already uses this task name.'
}
$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$next = [DateTimeOffset]::FromUnixTimeSeconds((([math]::Floor(($now - 1800) / 7200) + 1) * 7200 + 1800))
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours 2)
$repeat.StartBoundary = $next.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ss'Z'")
$repeat.Repetition.StopAtDurationEnd = $false
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$action = New-ScheduledTaskAction -Execute $python -Argument '-m app.scheduler' -WorkingDirectory $backend
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($repeat, $logon) -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Output "Installed $taskName. Next scheduled boundary UTC $($next.UtcDateTime.ToString('u'))."
