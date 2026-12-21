param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectDir = $PSScriptRoot
$address = 'http://127.0.0.1:8000'
$logDir = Join-Path $projectDir 'logs'

function Test-GeoCoreService {
    try {
        $health = Invoke-RestMethod -Uri "$address/api/health" -TimeoutSec 2
        return ($health.status -eq 'ok' -and $health.tables -eq 22)
    } catch { return $false }
}

try {
    if (-not (Test-GeoCoreService)) {
        $pythonExe = (Get-Command python -ErrorAction Stop).Source
        & $pythonExe -c 'import fastapi, uvicorn, pydantic'
        if ($LASTEXITCODE -ne 0) {
            throw 'Missing dependencies. Run: python -m pip install -r requirements.txt'
        }
        Push-Location -LiteralPath $projectDir
        try {
            & $pythonExe (Join-Path $projectDir 'init_framework.py')
            if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }
        } finally { Pop-Location }
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $stdoutPath = Join-Path $logDir 'server.stdout.log'
        $stderrPath = Join-Path $logDir 'server.stderr.log'
        $serverProcess = Start-Process -FilePath $pythonExe `
            -ArgumentList @('-m','uvicorn','server:app','--host','127.0.0.1','--port','8000') `
            -WorkingDirectory $projectDir -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
        $ready = $false
        for ($attempt = 0; $attempt -lt 40; $attempt++) {
            if (Test-GeoCoreService) { $ready = $true; break }
            $serverProcess.Refresh()
            if ($serverProcess.HasExited) { break }
            Start-Sleep -Milliseconds 250
        }
        if (-not $ready) {
            if (Test-Path -LiteralPath $stderrPath) { Get-Content -LiteralPath $stderrPath -Tail 15 }
            throw "Server did not become ready. Check $stderrPath (port 8000 may be occupied)."
        }
    }
    Write-Host "GeoCoreDB is ready: $address" -ForegroundColor Green
    if (-not $NoBrowser) { Start-Process $address }
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
