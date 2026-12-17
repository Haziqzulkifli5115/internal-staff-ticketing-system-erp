$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
New-Item -ItemType Directory -Force -Path backups | Out-Null

docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --file=/tmp/partsdesk.dump'
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed: is the database container running?" }
docker compose cp db:/tmp/partsdesk.dump "backups\partsdesk-$stamp.dump"
docker compose exec -T db rm -f /tmp/partsdesk.dump

if (Test-Path uploads) {
    Compress-Archive -Path uploads\* -DestinationPath "backups\uploads-$stamp.zip" -Force
}

foreach ($pattern in "partsdesk-*.dump", "uploads-*.zip") {
    Get-ChildItem backups -Filter $pattern | Sort-Object Name -Descending | Select-Object -Skip 14 | Remove-Item
}
Write-Host "Backup written: backups\partsdesk-$stamp.dump" -ForegroundColor Green
