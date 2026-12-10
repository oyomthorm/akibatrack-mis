# [97a] Pass 2 scope revision - s40

Filed: 2026-11-13 session 40. Supersedes Pass 2 portion of
docs/debt/97a-scope-decision.md.

## Finding

The s34 scope doc assumed 4 dead trees (platform, integrations,
api, tasks) based on s31 zero-byte scan. Session 40 recon shows
that premise was wrong: 3 of the 4 are LIVE modules.

Tree          total / populated / zero-byte  external importers
app/platform    140 /    76   /     64         131 (blueprints)
app/api          35 /    17   /     18           2 (tests)
app/tasks        18 /    11   /      7          11 (tests)
app/integrations 43 /     7   /     36           1 (test)

Only app/integrations fits the "dead tree" description (84% zero-byte,
no blueprints, no populated-file imports from impl dirs).

## What was executed (session 40)

Deleted 36 zero-byte impl files across 7 integration subdirs
(africastalking, airtel_money, banks, email, mtn_momo, nira, s3).
Retained 7 populated interface files (parent __init__.py + 3
interface dirs bank_statements/id_verification/mobile_money each
with __init__.py + base.py). Commit a2cf016.

Guards: 0 populated files import from impl dirs (grep-verified);
test_integrations_importable.py 5/5 pass; check_docs 10/10.
Cert unchanged 2600/4/0.

## Re-scoped Pass 2 remainder

Live trees (platform, api, tasks) cannot be deleted wholesale.
Remaining work is per-file within them:
- 64 zero-byte files in app/platform (blueprints registered; verify each
  is unreferenced before delete)
- 18 zero-byte files in app/api (api_v1_bp registered; same)
- 7 zero-byte files in app/tasks (Celery-registered; same)
- ~41 K services in app/tenants/*/services/ (0-byte, deferred from s34)
- 2 email templates (statement.html, welcome.html) - pair with
  email_service.py K stub

Session 41 target: per-file verification matrix in live trees +
K services batch. Full suite not required (no live code path deleted).

