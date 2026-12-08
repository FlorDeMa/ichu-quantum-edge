<#
.SYNOPSIS
Start the quantum edge for a live Wokwi demo, with its own database and quantum alerts on.

.DESCRIPTION
Registers the devices listed in a private tab-separated file (device_id, api_key, label), starts
the Edge API in its own window, optionally opens an ngrok tunnel to it, and warms up the quantum
classifier so the first collar reading is not slowed down by model training. Keep the devices file
outside the repository: it holds device keys.

.EXAMPLE
.\scripts\start_quantum_demo.ps1 -DevicesFile ..\video\demo-devices.local.tsv -ResetDatabase
#>
param(
    [Parameter(Mandatory = $true)][string]$DevicesFile,
    [string]$DatabasePath = 'var\quantum-demo.db',
    [int]$Port = 5000,
    [string]$NgrokUrl = '',
    [switch]$ResetDatabase
)
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
# GetFullPath, not Resolve-Path: folder names such as "[2026-2]" would be read as wildcards.
$devices = [IO.Path]::GetFullPath($DevicesFile)
$database = [IO.Path]::GetFullPath((Join-Path $root $DatabasePath))
Set-Location -LiteralPath $root

if (-not (Test-Path -LiteralPath $python)) { throw "Create the virtual environment first: $python" }
if (-not (Test-Path -LiteralPath $devices)) { throw "Devices file not found: $devices" }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $database) | Out-Null
if ($ResetDatabase) {
    foreach ($file in @($database, "$database-wal", "$database-shm")) {
        if (-not (Test-Path -LiteralPath $file)) { continue }
        try {
            Remove-Item -LiteralPath $file
        } catch {
            throw "Cannot reset $file. Close the running edge window (ICHU QUANTUM EDGE) and try again."
        }
    }
}

# Child windows inherit these variables. No cloud: the quantum classifier raises alerts on its own.
$env:APP_ENV = 'development'
$env:DEBUG = 'false'
$env:HOST = '127.0.0.1'
$env:PORT = "$Port"
$env:DATABASE_PATH = $database
$env:SEED_DEVELOPMENT_DATA = 'false'
$env:CLOUD_API_BASE_URL = ''
$env:QUANTUM_ALERTS_ENABLED = 'true'

foreach ($line in Get-Content -LiteralPath $devices) {
    if ($line -match '^\s*(#|$)') { continue }
    $fields = $line -split "`t"
    if ($fields.Count -lt 2) { throw "Expected device_id<TAB>api_key<TAB>label in: $line" }
    $env:DEVICE_API_KEY = $fields[1].Trim()
    $label = if ($fields.Count -gt 2) { $fields[2].Trim() } else { '' }
    $output = & $python -m flask --app app register-device $fields[0].Trim() 2>&1 | Select-Object -Last 1
    Write-Host "$output $label"
}
Remove-Item Env:DEVICE_API_KEY

Start-Process powershell -ArgumentList '-NoExit', '-Command', "`$host.UI.RawUI.WindowTitle='ICHU QUANTUM EDGE'; & '$python' app.py"
if ($NgrokUrl) {
    Start-Process powershell -ArgumentList '-NoExit', '-Command', "`$host.UI.RawUI.WindowTitle='NGROK'; ngrok http --url $NgrokUrl $Port"
}

$base = "http://127.0.0.1:$Port"
$ready = $false
foreach ($attempt in 1..60) {
    try {
        Invoke-RestMethod "$base/api/v1/status" -TimeoutSec 2 | Out-Null
        $ready = $true
        break
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ready) { throw "The edge did not answer at $base within 60 seconds" }

# The first quantum call trains the QSVC; do it now instead of during the first collar reading.
$sample = @{ body_temperature = 38.6; activity_index = 45; heart_rate = 65; methane_index = 20 } | ConvertTo-Json
Invoke-RestMethod "$base/api/v1/quantum/analyze-reading" -Method Post -ContentType 'application/json' -Body $sample -TimeoutSec 120 | Out-Null

Write-Host "Quantum edge ready at $base (quantum alerts on, database $database)" -ForegroundColor Green
if ($NgrokUrl) { Write-Host "Public URL for the Wokwi firmware: $NgrokUrl" -ForegroundColor Cyan }
Write-Host 'Start the Wokwi collar and alert panel now, then run scripts\demo_quantum_tour.py.'
