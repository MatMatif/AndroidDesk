# Releve des sondes (temperatures, ventilateurs, frequences) pour AndroidDesk.
# Tourne en administrateur, sans serveur ni fenetre : ecrit seulement sensors.json
# a cote de lui. Installe dans Program Files par install-sensors.ps1.
# (Pas d'accents : PowerShell 5.1 lit les .ps1 sans BOM en ANSI.)
param([string]$LibDir = $PSScriptRoot, [string]$OutFile = "$PSScriptRoot\sensors.json", [switch]$Once)
$ErrorActionPreference = 'Stop'

$mutex = New-Object System.Threading.Mutex($false, 'Global\AndroidDeskSensors')
if (-not $Once -and -not $mutex.WaitOne(0)) { exit 0 }

Add-Type -Path (Join-Path $LibDir 'LibreHardwareMonitorLib.dll')
$pc = New-Object LibreHardwareMonitor.Hardware.Computer
$pc.IsCpuEnabled = $true
$pc.IsGpuEnabled = $true
$pc.IsMotherboardEnabled = $true
$pc.IsStorageEnabled = $true
$pc.Open()

$wanted = 'Temperature', 'Fan', 'Clock', 'Load', 'Power'
function Add-Hardware($hw, $list) {
    $hw.Update()
    foreach ($s in $hw.Sensors) {
        $type = [string]$s.SensorType
        if ($wanted -contains $type -and $null -ne $s.Value -and -not [single]::IsNaN($s.Value)) {
            [void]$list.Add(@{ hw = $hw.Name; id = [string]$hw.Identifier; kind = [string]$hw.HardwareType
                    name = $s.Name; type = $type; value = [math]::Round([double]$s.Value, 1) })
        }
    }
    foreach ($sub in $hw.SubHardware) { Add-Hardware $sub $list }
}

$utf8 = New-Object System.Text.UTF8Encoding($false)
while ($true) {
    $list = New-Object System.Collections.ArrayList
    foreach ($hw in $pc.Hardware) { try { Add-Hardware $hw $list } catch {} }
    $json = @{ time = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); sensors = $list } | ConvertTo-Json -Depth 4 -Compress
    try { [IO.File]::WriteAllText($OutFile, $json, $utf8) } catch {}  # fichier en cours de lecture : au tour suivant
    if ($Once) { break }
    Start-Sleep -Seconds 2
}
$pc.Close()
