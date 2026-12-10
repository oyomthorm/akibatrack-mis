# setup-dev.ps1
#
# One-shot developer environment bootstrap for SACCO MIS (Windows).
#
# Idempotent: safe to re-run. Skips steps that are already done.
#
# What it does:
#   1. Verifies Python 3.13 and PostgreSQL 17 are installed.
#   2. Creates the sacco role and sacco_dev / sacco_test databases.
#   3. Enables pgcrypto + pg_trgm.
#   4. Creates .venv and installs requirements/dev.txt.
#   5. Copies .env.example to .env (if missing).
#   6. Runs migrations and seeds the demo tenant.
#   7. Prints next steps.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File ops\scripts\setup-dev.ps1
#
# Optional flags:
#   -SkipDb        Skip database creation / extension setup
#   -SkipSeed      Skip migrations + seeding (env only)
#   -PythonPath    Path to python.exe (defaults to py -3.13 lookup)

param(
    [switch]$SkipDb,
    [switch]$SkipSeed,
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repoRoot

function Section($msg) {
    Write-Host ""
    Write-Host "=== $msg ===" -ForegroundColor Cyan
}

function Ok($msg) {
    Write-Host "  OK  $msg" -ForegroundColor Green
}

function Warn($msg) {
    Write-Host "  !!  $msg" -ForegroundColor Yellow
}

function Fail($msg) {
    Write-Host "  XX  $msg" -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------------------
# 1. Python 3.13
# ---------------------------------------------------------------------------
Section "Python"

$pyExe = $null
if ($PythonPath -ne "") {
    if (Test-Path $PythonPath) { $pyExe = $PythonPath }
    else { Fail "Specified PythonPath not found: $PythonPath" }
}

if (-not $pyExe) {
    $candidates = @(
        "C:\Users\$env:USERNAME\AppData\Local\Programs\Python\Python313\python.exe",
        "C:\Python313\python.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $pyExe = $c; break }
    }
}

if (-not $pyExe) {
    try {
        $found = & py -3.13 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $found) { $pyExe = $found.Trim() }
    } catch {}
}

if (-not $pyExe) {
    Fail "Python 3.13 not found. Install it from https://www.python.org/downloads/windows/ (check 'Add to PATH')."
}
Ok "Python: $pyExe"

# ---------------------------------------------------------------------------
# 2. PostgreSQL 17
# ---------------------------------------------------------------------------
Section "PostgreSQL"

$pgService = Get-Service -Name postgresql-x64-17 -ErrorAction SilentlyContinue
if (-not $pgService) {
    Warn "Service 'postgresql-x64-17' not found. Assuming PostgreSQL is installed and reachable at localhost:5432."
} elseif ($pgService.Status -ne "Running") {
    Warn "Service 'postgresql-x64-17' is not running. Attempting to start..."
    try {
        Start-Service postgresql-x64-17
        Ok "Started postgresql-x64-17"
    } catch {
        Fail "Could not start postgresql-x64-17. Start it manually and re-run."
    }
} else {
    Ok "postgresql-x64-17 is running"
}

if (Get-Command psql -ErrorAction SilentlyContinue) {
    Ok "psql found in PATH"
} else {
    $pgBin = "C:\Program Files\PostgreSQL\17\bin"
    if (Test-Path "$pgBin\psql.exe") {
        $env:Path = "$pgBin;$env:Path"
        Ok "psql added to PATH for this session ($pgBin)"
    } else {
        Fail "psql.exe not found. Ensure PostgreSQL 17 Command Line Tools are installed."
    }
}

# ---------------------------------------------------------------------------
# 3. Database + role + extensions
# ---------------------------------------------------------------------------
if (-not $SkipDb) {
    Section "Database (role sacco, sacco_dev, sacco_test)"

    $pgPassword = Read-Host "Enter the password for the 'postgres' superuser" -AsSecureString
    $pgPlain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($pgPassword)
    )
    $env:PGPASSWORD = $pgPlain

    # psql helper — quiet, discards NOTICE output on stderr, checks exit code.
    # Postgres sends NOTICE messages to stderr; with $ErrorActionPreference = "Stop",
    # PowerShell treats any stderr output as a terminating error even on exit 0.
    function Psql-Exec([string]$db, [string]$sql) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $out = & psql -q -U postgres -h localhost -p 5432 -d $db -tAc $sql 2>$null | Out-String
            $code = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEap
        }
        if ($code -ne 0) { throw "psql failed (exit $code): $sql" }
        return $out.Trim()
    }

    # Role
    $roleExists = (Psql-Exec "postgres" "SELECT 1 FROM pg_roles WHERE rolname='sacco';")
    if ($roleExists -ne "1") {
        Psql-Exec "postgres" "CREATE ROLE sacco WITH LOGIN PASSWORD 'sacco';" | Out-Null
        Ok "Created role 'sacco'"
    } else {
        Ok "Role 'sacco' already exists"
    }

    # Databases
    foreach ($dbName in @("sacco_dev", "sacco_test")) {
        $dbExists = (Psql-Exec "postgres" "SELECT 1 FROM pg_database WHERE datname='$dbName';")
        if ($dbExists -ne "1") {
            Psql-Exec "postgres" "CREATE DATABASE $dbName OWNER sacco;" | Out-Null
            Ok "Created database '$dbName'"
        } else {
            Ok "Database '$dbName' already exists"
        }

        Psql-Exec $dbName "GRANT ALL ON SCHEMA public TO sacco;"    | Out-Null
        Psql-Exec $dbName "ALTER SCHEMA public OWNER TO sacco;"     | Out-Null
        Psql-Exec $dbName "CREATE EXTENSION IF NOT EXISTS pgcrypto;" | Out-Null
        Psql-Exec $dbName "CREATE EXTENSION IF NOT EXISTS pg_trgm;"  | Out-Null
        Ok "Schema + extensions ready on '$dbName'"
    }

    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
} else {
    Section "Database (skipped via -SkipDb)"
}

# ---------------------------------------------------------------------------
# 4. Virtual environment + dependencies
# ---------------------------------------------------------------------------
Section "Virtual environment"

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $pyExe -m venv .venv
    Ok "Created .venv"
} else {
    Ok ".venv already exists"
}

$venvPython = ".\.venv\Scripts\python.exe"
& $venvPython -m pip install --upgrade pip | Out-Null
Ok "Upgraded pip"

Write-Host "  Installing requirements/dev.txt ... (this may take a few minutes)"
& $venvPython -m pip install -r requirements\dev.txt
if ($LASTEXITCODE -ne 0) { Fail "pip install failed" }
Ok "Dependencies installed"

# ---------------------------------------------------------------------------
# 5. .env
# ---------------------------------------------------------------------------
Section "Environment file"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Ok "Created .env from .env.example"
} else {
    Ok ".env already exists (not overwritten)"
}

# ---------------------------------------------------------------------------
# 6. Migrate + seed
# ---------------------------------------------------------------------------
if (-not $SkipSeed) {
    Section "Migrations + seed"

    $env:FLASK_ENV = "dev"
    $env:FLASK_APP = "wsgi.py"

    & $venvPython -m flask db upgrade
    if ($LASTEXITCODE -ne 0) { Fail "flask db upgrade failed" }
    Ok "Migrations applied"

    & $venvPython -m flask seed-platform
    if ($LASTEXITCODE -ne 0) { Fail "flask seed-platform failed" }
    Ok "System roles seeded"

    & $venvPython -m flask seed-demo-tenant
    if ($LASTEXITCODE -ne 0) { Warn "seed-demo-tenant failed (may already exist)" }
    else { Ok "Demo tenant seeded" }
} else {
    Section "Migrations + seed (skipped via -SkipSeed)"
}

# ---------------------------------------------------------------------------
# 7. Next steps
# ---------------------------------------------------------------------------
Section "Done"

Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "  1. Activate the venv:"
Write-Host "       .\.venv\Scripts\Activate.ps1"
Write-Host "  2. Set the environment for the session:"
Write-Host "       `$env:FLASK_ENV = 'dev'"
Write-Host "       `$env:FLASK_APP = 'wsgi.py'"
Write-Host "  3. Run the app:"
Write-Host "       flask run --host 127.0.0.1 --port 8000 --debug"
Write-Host "  4. Open:"
Write-Host "       http://127.0.0.1:8000/auth/login?__tenant=demo"
Write-Host "       Login: admin / demo-password-1"
Write-Host ""
Write-Host "  Run tests:"
Write-Host "       `$env:FLASK_ENV = 'test'"
Write-Host "       `$env:TEST_DATABASE_URL = 'postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test'"
Write-Host "       pytest -q"
Write-Host ""