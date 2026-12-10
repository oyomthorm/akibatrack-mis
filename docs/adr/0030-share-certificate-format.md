# ADR-0030: Share Certificate Format and Issuance

- **Status:** Accepted, implemented in Phase 3 Part 6b
- **Date:** Phase 3 planning
- **Deciders:** Architect, Product Owner, Operations Lead
- **Related:**
  - ADR-0026 (share minimum enforcement) §D12 — the gating rule
  - ADR-0029 (dividend declaration and allocation) §D11 — defers
    the certificate gate to this part
  - ADR-0022 (document storage layout) — the S3 pipeline a future
    PDF certificate would use
  - `docs/26_phase3_plan.md` §4, Part 6b
  - `docs/phase3_state.md` §3.1

---

## Context

A share certificate is a formal document witnessing that a member
holds a given number of shares in a product. It is issued on
demand, printed by the member or by a teller on their behalf, and
filed. ADR-0026 §D12 established the gating rule: a certificate is
only issued if the member's holding is at or above the product's
`minimum_shares`. ADR-0029 §D11 deferred the certificate service
itself to Part 6b.

Three questions must be settled before `certificate_service.py`
moves from its 0-byte placeholder to a real file:

1. **What format?** HTML with print CSS (matching the Phase 2
   statement and membership-card artefacts) or server-side PDF
   (which the roadmap schedules for Phase 5/9)?
2. **Persisted or regenerated?** Does each issued certificate get a
   row in a `share_certificates` table, with a serial number and an
   issue timestamp? Or is it regenerated from live data each time
   it is requested?
3. **What happens if the holding drops below the minimum after a
   certificate was printed?** ADR-0026 §D12 answers this at the
   policy level — a certificate reflects a past state and is not
   revoked — but the mechanics need to be named.

The Phase 3 plan scheduled Part 6b as the final dividend-adjacent
artifact. It is expected to add roughly ten tests and grow the
suite from 891 to about 900.

### Ugandan SACCO practice

- **Certificates are printed on A4.** A SACCO's by-laws usually
  require the certificate to carry the SACCO's name, the member's
  name and number, the number of shares, the par value per share,
  and the date of issue. Serial numbers are common in manual
  systems but are not required by UMRA.
- **Certificates are not re-issued when the holding changes.**
  A member who buys more shares does not get a new certificate
  automatically; they may request one. The old one is not recalled.
- **The certificate is a witness, not a title.** The SACCO's
  register — in our system, `share_accounts` and `share_transactions`
  — is what determines ownership. A certificate is evidence a
  member can show a court; the register is what the SACCO relies
  on internally.

---

## Decision

### D1 — HTML with print CSS in Phase 3; PDF in Phase 9

The certificate is rendered by a Jinja template with a print CSS
stylesheet. The user opens the page and prints it via the browser.
This matches the Phase 2 pattern for statements and membership
cards and requires no new infrastructure.

A server-side PDF pipeline — with a proper PDF library, a
document store row, and a checksum — is a Phase 9 concern, per the
roadmap. When Phase 9 lands, it will re-use the same context that
the print-CSS template consumes today; the format change will not
touch `certificate_service.py`.

### D2 — On-demand generation, no persistence

There is no `share_certificates` table. There is no serial number
that identifies one printed certificate uniquely. `certificate_service`
reads the current `ShareAccount` and produces a context dict;
the route renders it; the user prints it. Nothing is written.

Reasons:

- **The register is the source of truth.** A certificate is a
  view. Persisting it invites the mistake of treating the
  certificate as authoritative when it is not.
- **No state means no migration.** A `share_certificates` table
  would need its own RLS policy, its own audit row, its own
  retention rules, and its own lifecycle. All of that is
  disproportionate to the feature.
- **Printing is idempotent.** A member who prints the certificate
  twice gets two identical pages. There is no "this is a duplicate
  of certificate #42" because there is no #42.

The reference string (see D7) identifies the *account*, not the
printed page. If the SACCO's future regulator requires a serial,
a later ADR introduces `share_certificates` with a `serial_no`
column, and the route starts writing a row per render.

### D3 — The gate is `holding >= minimum_shares` AND `holding > 0`

`certificate_service.certificate_context(account)` refuses with:

- `no_shares_held` if `account.shares_held <= 0`
- `below_share_minimum` if
  `0 < account.shares_held < account.product.minimum_shares`

The two codes are distinct because the remedies are distinct. A
member with zero shares has never bought any; a member with two
shares out of five has bought some and needs to buy more. The
error message names which case applies.

When `minimum_shares` is `0`, the `holding > 0` check still
applies. A certificate for zero shares is meaningless even when
the SACCO permits a zero-share member.

### D4 — A deactivated product does not gate the certificate

The `active` flag on `ShareProduct` gates *new purchases*. It does
not gate a certificate for an existing holding. If the SACCO
discontinues the ORDINARY product but a member still holds
ORDINARY shares, that member's certificate request succeeds.

The reasoning: deactivating a product is a statement about future
sales, not about the members who already own it. Their equity is
unaffected; their right to a written witness of it is unaffected.

### D5 — Non-revocation is stated in the certificate itself

Per ADR-0026 §D12, a printed certificate reflects a past state. If
the holding drops below the minimum after printing, the earlier
print is still valid as evidence of what was true at the time.
Our system does not revoke it because our system did not issue it —
the paper did.

The template carries this as a printed notice:

> This certificate reflects the member's holding on the date of
> issue. Subsequent changes to the holding do not invalidate this
> certificate.

A member whose holding has dropped below the minimum and who
requests a *new* certificate is refused under D3. That refusal is
correct: the new request is a request for a witness of the current
state, and the current state does not warrant one.

### D6 — The permission is `shares.read`

No new permission. A certificate is a rendered view of data that
`shares.read` already exposes on the account detail page. Gating
it differently would be ceremony without purpose.

### D7 — The reference string is `SHR-{account_id:08d}`

The reference identifies the account, not the printed page.

    SHR-00000042

This is stable across every print, every day, for the life of the
account. If the SACCO's future regulator requires per-print
serials, a later migration adds `share_certificates.serial_no` and
this field is superseded.

The reference is optional in the template. It is included because
a certificate without any identifier looks unfinished, and this
identifier costs nothing.

### D8 — No new model, no new route prefix

The certificate route lives on the shares blueprint:

    GET /shares/accounts/<int:account_id>/certificate

One route, one template, one service. No separate module, no
separate blueprint.

---

## Consequences

### Positive

- **The register remains the source of truth.** No code path can
  treat a certificate as authoritative.
- **No schema change.** Migration head stays at `0023_dividends`.
- **Consistent with Phase 2.** The statement and membership-card
  artefacts are already print-CSS HTML. A teller printing a
  statement and a teller printing a certificate use the same
  gesture.
- **One service, one rule.** The gate lives in
  `certificate_service.certificate_context()`. No route or
  template can bypass it.

### Negative

- **No serial number.** A SACCO that wants one must wait for the
  Phase 9 PDF pipeline or a later migration. In the interim,
  a certificate identifies the account, not the print.
- **No "duplicate" marking.** A member who loses the print and
  re-requests it gets an identical page with no indication that
  it is a second printing. That is consistent with "the register
  is the truth" but may surprise a SACCO that expects a DUPLICATE
  watermark.
- **The scope of "certificate" is narrow.** No digital signature,
  no QR code, no verification URL. Phase 9 or a later phase can
  add them; Part 6b does not.

### Neutral

- **The certificate is not a legal instrument.** It witnesses a
  fact recorded in the register. That is what SACCO certificates
  are; the code does not pretend otherwise.

---

## Alternatives rejected

### A — Server-side PDF in Phase 3

Requires a PDF library (`reportlab`, `weasyprint`, or similar),
a storage path, and the same pipeline Phase 9 will build anyway.
Rejected as premature. The roadmap already schedules the PDF
pipeline for Phase 9; doing it twice is waste.

### B — A `share_certificates` table with a serial number

Rejected. It adds a table, an RLS policy, an audit entry, and a
retention rule for a feature that produces a printed page. The
serial number would be the only thing the table is used for.

The SACCO practice of "certificates are witnesses, not titles"
makes the persistence more wrong than right. Persisted certificates
invite code that reads them as authoritative.

### C — Gate on product `active` as well

Rejected. A deactivated product's existing holders still own their
shares and still have a right to a certificate. Gating on active
would strand those members.

### D — Issue a certificate automatically at purchase

Rejected. Not all members want a certificate; not all SACCOs
issue one automatically. On-demand is the pattern both real
SACCOs and the Phase 2 artefacts (statements, cards) follow.

### E — A separate `certificates` blueprint

Rejected. One route does not warrant a module. It lives on the
shares blueprint.

---

## Implementation snapshot

Files delivered in Phase 3 Part 6b:

| File | Role |
|---|---|
| `app/tenants/shares/services/certificate_service.py` | `certificate_context()`, `CertificateError` |
| `app/tenants/shares/routes.py` | `certificate()` route |
| `app/tenants/shares/templates/shares/certificate.html` | print-CSS certificate |
| `app/tenants/shares/templates/shares/accounts/detail.html` | adds a "Certificate" link, gated on eligibility |
| `tests/integration/test_certificate_service.py` | service-level tests |
| `tests/integration/test_certificate_http.py` | HTTP-level tests |

No migration. No new model. No new permission. No new route prefix.

---

## Revisit criteria

- **A regulator requires serial numbers on SACCO share
  certificates.** Add `share_certificates` with a serial and
  start writing a row per render.
- **A SACCO requires a "DUPLICATE" watermark.** A per-tenant
  setting; the service returns a `is_duplicate` flag when the
  table exists.
- **The Phase 9 PDF pipeline lands.** The certificate joins the
  same pipeline; `certificate_service` is unchanged; only the
  rendering route gains a PDF branch.
- **A SACCO requires a signature line and a QR code.** Add to the
  template; the service is unchanged.

---

## References

- `docs/26_phase3_plan.md` §4, Part 6b
- `docs/phase3_state.md` §3.1
- ADR-0026 §D12 — the certificate gate
- ADR-0029 §D11 — the deferral
- ADR-0022 — document storage layout (for the future PDF path)
- `docs/04_functional_spec_sacco.md` — section 13 (Savings and
  shares)