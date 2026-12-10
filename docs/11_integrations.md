# Integrations

**Status:** Pointer stub. Authoritative content lives in code + ADRs.

This file is intentionally minimal. Provider integrations evolve
constantly and the source of truth should be the code that runs.

## What exists today

| Integration | Status | Source |
|---|---|---|
| SMS (Africa's Talking) | Shipped Phase 7 (v0.16.0) | `app/tenants/notifications/services/africastalking_adapter.py`; design in `docs/adr/0049-sms-delivery-pipeline.md` |
| Mobile money (MTN MoMo, Airtel) | ABC only, deferred to post-GA (roadmap v1.1) | `app/integrations/mobile_money/base.py` |
| ID verification (NIRA) | ABC only, deferred to v1.2 (roadmap) | `app/integrations/id_verification/base.py` |
| Bank statements (CSV) | Shipped Phase 5 Part 2 (v0.15.3) | `app/tenants/bank/services/importer_service.py`; design in `docs/adr/0042-bank-reconciliation-workflow.md` |

## Adding a new integration

1. Define the ABC in `app/integrations/<name>/base.py` (interface only; no network).
2. Add the concrete adapter in `<module>/services/<name>_adapter.py`.
3. Add tests with the adapter mocked (never network-bound in unit tests).
4. If the integration posts to the ledger, gate it behind a feature flag
   (`app/tenants/features/registry.py`).
5. Document the design in a new ADR if the integration introduces a
   new failure mode or money movement.

## Out of scope here

- **Configuration:** environment variables and defaults live in `app/config.py`.
- **Retry policy:** Celery task retries live in `app/tasks/notification_tasks.py` (Phase 7).
- **Rate limits:** `app/core/security/limiter.py`.

## See also

- `docs/adr/0042-bank-reconciliation-workflow.md` (bank statement import)
- `docs/adr/0048-celery-task-infrastructure.md` (task dispatch)
- `docs/adr/0049-sms-delivery-pipeline.md` (SMS outbox + retry + quota)
- `app/api/v1/README.md` — partner-facing API surface (Phase 8)