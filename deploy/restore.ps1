# PartsDesk restore: puts a backup made by backup.ps1 back. EVERYTHING in the database is replaced.
#   .\deploy\restore.ps1 backups\partsdesk-20261216-0900.dump
# Stop the API and worker first:  docker compose -f docker-compose.yml -f docker-compose.app.yml stop api worker
param([Parameter(Mandatory = $true)][string]$DumpFile)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path $DumpFile)) { throw "File not found: $DumpFile" }
$answer = Read-Host "This replaces ALL PartsDesk data with $DumpFile. Type RESTORE to continue"
if ($answer -ne "RESTORE") { Write-Host "Cancelled."; exit 1 }

docker compose cp $DumpFile db:/tmp/restore.dump
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner /tmp/restore.dump'
docker compose exec -T db rm -f /tmp/restore.dump
$zip = $DumpFile -replace "partsdesk-(.*)\.dump$", 'uploads-$1.zip'
if (Test-Path $zip) {
    Expand-Archive -Path $zip -DestinationPath uploads -Force
    Write-Host "Uploaded files restored from $zip"
}
Write-Host "Restored. Run python scripts\migrate.py (or start the stack, which migrates) and start the API again." -ForegroundColor Green
