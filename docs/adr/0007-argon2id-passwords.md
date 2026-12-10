# ADR-0007: Argon2id for Password Hashing



- **Status:** Accepted, implemented in Phase 0

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Security Lead

- **Related:** ADR-0008 (server-side sessions), ADR-0012 (SET LOCAL — unrelated but same era)



---



## Context



Every tenant has at least one admin user, and larger SACCOs will have

tens to hundreds of staff accounts (managers, accountants, tellers,

loan officers, auditors). Passwords are the primary authentication

factor for web access; TOTP 2FA is required for privileged roles but is

the second factor, not a replacement.



We need a password-hashing algorithm that:



1. Is designed for the GPU-rich, memory-cheap adversary of 2025+.

2. Resists offline brute-force attacks on stolen hashes.

3. Allows the computational cost to be tuned up over time without

&#x20;  breaking existing hashes.

4. Has a mature, well-maintained Python implementation.

5. Is not a "clever" or non-standard choice that a security reviewer

&#x20;  would question.



Options considered:



| Algorithm | Year | Memory-hard | Status (2025) | Python library |

|---|---|---|---|---|

| MD5 | 1992 | No | Broken | hashlib |

| SHA-1 | 1995 | No | Broken | hashlib |

| SHA-256 (single round) | 2001 | No | Too fast | hashlib |

| PBKDF2-HMAC-SHA256 | 2000 | No | Acceptable (NIST) | hashlib |

| bcrypt | 1999 | Partially | Widely used, capped at 72 bytes, cost is CPU-only | bcrypt |

| scrypt | 2009 | Yes | Solid, more complex | hashlib |

| Argon2d / Argon2i / Argon2id | 2015 | Yes | Winner of Password Hashing Competition; recommended by OWASP | argon2-cffi |



## Decision



Use **Argon2id** with the `argon2-cffi` library, configured as:



| Parameter | Value | Rationale |

|---|---|---|

| Variant | `id` | Hybrid: resistant to GPU and side-channel attacks |

| `time_cost` | 3 | Three iterations — matches OWASP recommendation |

| `memory_cost` | 65536 (64 MiB) | High enough to be costly on GPUs, low enough for server RAM |

| `parallelism` | 4 | Uses four threads, typical for a modern server |

| Hash length | default (32 bytes) | Sufficient for 128-bit+ preimage resistance |

| Salt length | 16 bytes | Generated per password, from `os.urandom` |



Configured in `app/core/security/passwords.py`:



```python

from argon2 import PasswordHasher



_ph = PasswordHasher(

&#x20;   time_cost=3,

&#x20;   memory_cost=65536,

&#x20;   parallelism=4,

)





def hash_password(pw: str) -> str:

&#x20;   return _ph.hash(pw)





def verify_password(pw: str, hashed: str) -> bool:

&#x20;   try:

&#x20;       return _ph.verify(hashed, pw)

&#x20;   except Exception:

&#x20;       return False





def needs_rehash(hashed: str) -> bool:

&#x20;   return _ph.check_needs_rehash(hashed)

```



The encoded hash string contains the algorithm, parameters, salt, and

digest — e.g.:



```

$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>

```



Everything needed for verification is in the string, so future parameter

increases do not require a schema change or a coordinated migration.



---



## Why Argon2id



### Memory hardness



The dominant threat is offline brute force by an attacker with GPUs and

ASICs. Argon2id's memory cost (64 MiB per hash by default) makes each

guess expensive in a way that GPU/ASIC parallelism cannot amortize. A

memory-hard function is fundamentally harder to accelerate than a

CPU-hard one.



### Winner of the Password Hashing Competition



Argon2 was selected by the Password Hashing Competition in 2015 after

a multi-year public process. It is the current best-practice choice.



### Recommended by OWASP



The OWASP Password Storage Cheat Sheet lists Argon2id as the first

recommendation. This matters for regulatory and audit conversations —

we are not the first to make this choice.



### Three variants, one chosen



- Argon2d — data-dependent memory access; strong against GPU, weak

&#x20; against side channels.

- Argon2i — data-independent memory access; weak against GPU, strong

&#x20; against side channels.

- Argon2id — hybrid: first pass data-independent, then data-dependent.

&#x20; Best of both.



We choose **id** because server environments have both classes of

adversary in scope (remote attackers via timing, attackers with

GPU farms for offline cracking).



### Cost is tunable



Parameters are stored in the hash string. If we later decide 64 MiB is

not enough, we bump to 128 MiB and only new passwords get the new cost.

`needs_rehash()` on successful login transparently upgrades existing

hashes — a pattern we wired in `auth_service.py`:



```python

if user.check_password(password):

&#x20;   if needs_rehash(user.password_hash):

&#x20;       user.set_password(password)

&#x20;       db.session.commit()

```



No user-facing change, no batch migration, no downtime.



---



## Consequences



### Positive



- **Strong against modern attackers.** 64 MiB per hash is roughly

&#x20; 100× harder to parallelize than bcrypt at typical costs.

- **No length limit.** Argon2 handles passphrases up to any reasonable

&#x20; length. bcrypt truncates at 72 bytes, which becomes a concern with

&#x20; long passwords and passphrases.

- **Mature Python library.** `argon2-cffi` is maintained by the

&#x20; cryptography community, is widely deployed, and has a stable API.

- **Self-describing hashes.** The salt and parameters live in the hash

&#x20; string; no schema change is required for future tuning.

- **Transparent upgrade on login.** `needs_rehash()` + rehash on login

&#x20; keeps the population current without any administrative action.

- **Regulatory-friendly.** Matches OWASP; easily justified in a DPA 2019

&#x20; or UMRA conversation.



### Negative



- **Higher per-login cost than bcrypt.** 64 MiB × 4 threads per login

&#x20; is more RAM than bcrypt uses. On a typical 4–8 GiB container, this is

&#x20; fine for expected login rates (< 50/s). If a future workload makes it

&#x20; a bottleneck, we lower `memory_cost` to 32 MiB (still acceptable) or

&#x20; scale web pods horizontally.

- **Requires a native extension.** `argon2-cffi` builds against libargon2

&#x20; via cffi. Wheels exist for CPython 3.13 on Windows, Linux, and macOS,

&#x20; so no compiler is required on target platforms. Confirmed for this

&#x20; project.

- **No FIPS-validated implementation by default.** If a future

&#x20; requirement forces FIPS compliance, Argon2id is not yet in the FIPS

&#x20; module list. We would switch to PBKDF2-HMAC-SHA256 at very high cost

&#x20; factors. Not on the horizon for this project.



### Neutral



- The hash size on disk (\~120 bytes) is comparable to bcrypt. Non-issue.

- Login rate limiting, 2FA, and session behavior are all independent of

&#x20; the hashing algorithm.



---



## Alternatives rejected



### bcrypt



bcrypt is well-regarded and battle-tested. Rejected because:



- Truncates at 72 bytes — a silent, surprising limit for passphrases.

- CPU-hard only; more affordable to attack with GPUs than Argon2id.

- Cannot tune memory cost.



Not a bad choice. Argon2id is a strictly better one on today's hardware.



### scrypt



scrypt is memory-hard and available in Python's standard library.

Rejected because:



- Less common in Python Flask projects than Argon2id, so reviewers ask

&#x20; more questions.

- Parameter space is harder to reason about (`N`, `r`, `p`).

- Argon2id is the more recent, more recommended design.



### PBKDF2-HMAC-SHA256



Rejected because it is CPU-hard only. Fine for FIPS-constrained

environments, but not our case.



### SHA-256 with salt and iterations (hand-rolled)



Rejected outright. Never design your own password hashing scheme.



---



## Configuration summary



| Setting | Value | Where |

|---|---|---|

| Algorithm | Argon2id | `app/core/security/passwords.py` |

| Time cost | 3 | same |

| Memory cost | 65536 (64 MiB) | same |

| Parallelism | 4 | same |

| Hash length | 32 bytes (default) | same |

| Salt length | 16 bytes (default) | same |

| Password minimum length | 8 | form validation |

| Rehash on login | If `needs_rehash()` | `app/tenants/identity/services/auth_service.py` |

| Rate limiting | 8/min per IP on login | `app/tenants/identity/routes.py` |

| Lockout | 5 failed attempts → 15 min | `AuthService.authenticate` |



---



## Implementation snapshot



Files:



- `app/core/security/passwords.py` — hash, verify, needs_rehash

- `app/tenants/identity/services/auth_service.py` — login flow with

&#x20; rehash-on-success

- `app/tenants/identity/routes.py` — rate limiting on login

- `app/tenants/identity/forms.py` — password length validation



Verified on Phase 0:



- `pip install argon2-cffi==23.1.0` succeeds with a pre-built wheel on

&#x20; Python 3.13, Windows x64.

- Demo tenant's admin password (`demo-password-1`) hashes and verifies.

- Hashes in the DB begin with `$argon2id$v=19$m=65536,t=3,p=4$`.



Test coverage:



- Basic hash/verify roundtrip is exercised indirectly through the

&#x20; identity tests. A dedicated `tests/security/test_password_hashing.py`

&#x20; will be added in Phase 1 with:

&#x20; - hash uniqueness (two hashes of the same password differ)

&#x20; - verify failure on wrong password

&#x20; - `needs_rehash` triggers on parameter bump



---



## Future tuning



When to increase cost:



- **Follow Moore's law roughly.** Revisit the parameters annually.

&#x20; A common target is "hash time around 0.5s on the current server class".

- **Watch login latency.** If p95 login latency exceeds 800 ms under

&#x20; load, reduce parallelism or consider a smaller memory_cost for the

&#x20; public member portal (which is a lighter role).

- **Never lower memory_cost below 32 MiB** without a security review.



When to introduce pepper:



- Argon2id supports a secret key (`pepper`) in addition to the salt.

- Pepper adds an extra secret that lives outside the DB — useful if

&#x20; database-only leaks are a concern beyond the column encryption we

&#x20; already have (ADR-0006).

- Not needed at Phase 0. Revisit if we ever see a database-only

&#x20; credential compromise in a peer platform.



---



## Revisit criteria



This decision should be revisited if:



- A FIPS 140-3 requirement appears (would push us to PBKDF2-HMAC-SHA256

&#x20; or a FIPS-validated Argon2 build).

- Argon2id is broken by cryptanalysis (no sign of this; would be an

&#x20; industry-wide event).

- Peak login rate on a single pod exceeds what the current parameters

&#x20; can handle without unacceptable latency.



---



## References



- ADR-0008 — Server-side sessions in Redis

- ADR-0006 — pgcrypto + blind index for field-level encryption

- `app/core/security/passwords.py`

- `app/tenants/identity/services/auth_service.py`

- OWASP Password Storage Cheat Sheet

- RFC 9106 — Argon2

- argon2-cffi documentation

