# akibatrack-mis -- edition fork of sacco_mis@e121bd3

## Origin

Forked from D:\Dev_Apps\sacco_mis at commit e121bd3 on 2026-12-10.
The monorepo at e121bd3 is frozen as a reference; this repo is an
independent system going forward.

## Edition

Group (Akiba)

## Sibling forks

- jamii-mis       SACCO edition
- akibatrack-mis  Group edition
- kopesha-mis     Moneylender edition

## Shared dependency

sacco_mis_core is the shared runtime package. Currently installed
from a local sacco-mis-core folder during development. Future work:
publish as a versioned pip package or git-URL dependency.

## First steps in this repo

1. Create the GitHub repo with this name and push origin main
2. Create a local .venv; pip install -r requirements/dev.txt;
   then pip install -e sacco-mis-core/
3. Verify collection: python -m pytest -q --collect-only tests/
4. Trim edition-specific modules (remove other editions code)
5. Run full pytest and update .pytest_certified_summary.txt
