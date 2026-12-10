# sacco-mis-core

Extracted Flask-based core for Jamii Sacco MIS. Phase C (ADR-0061).

This package accumulates the shared runtime that every edition
of the monorepo depends on. Import from sacco_mis_core.<module>.

Monorepo app.<module> paths re-export for backward compat during
the extraction window. Do not add new code under the old paths.

## Status

- s134: scaffold + logging.py + signals.py extracted
- s135+: editions dispatcher, redis_client (after tenancy
  coupling inversion), then app/core/<tenancy, forms, models,
  ...> per ADR-0060 Path A

## Install (dev)

    pip install -e sacco-mis-core/
