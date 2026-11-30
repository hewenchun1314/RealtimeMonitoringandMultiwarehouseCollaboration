$ErrorActionPreference = 'Stop'
$request = $env:ZENTAO_SCHEDULE_REQUEST | ConvertFrom-Json
$name = $request.name
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue

switch ($request.operation) {
    'status' {
        if ($task) { $task.State.ToString().ToLowerInvariant() } else { 'not_installed' }
    }
    'start' {
        if (-not $task) {
            $action = New-ScheduledTaskAction -Execute $request.executable -Argument $request.arguments
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
            $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
                -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
                -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
            Register-ScheduledTask -TaskPath '\' -TaskName $name -Action $action -Trigger $trigger `
                -Principal $principal -Settings $settings | Out-Null
        } else {
            if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $request.executable -or
                $task.Actions[0].Arguments -ne $request.arguments) {
                throw 'Existing task has a different command. Inspect its action before changing it.'
            }
            if ($task.State -eq 'Running') { return }
            Enable-ScheduledTask -TaskPath '\' -TaskName $name | Out-Null
        }
        Start-ScheduledTask -TaskPath '\' -TaskName $name
    }
    'pause' {
        if ($task) {
            Disable-ScheduledTask -TaskPath '\' -TaskName $name | Out-Null
            Stop-ScheduledTask -TaskPath '\' -TaskName $name
        }
    }
    default { throw 'Unknown task operation' }
}
