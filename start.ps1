param([switch]$OpenBrowser)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    & python -m venv (Join-Path $backend '.venv')
    if ($LASTEXITCODE -ne 0) { throw '创建 Python 环境失败' }
}
& $python -m pip install -r (Join-Path $backend 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '安装 Python 依赖失败' }
if (-not (Test-Path -LiteralPath (Join-Path $frontend 'node_modules'))) {
    Push-Location $frontend
    try {
        & npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw '安装前端依赖失败' }
    } finally { Pop-Location }
}

& $python (Join-Path $backend 'check_ports.py')
if ($LASTEXITCODE -ne 0) { throw '服务端口已被占用，请关闭之前的服务窗口' }
$previousLaunchId = $env:COGNIRAG_LAUNCH_ID
$env:COGNIRAG_LAUNCH_ID = [guid]::NewGuid().ToString()
$server = $null
try {
    $server = Start-Process -FilePath $python -ArgumentList @('-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000') -WorkingDirectory $backend -WindowStyle Hidden -PassThru
    $ready = $false
    for ($i = 0; $i -lt 150; $i++) {
        if ($server.HasExited) { throw '后端启动失败，请检查 8000 端口' }
        try {
            $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/health' -TimeoutSec 1
            if ($health.launch_id -eq $env:COGNIRAG_LAUNCH_ID) {
                $ready = $true
                break
            }
            Start-Sleep -Milliseconds 200
        } catch { Start-Sleep -Milliseconds 200 }
    }
    if (-not $ready) { throw '后端启动超时' }
    Write-Host 'CogniRAG http://127.0.0.1:5173/workspace'
    Push-Location $frontend
    try {
        if ($OpenBrowser) {
            & npm.cmd run dev -- --open /workspace
        } else {
            & npm.cmd run dev
        }
        if ($LASTEXITCODE -ne 0) { throw '前端启动失败' }
    } finally { Pop-Location }
} finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id }
    $env:COGNIRAG_LAUNCH_ID = $previousLaunchId
}
