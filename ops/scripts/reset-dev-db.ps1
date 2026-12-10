# reset-dev-db.ps1 — wipe and rebuild the dev database.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File ops\scripts\reset-dev-db.ps1

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repoRoot

$pgPassword = Read-Host "Enter the password for the 'postgres' superuser" -AsSecureString
$pgPlain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($pgPassword)
)
$env:PGPASSWORD = $pgPlain

Write-Host "Dropping sacco_dev ..."
psql -q -U postgres -h localhost -p 5432 -d postgres -c "DROP DATABASE IF EXISTS sacco_dev;"
psql -q -U postgres -h localhost -p 5432 -d postgres -c "CREATE DATABASE sacco_dev OWNER sacco;"
psql -q -U sacco    -h localhost -p 5432 -d sacco_dev -c "GRANT ALL ON SCHEMA public TO sacco; ALTER SCHEMA public OWNER TO sacco;"
psql -q -U postgres -h localhost -p 5432 -d sacco_dev -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue

$env:FLASK_ENV = "dev"
$env:FLASK_APP = "wsgi.py"

& .\.venv\Scripts\python.exe -m flask db upgrade
& .\.venv\Scripts\python.exe -m flask seed-platform
& .\.venv\Scripts\python.exe -m flask seed-demo-tenant

Write-Host ""
Write-Host "Dev DB reset and reseeded." -ForegroundColor Green