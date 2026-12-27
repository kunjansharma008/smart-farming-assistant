$ErrorActionPreference = 'Stop'
$taskName = 'SmartFarmingAssistantNewsScheduler'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task -and $task.Actions[0].Execute -eq $python) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "Removed $taskName."
} elseif ($task) {
    throw 'The task belongs to a different application.'
} else {
    Write-Output 'Task is not installed.'
}
