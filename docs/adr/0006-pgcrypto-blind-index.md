# ADR-0006: pgcrypto + Blind Index for Field-Level Encryption



- **Status:** Accepted, wired in Phase 0; first applied to member PII in Phase 2

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Security Lead

- **Related:** ADR-0002 (multi-tenancy), docs/08_security.md



---



## Context



Uganda's Data Protection and Privacy Act, 2019 (DPA 2019) requires

personal data to be protected by appropriate technical measures. For a

platform handling NINs, phone numbers, ID scans, and financial data for

thousands of members across many SACCOs, "appropriate" means **more

than just disk encryption**.



Three classes of data need careful treatment:



1. **Direct identifiers** — NIN, phone, physical address, ID scans.

2. **Financial records** — balances, transactions, loan history.

3. **Operational metadata** — timestamps, audit trails, session logs.



Categories 2 and 3 are already protected by:



- TLS in transit.

- Encrypted EBS volumes at rest.

- Postgres access controls and RLS (ADR-0002).

- Hash-chained audit logging.



Category 1 is different: a leak of the raw values is directly harmful to

the member, and legal sanctions apply even if the leak comes from a

compromised application server, a rogue admin, or a stolen backup.



Consider a naive design where `members.nin` is stored as plaintext:



```sql

CREATE TABLE members (

&#x20; nin VARCHAR(14)

);

```



If an attacker obtains:



- A database dump (stolen backup, SQL injection, rogue DBA), or

- A leaked Postgres connection string, or

- Access to an EBS snapshot,



...they can read every member's NIN in the clear. Disk encryption does

not help once the attacker has the volume mounted or the raw rows.



We need encryption **inside** the database, at the column level, with

keys the attacker cannot obtain even if they have the ciphertext rows.



---



## Decision



Encrypt sensitive PII columns **inside Postgres** using **pgcrypto**,

with a **blind index** for equality lookups.



### Column-level encryption



Sensitive fields are stored as `BYTEA` (ciphertext) using pgcrypto:



```sql

-- Encryption (at insert time):

pgp_sym_encrypt('CM1234567ABCD', current_setting('app.enc_key'));



-- Decryption (at read time, only for authorized contexts):

pgp_sym_decrypt(nin_enc, current_setting('app.enc_key'));

```



The encryption key is provided to the connection as a session setting

`app.enc_key`, sourced from Vault / AWS Secrets Manager (see

`app/core/security/secrets.py`). The key never appears in the SQL text

or in application logs.



### Blind index



Encrypted columns cannot be searched efficiently. To allow lookups

without decrypting, we also store a **blind index**:



- `nin_enc BYTEA` — the encrypted value.

- `nin_hash CHAR(64)` — `HMAC-SHA256(normalized_value, tenant_key)`.



The blind index uses a **per-tenant derived key** so the same NIN

produces different hashes for different tenants. Cross-tenant joins on

the index are impossible by construction.



Uniqueness is enforced on the pair `(tenant_id, nin_hash)`, not on the

ciphertext.



### Where this is implemented



In code:



- `app/core/security/crypto.py` — helpers:

&#x20; - `blind_index(value, tenant_id) -> str`

&#x20; - `encrypt_sql(value) -> SQL expression` (uses `pgp_sym_encrypt`)

&#x20; - `decrypt_sql(column) -> SQL expression` (uses `pgp_sym_decrypt`)

- `app/core/security/secrets.py` — loads `ENCRYPTION_KEY` into

&#x20; `app.config`.



In migrations:



- Sensitive columns are declared as `BYTEA` and `CHAR(64)`.

- Uniqueness constraints use the blind index.



In models:



- NIN and phone fields on `Member` (Phase 2) will be

&#x20; `nin_enc`, `nin_hash`, `phone_enc`, `phone_hash`.



### Key derivation



- Master key `ENCRYPTION_KEY` from Vault / AWS SM (dev: `.env`).

- Per-tenant key: `HMAC-SHA256(master_key, tenant_id)`.

- Blind index: `HMAC-SHA256(per_tenant_key, normalized_value)`.



The per-tenant derivation means two tenants cannot be correlated by

matching hashes — even if they share members or receive data from the

same source.



### Normalization before hashing



The blind index hashes a **normalized** form of the value:



- NIN: uppercase, strip whitespace.

- Phone: `+2567XXXXXXXX` (canonical form via

&#x20; `app/core/utils/validators.py:normalize_phone`).



Without normalization, `"CM123..."` and `"cm123..."` would produce

different hashes and break lookups.



---



## Why this combination



### Why column-level and not just disk-level



- Disk encryption (EBS, RDS) protects against **stolen physical media**.

- Column encryption protects against **stolen database dumps, SQL

&#x20; injection that returns rows, rogue DBAs, and backup leaks**.

- Both are needed; they cover different threats.



### Why pgcrypto and not application-side encryption



| Aspect | pgcrypto | App-side (e.g. Python `cryptography`) |

|---|---|---|

| Key leaves DB | No — the key arrives at query time but the ciphertext never leaves | Yes — plaintext and key both live in the app process |

| Access controlled by | Postgres role + policy | App's own code |

| Query power (SQL) | `pgp_sym_decrypt` can be used in views, reports | Not directly |

| Performance | Slightly slower per row | Similar |

| Debugging | Harder (need key to read) | Same |



We chose pgcrypto because:



- The **key never appears in application logs or traces**.

- Postgres access controls remain meaningful for the ciphertext — a

&#x20; rogue app instance cannot decrypt without the key.

- Reports and views can decrypt for authorized users via SQL, without

&#x20; the app needing to hold plaintext.



### Why a blind index and not a "searchable encryption" scheme



Searchable encryption (order-preserving, deterministic encryption) has

known weaknesses:



- Deterministic encryption leaks equality patterns across the whole

&#x20; table (identical plaintexts have identical ciphertexts).

- Order-preserving encryption leaks order, which is often enough to

&#x20; recover data.

- Both are considered risky in modern security guidance.



The **blind index** approach:



- Uses a keyed hash (HMAC) with a per-tenant key.

- Equal plaintexts produce equal hashes **within** a tenant — which is

&#x20; exactly what lookup needs.

- Across tenants, the same plaintext produces different hashes —

&#x20; correlating members between SACCOs is not possible.

- The hash reveals **nothing** about the plaintext beyond "these two

&#x20; rows match", which is the intended information.



The trade-off: the blind index cannot support range queries

(`WHERE nin > 'CM...'`) or fuzzy search. Those use cases do not exist

for NIN or phone number, so we accept the limitation.



---



## Consequences



### Positive



- **PII is safe in a database dump.** A stolen `.sql` file contains

&#x20; only ciphertext and hashes — useless without the master key.

- **Lookups remain fast.** `WHERE tenant_id = ? AND nin_hash = ?`

&#x20; uses a normal B-tree index; decryption is not required to find a row.

- **Cross-tenant correlation is impossible.** The per-tenant key

&#x20; derivation ensures hashes differ across tenants for the same input.

- **Regulatory compliance.** Matches DPA 2019 "appropriate technical

&#x20; measures" guidance.

- **Same mechanism for all PII.** NIN, phone, ID scan metadata — one

&#x20; pattern, one helper.



### Negative



- **Range queries impossible.** Cannot index or order by the encrypted

&#x20; value. Accepted: not needed for identifiers.

- **Key rotation is expensive.** Changing `ENCRYPTION_KEY` requires

&#x20; decrypting and re-encrypting every row. Planned for Phase 9 with a

&#x20; background job and a dual-key window.

- **Debugging is harder.** `SELECT nin FROM members` returns binary.

&#x20; Developers must use `decrypt_sql` in queries or a helper script.

- **Slightly more storage.** `BYTEA` ciphertext is larger than plain

&#x20; `VARCHAR` (base64 overhead if using `pgp_sym_encrypt` text mode).

&#x20; Accepted.

- **Backups must still be protected.** The encrypted data is useless

&#x20; without the key, but the key itself must never be in the backup. KMS

&#x20; / Vault custody is mandatory.



### Neutral



- **The blind index is deterministic within a tenant.** That is by

&#x20; design for lookups. It reveals that two rows share an NIN — within

&#x20; a single tenant, that is a data-integrity property, not a leak.



---



## Alternatives rejected



### Alternative A — Application-side encryption with Python `cryptography`



Rejected because the key would live in the app process. Any code path

that leaks memory, logs a variable by accident, or exposes a debugger

could reveal plaintext or the key.



### Alternative B — Deterministic AES on the full value



Deterministic encryption (same plaintext → same ciphertext globally)

leaks equality across tenants. Rejected.



### Alternative C — Hash-only storage



Store only `HMAC(value)`. That allows lookups but not retrieval — we

would lose the ability to display the NIN to authorized users (KYC

review, regulatory request). Rejected.



### Alternative D — Separate PII service with its own database



Overkill at our scale, and it introduces a distributed transaction

problem for onboarding. The pgcrypto pattern keeps everything in one

database while still protecting the PII.



### Alternative E — External tokenization (e.g. Vault Transform)



Vault's Transform secrets engine can tokenize PII with format

preservation. Attractive for very large deployments, but adds an

external dependency and another failure mode. Deferred; pgcrypto is

sufficient for MVP and Phase 1.



---



## Implementation status (Phase 0)



- ✅ `app/core/security/crypto.py` — `blind_index()` works; tests pass.

- ✅ `app/core/security/secrets.py` — loads `ENCRYPTION_KEY`.

- ✅ `app/config.py` — `ENCRYPTION_KEY` set from env.

- ✅ `migrations` — `pgcrypto` extension enabled on both databases.

- ⏳ First real use is in Phase 2 (`members.nin_enc`, `members.phone_enc`).



Test coverage in Phase 0:



- `tests/security/test_field_encryption.py`:

&#x20; - blind index deterministic within a tenant

&#x20; - blind index differs across tenants



To be added in Phase 2:



- round-trip: encrypt → store → read → decrypt

- uniqueness enforced on `(tenant_id, nin_hash)`

- queries by NIN find rows without decrypting



---



## Key management summary



| Stage | Key |

|---|---|

| Master | `ENCRYPTION_KEY` from Vault / AWS Secrets Manager |

| Per-tenant | `HMAC-SHA256(master_key, tenant_id)` |

| Blind index | `HMAC-SHA256(per_tenant_key, normalized_value)` |

| Session key | Set on each Postgres connection via `SET app.enc_key` |

| Rotation | Phase 9 — dual-key window with background re-encryption |

| Custody | Vault / AWS KMS; never in git, never in backups |



Every connection issues `SET app.enc_key = '...'` at checkout (via

SQLAlchemy's `connect` event in production). The value comes from the

secrets loader, not from `.env` in production.



---



## Revisit criteria



This decision should be revisited if:



- A regulatory requirement forces key custody to move outside the DB

&#x20; (e.g. HSM-backed Vault Transform).

- Full-text or range search over encrypted PII becomes necessary.

- Key rotation becomes frequent enough that in-place re-encryption is

&#x20; too costly — likely triggers a move to tokenization.

- We onboard tenants in jurisdictions with conflicting data residency

&#x20; requirements.



---



## References



- ADR-0002 — Multi-tenancy via shared DB + RLS

- `docs/07_multi_tenancy.md`

- `docs/19_implementation_document.md`

- `app/core/security/crypto.py`

- `app/core/security/secrets.py`

- `app/core/utils/validators.py` — `normalize_phone`

- PostgreSQL docs: pgcrypto

- Uganda Data Protection and Privacy Act, 2019

- NIST SP 800-38, FIPS 197 (context)

- OWASP Cryptographic Storage Cheat Sheet

