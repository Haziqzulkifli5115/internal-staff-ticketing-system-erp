# Makes Windows (Chrome and Edge) trust Caddy's local certificate authority, so https://partsdesk.localhost
# opens without a warning. Run once after the first start, in PowerShell **as Administrator**:
#   .\deploy\trust-certificate.ps1
# Firefox keeps its own list: Settings › Privacy & Security › Certificates › View Certificates › Import.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force -Path backups | Out-Null
docker compose -f docker-compose.yml -f docker-compose.app.yml cp caddy:/data/caddy/pki/authorities/local/root.crt backups\caddy-root.crt
certutil -addstore -f "ROOT" backups\caddy-root.crt
Write-Host "Caddy's local certificate authority is trusted. Restart the browser." -ForegroundColor Green
