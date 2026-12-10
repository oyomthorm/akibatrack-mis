# ADR-0039: Bank Account Schema and Integration Interfaces

- **Status:** Accepted (2026-11-05). Implemented across migrations
  `0026_bank_accounts`, `0027_backfill_bank_gl`, and the
  integration interfaces under `app/integrations/`.
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the
    journal the bank account posts to
  - ADR-0038 (tenant hierarchy and multi-country reserved
    columns) — the sibling reservation ADR
  - `docs/29_phase4_scope_amendments.md` §5.2, §5.3, §6 — the
    plan amendments this ADR formalises
  - `docs/27_lender_edition_note.md` — the "make cheap forward-
    looking decisions at the right time" discipline
  - `docs/phase3_state.md` §4 — the GL conventions the bank
    account follows

---

## Context

Every SACCO has at least one bank account. A SACCO with 5,000
members has three or four: a current account for operations, a
savings account for reserves, a fixed deposit for excess
liquidity, and sometimes a loan account for a wholesale facility.
Smaller SACCOs have one. Groups often have none, using a mobile
money wallet and a cash box instead.

Three features build on this:

1. **Bank account records.** A SACCO records its accounts, ties
   each to a GL account, and sees its bank balances on the
   balance sheet.

2. **Bank statement import.** The SACCO downloads a CSV from its
   bank's online portal and uploads it. The transactions become
   `bank_statement_lines` rows.

3. **Bank reconciliation.** The accountant matches the bank's
   lines to the SACCO's GL entries, resolves differences, and
   produces a reconciliation report.

The roadmap places all three in Phase 5.
`docs/29_phase4_scope_amendments.md` §4 confirms the placement
and extends Phase 5 by a week. §5.2 confirms that the *schema*
for feature 1 lands before Phase 4 Part 1.

This ADR makes three decisions:

1. **The `bank_accounts` schema.** What columns, what
   constraints, what RLS.

2. **The GL accounts the bank integration uses.** Which codes,
   seeded where, backfilled how.

3. **The integration interfaces.** Three ABCs that Phase 7's
   mobile-money work and Phase 5's statement import will
   implement.

The third is the least obvious and the most important.

### What Uganda's banking landscape offers

Ugandan banks do not offer open banking APIs. A SACCO cannot
"connect to the bank" the way a Western fintech does. What exists:

- **Corporate APIs** for enterprise clients (Stanbic, Centenary,
  DFCU). Negotiated per client, not available as a platform
  feature.
- **Aggregators** (Beyonic/MFS Africa, PesaLink). Payout-oriented
  or interbank; not statement-fetch oriented.
- **Statement download.** Every bank's web portal offers CSV or
  PDF export. This is the practical integration point.

The design works with statements, not with live API pulls. It
leaves the door open for a future API pull when a bank offers one
and a tenant negotiates access.

### Why interfaces now

The research (`docs/29_phase4_scope_amendments.md` §6) recommends
three abstract interfaces under `app/integrations/`. The
recommendation is deliberately modest: **interfaces, not a plugin
framework.**

The trap on one side is: build a plugin loader with one
implementation. Over-engineering. Cost: a week of framework code
that does not solve a real problem.

The trap on the other side is: implement each integration
directly, then refactor them into a shared interface when the
second one appears. Cost: a mechanical refactor across three
modules, performed under time pressure, at the moment when a
second provider is wanted.

The middle path is to write the interfaces now, without a
loader, without a registry, without configuration. When the
second implementation appears, the boundary is already there and
the loader can be added if it is ever worth it.

---

## Decision

### D1 — `bank_accounts` schema

Migration `0026_bank_accounts` creates:

| Column | Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGSERIAL` | NOT NULL | — | PK |
| `tenant_id` | `BIGINT` | NOT NULL | — | FK → `tenants.id` |
| `bank_name` | `VARCHAR(120)` | NOT NULL | — | "Stanbic", "Centenary" |
| `branch_name` | `VARCHAR(120)` | NULL | — | The specific branch |
| `account_name` | `VARCHAR(200)` | NOT NULL | — | The name on the account |
| `account_number` | `VARCHAR(40)` | NOT NULL | — | The bank's account number |
| `account_type` | `VARCHAR(20)` | NOT NULL | — | See D3 |
| `currency` | `VARCHAR(3)` | NOT NULL | `'UGX'` | |
| `gl_account_id` | `BIGINT` | NOT NULL | — | FK → `gl_accounts.id` |
| `opening_balance` | `NUMERIC(18, 2)` | NOT NULL | `0` | |
| `opening_balance_date` | `DATE` | NULL | — | |
| `current_balance` | `NUMERIC(18, 2)` | NOT NULL | `0` | See D2 |
| `current_balance_date` | `DATE` | NULL | — | |
| `active` | `BOOLEAN` | NOT NULL | `true` | |
| `notes` | `TEXT` | NULL | — | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | NOT NULL | `now()` | |

Constraints:

- `UNIQUE (tenant_id, bank_name, account_number)` — a SACCO
  cannot record the same bank account twice.
- `CHECK (account_type IN ('current', 'savings', 'fixed_deposit', 'loan', 'momo'))`
- `CHECK (opening_balance >= 0)`

Indexes:

- `ix_bank_accounts_tenant` on `tenant_id`
- `ix_bank_accounts_tenant_active` on `(tenant_id, active)`
- `ix_bank_accounts_gl` on `gl_account_id`

RLS: strict. Added to `TENANT_TABLES` in `app/conftest.py`.

### D2 — `current_balance` is derived, not authoritative

`bank_accounts.current_balance` is a cache. Its authoritative
source is the sum of `journal_lines` posted to the linked
`gl_account_id`.

The cache is updated:

- On bank statement reconciliation (Phase 5), from the last
  statement line's `balance_after`.
- On manual adjustment by an accountant.

The cache is not updated on every transaction that posts to the
linked GL account. Posting to `1010 Bank - Main` does not
automatically refresh `bank_accounts.current_balance`.

**Why a cache at all?** The balance sheet and the consolidated
cash dashboard read `current_balance` frequently. Computing it
from `journal_lines` on every read is possible (a single indexed
aggregate) but wasteful for a value that changes once a month.
The cache is a performance choice, not a correctness one.

**Why is the cache authoritative in practice?** Because the
reconciliation process (Phase 5) verifies it against the GL and
flags any drift. Until reconciliation runs, the cache is
informational; after reconciliation runs, it is trusted.

**The invariant:** `current_balance == opening_balance +
sum(journal_lines on gl_account_id)`, to the cent. Reconciliation
asserts this. A drift is a bug, not a state.

### D3 — `account_type` includes `momo` as a virtual bank account

The five values:

| Value | Meaning |
|---|---|
| `current` | Operational account |
| `savings` | Reserve account |
| `fixed_deposit` | Term deposit |
| `loan` | Wholesale borrowing facility |
| `momo` | Mobile money wallet, treated as a bank account |

The `momo` value is the interesting one. The research
(`docs/29_phase4_scope_amendments.md` §3.3, and its source
material on MoMo reconciliation) recommends treating a mobile
money wallet as a virtual bank account. It has an account
number (the till number), a balance, a statement (the MoMo
portal's export), and it reconciles like a bank account.

Doing this in the schema now, before Phase 7's MoMo work, means
Phase 7 implements the reconciliation against an existing shape.
Without it, Phase 7 invents a parallel structure and the
consolidated cash position has to merge two views.

The `momo` account type has one difference from a real bank
account: its `bank_name` is `'MTN'` or `'Airtel'` rather than a
licensed bank. This is a cosmetic convention, not a schema
change.

### D4 — The GL codes the bank integration uses

Three GL codes are in play:

| Code | Name | Type | Status |
|---|---|---|---|
| `1010` | Bank - Main | asset | Already in `DEFAULT_GL_ACCOUNTS` (Phase 0) |
| `1050` | Bank - In Transit | asset | Added by `0027_backfill_bank_gl` |
| `5051` | Bank Charges | expense | Added by `0027_backfill_bank_gl` |

**On the code for Bank Charges.** The bank-integration research
proposed `5050`. `5050` is already taken by `5050 Cash Short`
from Phase 3 (ADR-0027). The bank charges account is therefore
**`5051`**. This is a deliberate deviation from the research,
recorded here so the deviation is not mistaken for an oversight.

The account names are unchanged:

- `1050 Bank - In Transit` — used when a cheque is deposited but
  the bank has not cleared it. A reconciling item.
- `5051 Bank Charges` — used when a bank fee appears on the
  statement before the SACCO has recorded it. A recurring item.

Both are seeded in `DEFAULT_GL_ACCOUNTS` after this migration.
`DEFAULT_GL_ACCOUNTS` grows from 21 entries to 23.

### D5 — `0027_backfill_bank_gl` follows the `0021` pattern

The migration adds the two new GL codes for existing tenants:

```python
op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
try:
    op.execute(
        "INSERT INTO gl_accounts (tenant_id, code, name, type) "
        "SELECT t.id, '1050', 'Bank - In Transit', 'asset' "
        "FROM tenants t "
        "WHERE NOT EXISTS ("
        "  SELECT 1 FROM gl_accounts g "
        "  WHERE g.tenant_id = t.id AND g.code = '1050'"
        ")"
    )
    op.execute(
        "INSERT INTO gl_accounts (tenant_id, code, name, type) "
        "SELECT t.id, '5051', 'Bank Charges', 'expense' "
        "FROM tenants t "
        "WHERE NOT EXISTS ("
        "  SELECT 1 FROM gl_accounts g "
        "  WHERE g.tenant_id = t.id AND g.code = '5051'"
        ")"
    )
finally:
    op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")
```

The disable-RLS-then-re-enable pattern is from
0021_cash_gl_accounts (ADR-0027 §"Implementation snapshot").
See also docs/phase3_state.md §4.2.

The migration is not reversible in the naive sense. Its
downgrade() raises NotImplementedError — deleting the two
accounts would delete rows a tenant may have started using. The
manual reversal is documented in the exception message: delete
gl_accounts rows where code IN ('1050', '5051') and
tenant_id = <id>, after verifying no journal_lines reference
them.

This matches the pattern 0027_backfill_bank_gl used in the
earlier session (before the rollback), and the rationale is the
same: a data backfill that could be in use is not safely
reversible.

### D6 — Three integration interfaces

Three ABCs under app/integrations/:

```python
# app/integrations/mobile_money/base.py
class MobileMoneyProvider(ABC):
    @abstractmethod
    def initiate_payment(self, *, phone: str, amount: Decimal,
                         reference: str) -> "PaymentRequest": ...

    @abstractmethod
    def handle_callback(self, payload: dict) -> "CallbackResult": ...

    @abstractmethod
    def check_status(self, reference: str) -> "PaymentStatus": ...
```

```python
# app/integrations/id_verification/base.py
class IDVerifier(ABC):
    @abstractmethod
    def verify(self, *, id_type: str, id_value: str,
               full_name: str | None = None) -> "VerificationResult": ...
```

```python
# app/integrations/bank_statements/base.py
class BankStatementImporter(ABC):
    @abstractmethod
    def parse(self, *, file_bytes: bytes,
              filename: str) -> list["StatementLine"]: ...

    @abstractmethod
    def detect_columns(self, *, header: list[str]) -> dict[str, int]: ...
```

Each interface declares the shape of its inputs and outputs. The
return types (PaymentRequest, CallbackResult, etc.) are
simple dataclasses, also defined in the interface module.

No implementation is provided. Phase 4 does not add MTN MoMo,
does not add NIRA, does not add a bank CSV parser. The interfaces
exist so that Phase 7 and Phase 5 have a target to build
against.

### D7 — No plugin loader, no registry, no configuration

The interfaces are not loaded from configuration. There is no
INTEGRATIONS_ENABLED setting, no importlib machinery, no
service-discovery pattern.

When Phase 7 adds MTN MoMo, it does so by writing a class that
implements MobileMoneyProvider and referencing it from the
payment service that needs it. When Phase 7 adds Airtel, it adds
a second class and the payment service picks between them by a
tenant setting or a route parameter.

The choice is explicit and local. If the number of providers
grows to where the choice needs to be dynamic (five mobile money
providers across four countries), a follow-up ADR introduces a
registry. Today, three interfaces and zero implementations do not
need one.

### D8 — BankStatementImporter supports both file and API sources

The interface takes file_bytes and filename today. A future
API-based statement source (a bank that offers a statement API)
implements the same interface, with parse reading from the API
response instead of a file.

The interface is not clairvoyant — it does not have a fetch
method. A future API pull is a different interface, added
alongside, not a change to this one. The bank_statement_lines
table is where both converge; the shape of the data is the same
whether it came from a CSV or an API response.

---

## Consequences

### Positive

- The bank account schema is real before Phase 4 Part 1. A SACCO can record its bank accounts. The balance sheet's cash line is meaningful from the moment Phase 4 ships.

- The GL code collision is caught now. 5050 Bank Charges from the research would have collided with 5050 Cash Short from Phase 3 the moment 0028_loan_products tried to use both. Catching it in a plan document costs a line; catching it after Phase 4 ships costs a migration and a customer conversation.

- Phase 7 has an interface to build against. The mobile money work does not start by inventing its own shape; it implements an interface that already exists.

- Phase 5 has an interface for the CSV parser. A bank-specific parser is an implementation, not a design exercise.

- The pattern is consistent with the lender-edition note. The interface-first approach is the same discipline as the reserved tenancy columns: make cheap forward-looking decisions at the right time.

### Negative

- Three abstract interfaces with no implementations. A reader sees MobileMoneyProvider and asks "where is the MTN implementation?" Mitigation: each interface module has a docstring naming the phase that implements it (Phase 5 for bank statements, Phase 7 for mobile money, Phase 8 for ID verification).

- An unused table. bank_accounts exists after Phase 4 Part 1, but nothing creates rows until Phase 5. Mitigation: Phase 5 Part 2 adds the service and UI; the delay is a phase, not a year.

- A migration with a refusing downgrade. 0027 raises on downgrade(). Mitigation: the exception message names the manual reversal; the pattern matches 0021. A reader who tries flask db downgrade will see why.

- 5051 diverges from the research. A reader who read the research before reading this ADR will expect 5050. Mitigation: D4 explains the deviation. The ADR is the source of truth.

### Neutral

- current_balance is a cache. It agrees with the GL after reconciliation, drifts between reconciliations, and is informational until then. The reconciliation report names the drift explicitly.

- momo is a virtual bank account. MoMo flows reconcile like bank accounts, not like a separate subsystem. Phase 7 implements against this.

- The interfaces are dataclasses, not protocols. A protocol would allow duck typing. An ABC forces the implementer to declare the inheritance explicitly, which is a small documentation benefit for the cost of importing the base class. The ABC is the choice; a protocol is a trivial refactor if a future contributor prefers it.

---

## Alternatives rejected

### A — A plugin loader with one implementation

Build a registry, an activation mechanism, and a configuration
key now, then implement MTN MoMo against it.

Rejected. A framework for one implementation is
over-engineering. The interfaces are the useful boundary; the
loader is ceremony until there is a second implementation.

### B — No interfaces; direct implementations later

Skip the interfaces; when Phase 7 adds MTN MoMo, write it
directly into the payment service.

Rejected. The refactor when Airtel arrives is mechanical but
happens under time pressure. Three interfaces are twenty minutes
of work now; the refactor is a day, later, at a worse moment.

### C — A single integrations interface

One ABC that covers payments, verification, and statement import
with method-level dispatch.

Rejected. The three concerns share nothing. A provider of
mobile money payments is not a provider of ID verification. One
interface would force every implementer to stub the methods it
does not provide, which is the anti-pattern the ABC is meant to
prevent.

### D — 5050 Bank Charges (the research's number)

Follow the research literally.

Rejected. 5050 is taken by 5050 Cash Short. Two accounts
cannot share a code within a tenant (UNIQUE (tenant_id, code)
on gl_accounts). The number is 5051.

### E — Renumber 5050 Cash Short to 5060

Make the collision go away by moving the Phase 3 account.

Rejected. That would require a data migration on every
existing tenant's gl_accounts row and a re-pointing of every
journal_lines row that references the old 5050. The
journal_lines are immutable (ADR-0028 §D4). Re-pointing them
is a violation of the audit chain. The bank charges account
renumbers instead.

### F — current_balance as a GENERATED ALWAYS AS column

Postgres supports generated columns. Compute the balance from
the GL on every read.

Rejected. A generated column cannot read other tables.
current_balance is derived from journal_lines, which is a
different table. A generated column is not possible. A trigger
would work, but a trigger that fires on every journal_lines
insert is a hot-path cost that the cache avoids.

### G — Skip momo as a bank account type

Treat MoMo as a separate concept; leave the account type list to
current / savings / fixed_deposit / loan.

Rejected. MoMo reconciles like a bank account; forcing Phase
7 to invent a parallel subsystem is the wrong shape. The
consolidated cash position on the balance sheet includes cash
box, MoMo, and bank accounts. The data model should reflect this.

### H — A bank_statement_importers table for parsing rules

Store per-bank CSV mappings in the database, so that a new bank
format is a row, not a code change.

Considered. Attractive for the "many banks, one platform"
scenario. The downside: the mapping is a schema, and schema-as-
data requires a validation layer and a preview UI. For Phase 5,
the first three banks are known; the mapping lives in code. A
future ADR can move it to the database if the number of banks
makes code-per-bank unwieldy.

Rejected for Phase 4. The interfaces are ready; the storage
decision is Phase 5's.

---

## Implementation snapshot

Files created or modified by the three migrations and the
interfaces:

| File | Role |
|---|---|
| migrations/versions/0026_bank_accounts.py | Creates bank_accounts; strict RLS |
| migrations/versions/0027_backfill_bank_gl.py | Adds 1050 and 5051 to DEFAULT_GL_ACCOUNTS; backfills existing tenants |
| app/core/tenancy/provisioning.py | DEFAULT_GL_ACCOUNTS grows to 23 entries |
| app/platform/tenants/models.py | No change; bank_accounts belongs to a future module |
| app/tenants/accounting/models.py | BankAccount model added (schema only; service in Phase 5) |
| app/integrations/__init__.py | New package |
| app/integrations/mobile_money/__init__.py | New |
| app/integrations/mobile_money/base.py | MobileMoneyProvider ABC |
| app/integrations/id_verification/__init__.py | New |
| app/integrations/id_verification/base.py | IDVerifier ABC |
| app/integrations/bank_statements/__init__.py | New |
| app/integrations/bank_statements/base.py | BankStatementImporter ABC |
| app/conftest.py | bank_accounts added to TENANT_TABLES and _WIPE_ORDER |
| docs/06_data_model.md | bank_accounts documented |
| ops/scripts/check_docs.py | If it checks GL count, updated to expect 23 |
| tests/architecture/test_schema_matches_migrations.py | Already covers drift; no new test |

**Where the `BankAccount` model lives.** It is a tenant-scoped
model tied to the GL. It belongs in `app/tenants/accounting/`
alongside `GLAccount`, not in a new banking module. Phase 5
adds services and routes to the accounting module; the model
arrives with the schema.

### The three interfaces, in full

`app/integrations/mobile_money/base.py`:

```python
"""Mobile money provider interface.

Implementations land in Phase 7 (MTN MoMo, Airtel Money).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class PaymentRequest:
    reference: str
    provider_reference: str
    status: str        # "pending" | "accepted" | "rejected"

@dataclass(frozen=True)
class CallbackResult:
    reference: str
    status: str        # "succeeded" | "failed" | "pending"
    amount: Decimal | None = None

@dataclass(frozen=True)
class PaymentStatus:
    reference: str
    status: str        # "pending" | "succeeded" | "failed"
    amount: Decimal | None = None

class MobileMoneyProvider(ABC):
    @abstractmethod
    def initiate_payment(
        self, *, phone: str, amount: Decimal, reference: str,
    ) -> PaymentRequest: ...

    @abstractmethod
    def handle_callback(self, payload: dict) -> CallbackResult: ...

    @abstractmethod
    def check_status(self, reference: str) -> PaymentStatus: ...
```

`app/integrations/id_verification/base.py`:

```python
"""ID verification interface.

Implementations land in Phase 8 (NIRA production call).
The Phase 2 stub is not an implementation of this interface;
it is a placeholder in the members module.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

@dataclass(frozen=True)
class VerificationResult:
    verified: bool
    status: str        # "verified" | "failed" | "unavailable"
    reason: str | None = None
    name_matched: str | None = None

class IDVerifier(ABC):
    @abstractmethod
    def verify(
        self, *, id_type: str, id_value: str,
        full_name: str | None = None,
    ) -> VerificationResult: ...
```

`app/integrations/bank_statements/base.py`:

```python
"""Bank statement import interface.

Implementations land in Phase 5, one per bank CSV format.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

@dataclass(frozen=True)
class StatementLine:
    statement_date: date
    value_date: date | None
    description: str
    reference: str | None
    debit: Decimal
    credit: Decimal
    balance_after: Decimal | None

class BankStatementImporter(ABC):
    @abstractmethod
    def parse(
        self, *, file_bytes: bytes, filename: str,
    ) -> list[StatementLine]: ...

    @abstractmethod
    def detect_columns(self, *, header: list[str]) -> dict[str, int]:
        """Return a mapping from our field names to column indices.

        Recognised keys: statement_date, value_date, description,
        reference, debit, credit, balance_after.
        """
```

### The RLS policy, in full

For bank_accounts, strict:

```sql
ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE bank_accounts FORCE ROW LEVEL SECURITY;

CREATE POLICY bank_accounts_tenant_isolation ON bank_accounts
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(
      current_setting('app.current_tenant', true), ''
    )::bigint
  )
  WITH CHECK (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(
      current_setting('app.current_tenant', true), ''
    )::bigint
  );
```

No null-tenant branch. bank_accounts rows always belong to a
tenant.

---

## Revisit criteria

This decision should be revisited if:

- A bank offers a statement API. The BankStatementImporter interface accommodates an API source as a distinct implementation. No schema change.

- The number of bank formats grows beyond what code-per-bank can absorb. Move the mapping to a bank_statement_importers table. A follow-up ADR.

- MoMo reconciliation proves to need different columns than a bank account. The account_type = 'momo' value would be extended, or a separate table introduced. The current design expects the former.

- The reconciliation's current_balance cache drifts more than expected. A trigger that fires on journal_lines inserts would keep it current. Not needed at Phase 4 volumes.

- A second country is targeted. The bank account's currency column is already there; the country-specific parser is a new implementation of BankStatementImporter.

- 5051 Bank Charges is contested. If a tenant's by-laws specify a different code, a per-tenant remap is a settings change, not a schema change.

None of these is on the roadmap.

---

## References

- docs/29_phase4_scope_amendments.md §5.2, §5.3, §6 — the plan amendments this ADR formalises

- docs/27_lender_edition_note.md — the "cheap reservation" discipline

- ADR-0002 — multi-tenancy via shared DB and RLS

- ADR-0027 — cash session variance (the 0021_cash_gl_accounts disable-RLS pattern)

- ADR-0028 — GL posting timing and schema placement (the journal bank_accounts posts to)

- ADR-0038 — tenant hierarchy and multi-country reserved columns (the sibling reservation ADR)

- ADR-0037 — the loan GL posting map (which uses 5050 for a different purpose; both ADRs document the collision)

- docs/06_data_model.md — the schema reference

- docs/phase3_state.md §4 — the GL conventions

- app/core/tenancy/provisioning.py — DEFAULT_GL_ACCOUNTS

- Uganda's banking landscape (external reference, no formal citation)
