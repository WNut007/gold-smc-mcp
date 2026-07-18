# start.ps1 - one-shot launcher for the gold-smc MCP stack (ASCII only).
# Run from C:\dev\tradingview :  cd C:\dev\tradingview ; .\start.ps1

$ErrorActionPreference = "Stop"
$root      = $PSScriptRoot
$port      = 8000
$serverCmd = "py mcp_server.py"
$cfExe     = Join-Path $root "cloudflared.exe"
$tunLog    = Join-Path $root "tunnel.log"

Write-Host "`n=== gold-smc launcher ===" -ForegroundColor Cyan
Set-Location $root

# 0) sanity: required files present
foreach ($f in @("mcp_server.py","smc_core.py")) {
    if (-not (Test-Path (Join-Path $root $f))) { throw "Missing $f in this folder" }
}
if (-not (Test-Path $cfExe)) { throw "Missing cloudflared.exe - download it into this folder first" }

# 1) start the MCP server in a new window that stays open
Write-Host "[1/3] Starting MCP server on port $port ..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList @(
    "-NoExit","-Command","Set-Location '$root'; $serverCmd"
) -WindowStyle Normal

# wait until the port actually accepts a connection (up to ~30s)
$ready = $false
foreach ($i in 1..30) {
    Start-Sleep -Seconds 1
    try {
        $c = New-Object Net.Sockets.TcpClient
        $c.Connect("127.0.0.1",$port); $c.Close(); $ready = $true; break
    } catch { }
}
if (-not $ready) { throw "Server did not come up in 30s - check the server window for errors" }
Write-Host "      Server ready (port $port responds) [OK]" -ForegroundColor Green

# 2) start the tunnel in a new window.
#    cloudflared writes its own log file directly (--logfile), so we do NOT pipe
#    its stderr through PowerShell - that is what produced the red NativeCommandError.
Write-Host "[2/3] Starting Cloudflare tunnel ..." -ForegroundColor Yellow
if (Test-Path $tunLog) { Remove-Item $tunLog -Force }
Start-Process powershell -ArgumentList @(
    "-NoExit","-Command",
    "Set-Location '$root'; .\cloudflared.exe tunnel --url http://localhost:$port --logfile '$tunLog'"
) -WindowStyle Normal

# 3) scrape the trycloudflare URL out of the log file (up to ~40s)
Write-Host "[3/3] Waiting for tunnel URL ..." -ForegroundColor Yellow
$publicUrl = $null
foreach ($i in 1..40) {
    Start-Sleep -Seconds 1
    if (Test-Path $tunLog) {
        $m = Select-String -Path $tunLog -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($m) { $publicUrl = $m.Matches[0].Value; break }
    }
}
if (-not $publicUrl) { throw "Could not read tunnel URL - open the tunnel window and copy it, then add /mcp" }

$mcpUrl = "$publicUrl/mcp"

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host " READY - paste this URL into the Claude connector (gold-smc):" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host "`n   $mcpUrl`n" -ForegroundColor White
try { Set-Clipboard -Value $mcpUrl; Write-Host " (copied to clipboard - just paste)`n" -ForegroundColor DarkGray } catch { }
Write-Host " Claude -> Settings -> Connectors -> gold-smc -> edit URL -> paste -> Save" -ForegroundColor Gray
Write-Host " Do NOT close the two new windows (server + tunnel) - closing breaks the link.`n" -ForegroundColor Gray
