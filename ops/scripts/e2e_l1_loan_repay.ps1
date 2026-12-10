$ErrorActionPreference = "Stop"
$base = "http://localhost:5000/portal/api"
$sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession

# 1. LOGIN (OTP flow) ---------------------------------------------------------
# Assumes OTP dev mode returns the code in a log file; if the app uses a fixed
# dev code (e.g. 111111), set $otp accordingly. Inspect your OtpService for
# the dev bypass code and adjust.
$otp = "111111"   # <-- ADJUST to your dev OTP value

$r = Invoke-RestMethod -Uri "$base/login" -Method Post -WebSession $sess `
    -ContentType "application/json" -Body (@{member_no="MBR-2026-000001"} | ConvertTo-Json)
if (-not $r.ok) { throw "login failed: $($r | ConvertTo-Json -Compress)" }
Write-Host "login ok"

$r = Invoke-RestMethod -Uri "$base/verify" -Method Post -WebSession $sess `
    -ContentType "application/json" -Body (@{code=$otp} | ConvertTo-Json)
if (-not $r.ok) { throw "verify failed: $($r | ConvertTo-Json -Compress)" }
Write-Host "verify ok as $($r.member.member_no)"

# 2. BASELINE — read loan 111 balances ---------------------------------------
$r = Invoke-RestMethod -Uri "$base/loans/111" -WebSession $sess
$balPBefore = [decimal]$r.loan.balance_principal
Write-Host "baseline loan 111 balance_principal = $balPBefore"
if ($balPBefore -lt 5000) { throw "baseline bal_p < 5000, cannot test 5k repayment" }

# 3. SUBMIT repayment request -----------------------------------------------
$idem = [guid]::NewGuid().ToString()
$body = @{ amount = 5000; idempotency_key = $idem } | ConvertTo-Json
$r = Invoke-RestMethod -Uri "$base/loans/111/repayments" -Method Post -WebSession $sess `
    -ContentType "application/json" -Body $body
Write-Host "submit: $($r | ConvertTo-Json -Compress)"
if (-not $r.ok -or $r.status -ne 'pending') { throw "submit did not return pending" }
$reqId = $r.request_id
if (-not $reqId) { throw "no request_id in submit response" }

# 4. MEMBER LIST — request should be pending ---------------------------------
$r = Invoke-RestMethod -Uri "$base/loans/requests" -WebSession $sess
$req = $r.requests | Where-Object { $_.id -eq $reqId }
if (-not $req -or $req.status -ne 'pending') { throw "member list did not show pending req" }
Write-Host "member list shows req $reqId pending"

# 5. TELLER QUEUE (X-Admin-Key + X-Tenant) -----------------------------------
$tellHeaders = @{ "X-Admin-Key" = "dev-teller"; "X-Tenant" = "demo-sacco" }
$r = Invoke-RestMethod -Uri "$base/teller/loan-repayment-requests" -Headers $tellHeaders
$inQueue = $r.requests | Where-Object { $_.id -eq $reqId }
if (-not $inQueue) { throw "teller queue did not show req $reqId" }
Write-Host "teller queue shows req $reqId amount=$($inQueue.amount) member=$($inQueue.member_no)"

# 6. APPROVE -----------------------------------------------------------------
$r = Invoke-RestMethod -Uri "$base/teller/loan-repayment-requests/$reqId/approve" `
    -Method Post -Headers $tellHeaders -ContentType "application/json" `
    -Body (@{reason="e2e_test"} | ConvertTo-Json)
Write-Host "approve: $($r | ConvertTo-Json -Compress)"
if (-not $r.ok -or $r.status -ne 'approved') { throw "approve failed" }
$txnId = $r.transaction_id
if (-not $txnId) { throw "approve did not return transaction_id" }

# 7. DB VERIFY — loan balance dropped by exactly 5000; one new txn exists -----
$q = @"
from app import create_app
from app.extensions import db
from app.core.tenancy.context import set_platform_admin
app = create_app(); ctx = app.app_context(); ctx.push()
set_platform_admin(True)
lo = db.session.execute(db.text('SELECT balance_principal FROM loans WHERE id=111')).scalar()
tx = db.session.execute(db.text('SELECT id, amount, kind, posted_by_user_id FROM loan_transactions WHERE id=:t'), {'t': $txnId}).fetchone()
rq = db.session.execute(db.text('SELECT status, resulting_transaction_id FROM loan_repayment_requests WHERE id=:r'), {'r': $reqId}).fetchone()
print(f'BAL_AFTER={lo}')
print(f'TXN={tx}')
print(f'REQ={rq}')
ctx.pop()
"@
$q | python -

# 8. ASSERTIONS ---------------------------------------------------------------
$after = Invoke-RestMethod -Uri "$base/loans/111" -WebSession $sess
$balPAfter = [decimal]$after.loan.balance_principal
Write-Host "loan 111 balance_principal after = $balPAfter (expected $($balPBefore - 5000))"
if ($balPAfter -ne ($balPBefore - 5000)) { throw "BALANCE MISMATCH: expected $($balPBefore - 5000), got $balPAfter" }

$r = Invoke-RestMethod -Uri "$base/loans/requests" -WebSession $sess
$reqAfter = $r.requests | Where-Object { $_.id -eq $reqId }
if ($reqAfter.status -ne 'approved') { throw "request not approved in list" }
if ($reqAfter.resulting_transaction_id -ne $txnId) { throw "req.resulting_transaction_id does not match approve's txn id" }

Write-Host "`n=== L1 E2E PASS ===" -ForegroundColor Green
Write-Host "  request_id           = $reqId"
Write-Host "  resulting txn id     = $txnId"
Write-Host "  balance_principal    = $balPBefore -> $balPAfter (-5000)"