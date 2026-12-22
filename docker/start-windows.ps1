# Starts Presales Sizing on a Windows PC that has Docker Desktop. Safe to run again at any time.
param([string]$Email, [string]$Name)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Set-Location (Split-Path $PSScriptRoot)

function Stop-WithMessage([string]$Text) {
    Write-Host "`n$Text" -ForegroundColor Yellow
    exit 1
}

function Test-Docker {
    cmd /c 'docker info >nul 2>nul'
    return $LASTEXITCODE -eq 0
}

function Test-PortFree([int]$Port) {
    $listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback, $Port)
    try { $listener.Start(); return $true } catch { return $false } finally { $listener.Stop() }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    if (-not $env:CI) { Start-Process 'https://docs.docker.com/desktop/setup/install/windows-install/' }
    Stop-WithMessage 'Máy chưa có Docker Desktop. Trang tải vừa được mở: cài xong, khởi động lại máy rồi bấm đúp file này lần nữa.'
}

if (-not (Test-Docker)) {
    Write-Host 'Đang mở Docker Desktop, có thể mất vài phút...'
    cmd /c 'docker desktop start >nul 2>nul'
    $deadline = (Get-Date).AddMinutes(4)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) {
            Stop-WithMessage 'Docker Desktop chưa chạy. Hãy mở Docker Desktop từ menu Start, đợi đến khi báo đang chạy (Engine running), rồi bấm đúp file này lần nữa.'
        }
        Start-Sleep -Seconds 3
    }
}

# Kept outside this folder: a newer copy of the program must find the same database password.
$settingsDir = Join-Path $env:LOCALAPPDATA 'Presales'
$settings = Join-Path $settingsDir 'settings.env'
if (-not (Test-Path $settings)) {
    cmd /c 'docker volume inspect presales_db >nul 2>nul'
    if ($LASTEXITCODE -eq 0) {
        Stop-WithMessage "Đã có dữ liệu Presales trong Docker nhưng thiếu file $settings chứa mật khẩu. Hãy khôi phục file đó trước khi chạy tiếp."
    }
    $port = 8080..8099 | Where-Object { Test-PortFree $_ } | Select-Object -First 1
    if (-not $port) { Stop-WithMessage 'Các cổng từ 8080 đến 8099 đều đang bận.' }
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $password = ($bytes | ForEach-Object { $_.ToString('x2') }) -join ''
    New-Item -ItemType Directory -Force $settingsDir | Out-Null
    Set-Content -Path $settings -Encoding Ascii -Value "POSTGRES_PASSWORD=$password", "PRESALES_LISTEN=127.0.0.1:$port"
}
$port = (Select-String -Path $settings -Pattern '^PRESALES_LISTEN=.*:(\d+)\s*$').Matches[0].Groups[1].Value
$url = "http://localhost:$port"

Write-Host 'Đang khởi động Presales Sizing. Lần đầu cần tải và dựng, có thể mất 5 đến 15 phút...'
docker compose --env-file $settings up -d --build --wait
if ($LASTEXITCODE -ne 0) { Stop-WithMessage 'Chưa khởi động được. Hãy chụp màn hình này gửi lại để được hỗ trợ.' }

docker compose --env-file $settings exec -T backend python -m app.cli has-admin
if ($LASTEXITCODE -ne 0) {
    Write-Host "`nTạo tài khoản đăng nhập đầu tiên. Mật khẩu từ 12 ký tự, khi gõ sẽ không hiện ra."
    do {
        if (-not $Email) { $Email = Read-Host 'Email' }
        if (-not $Name) { $Name = Read-Host 'Tên của bạn' }
        docker compose --env-file $settings exec backend python -m app.cli create-admin $Email $Name
        $created = $LASTEXITCODE -eq 0
        if (-not $created) { $Email = $Name = '' }
    } until ($created)
}

Write-Host "`nXong. Mở $url để dùng. Lần sau chỉ cần mở Docker Desktop rồi vào lại địa chỉ này." -ForegroundColor Green
if (-not $env:CI) { Start-Process $url }
exit 0
