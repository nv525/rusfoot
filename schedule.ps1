# Задача Планировщика Windows: обновление данных каждый понедельник в 00:00
# по местному времени (на этом компьютере — Новосибирск, UTC+7).
#
# Необязательно: основное расписание живёт в GitHub Actions и работает без
# включённого компьютера. Этот скрипт — запасной вариант «на всякий случай».
#
#   powershell -ExecutionPolicy Bypass -File schedule.ps1
#   powershell -ExecutionPolicy Bypass -File schedule.ps1 -Time 06:30
#   powershell -ExecutionPolicy Bypass -File schedule.ps1 -Remove

param(
    [switch]$Remove,
    [string]$Time = "00:00"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$taskName = "RusFoot - обновление данных"

if ($Remove) {
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
        Write-Host "Задача «$taskName» удалена."
    } else {
        Write-Host "Задачи «$taskName» нет."
    }
    return
}

if (-not (Test-Path (Join-Path $root "run.bat"))) {
    throw "run.bat не найден рядом со скриптом: $root"
}

$action = New-ScheduledTaskAction `
    -Execute "cmd.exe" `
    -Argument "/c `"`"$root\run.bat`" --deploy`"" `
    -WorkingDirectory $root

$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At $Time

$settings = New-ScheduledTaskSettingsSet `
    -WakeToRun `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3)

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Еженедельный сбор статистики российских футболистов за рубежом и публикация на GitHub Pages" `
    -Force | Out-Null

$next = (Get-ScheduledTaskInfo -TaskName $taskName).NextRunTime

Write-Host "Готово: задача «$taskName»"
Write-Host "  расписание: каждый понедельник в $Time (местное время)"
Write-Host "  следующий запуск: $next"
Write-Host "  если компьютер спит — задача разбудит его"
Write-Host ""
Write-Host "Проверить вручную:  Start-ScheduledTask -TaskName '$taskName'"
Write-Host "Удалить задачу:     powershell -ExecutionPolicy Bypass -File schedule.ps1 -Remove"
