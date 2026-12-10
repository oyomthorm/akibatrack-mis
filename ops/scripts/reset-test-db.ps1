# reset-test-db.ps1 — wipe the test database.
#
# The schema is created by pytest fixtures (app/conftest.py).
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File ops\scripts\reset-test-db.ps1

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repoRoot

$pgPassword = Read-Host "Enter the password for the 'postgres' superuser" -AsSecureString
$pgPlain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($pgPassword)
)
$env:PGPASSWORD = $pgPlain

Write-Host "Dropping sacco_test ..."
psql -q -U postgres -h localhost -p 5432 -d postgres -c "DROP DATABASE IF EXISTS sacco_test;"
psql -q -U postgres -h localhost -p 5432 -d postgres -c "CREATE DATABASE sacco_test OWNER sacco;"
psql -q -U sacco    -h localhost -p 5432 -d sacco_test -c "GRANT ALL ON SCHEMA public TO sacco; ALTER SCHEMA public OWNER TO sacco;"
psql -q -U postgres -h localhost -p 5432 -d sacco_test -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "Test DB reset. Run pytest to recreate the schema." -ForegroundColor Green