# Installe le releve des sondes (a lancer en administrateur).
#   - pilote PawnIO (acces aux sondes du processeur)
#   - copie du script et de LibreHardwareMonitor dans Program Files, ou seul un
#     administrateur peut les modifier (ils sont lances avec des droits eleves)
#   - tache planifiee : demarrage a l'ouverture de session
# Desinstallation : .\install-sensors.ps1 -Uninstall
# (Pas d'accents : PowerShell 5.1 lit les .ps1 sans BOM en ANSI.)
param([switch]$Uninstall, [string]$Log)
$ErrorActionPreference = 'Stop'
$task = 'AndroidDesk sondes'
$dest = Join-Path $env:ProgramFiles 'AndroidDeskSensors'
$tools = Join-Path (Split-Path (Split-Path $PSScriptRoot)) 'tools\sensors'
if ($Log) { Start-Transcript -Path $Log -Force | Out-Null }
try {
    Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-ScheduledTask -TaskName $task
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
        Start-Sleep -Seconds 2
    }
    if ($Uninstall) {
        if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
        'Sondes desinstallees. Le pilote PawnIO se retire depuis les applications Windows.'
        return
    }

    $expected = '1F519A22E47187F70A1379A48CA604981C4FCF694F4E65B734AAA74A9FBA3032'
    $setup = Join-Path $tools 'PawnIO_setup.exe'
    if ((Get-FileHash $setup).Hash -ne $expected) { throw 'PawnIO_setup.exe : empreinte inattendue' }
    $p = Start-Process $setup -ArgumentList '-install' -Wait -PassThru
    "PawnIO : code $($p.ExitCode)"

    New-Item -ItemType Directory -Force $dest | Out-Null
    Copy-Item (Join-Path $tools 'lhm\*.dll') $dest -Force
    Copy-Item (Join-Path $PSScriptRoot 'sensors.ps1') $dest -Force
    Get-ChildItem $dest | Unblock-File

    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\conhost.exe" `
        -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$dest\sensors.ps1`"" -WorkingDirectory $dest
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
        -Description 'Releve les temperatures pour AndroidDesk' | Out-Null
    Start-ScheduledTask -TaskName $task
    'OK'
}
catch { "ERREUR : $_" }
finally { if ($Log) { Stop-Transcript | Out-Null } }
