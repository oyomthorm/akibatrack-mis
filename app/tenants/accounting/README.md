# Tenants — Accounting

General ledger, journal entries, financial statements, bank reconciliation,
fixed assets.

## Status
Phase 0 scaffold. Full module ships in Phase 5.

## Models
- `GLAccount` — chart of accounts

## Services
(scheduled for Phase 5)
- GLService, JournalService, TrialBalanceService,
  FinancialStatementService, BankReconciliationService, FixedAssetService

## Routes
- `GET /accounting/` — placeholder index

## Events
- Emits: `gl.posted`
- Consumes: `savings.deposited`, `savings.withdrawn`, `loan.disbursed`,
  `loan.repaid`