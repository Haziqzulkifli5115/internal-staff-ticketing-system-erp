# PartsDesk backup: the database and the uploaded files, into the backups folder.
#   .\deploy\backup.ps1            (from the PartsDesk folder, with Docker running)
# Keeps the newest 14 backups. Copy the backups folder somewhere safe (another disk or OneDrive) as well.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
New-Item -ItemType Directory -Force -Path backups | Out-Null

# pg_dump runs inside the database container and writes there first, so PowerShell never touches the
# binary dump (redirecting it through PowerShell would corrupt it)
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --file=/tmp/partsdesk.dump'
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed: is the database container running?" }
docker compose cp db:/tmp/partsdesk.dump "backups\partsdesk-$stamp.dump"
docker compose exec -T db rm -f /tmp/partsdesk.dump

if (Test-Path uploads) {
    Compress-Archive -Path uploads\* -DestinationPath "backups\uploads-$stamp.zip" -Force
}

# Keep the newest 14 of each kind
foreach ($pattern in "partsdesk-*.dump", "uploads-*.zip") {
    Get-ChildItem backups -Filter $pattern | Sort-Object Name -Descending | Select-Object -Skip 14 | Remove-Item
}
Write-Host "Backup written: backups\partsdesk-$stamp.dump" -ForegroundColor Green
