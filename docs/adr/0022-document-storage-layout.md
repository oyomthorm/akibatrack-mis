# ADR-0022: Member Document Storage Layout

- **Status:** Accepted, to be implemented in Phase 2
- **Date:** Phase 2 planning
- **Deciders:** Architect, Tech Lead, Security Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS) — the isolation
    layer this decision layers on top of
  - ADR-0006 (pgcrypto plus blind index for field-level encryption) —
    the other half of member PII
  - ADR-0021 (NIN validation and the NIRA integration slot) — the
    NIN card is stored here
  - `docs/04_functional_spec_sacco.md` section 8 — the spec this
    decision formalises
  - `docs/25_phase2_plan.md` section 3 decision 3
  - `docs/08_security.md` — PII handling rules

---

## Context

Phase 2 introduces member documents: a scanned or photographed NIN
card, a passport-style photograph, a specimen signature, and
optionally other supporting papers. These are images and PDFs;
they are not small enough to store in Postgres and not structured
enough to normalise into columns.

Three questions must be settled before the `member_documents` table
is created and the upload UI is written:

1. **Where does the file live?** In the database, in object
   storage, or on the application server's filesystem?
2. **How does the browser get the file there without the
   application in the middle?** A member's NIN card can be several
   megabytes; a Flask process should not proxy that traffic.
3. **How is a document isolated between tenants?** A NIN card from
   SACCO A must never be visible to SACCO B, and must never be
   visible even if the database's RLS is somehow bypassed.

### Constraints

- **Private by default.** Member documents are PII. Nothing is
  publicly reachable. Every access is authorised, time-limited,
  and logged.
- **No file bytes through the application.** The Flask process
  serves HTML and JSON. It does not serve image bytes.
- **Dev works without cloud credentials.** A developer cloning the
  repo must be able to run the full member flow on their laptop
  without an AWS account.
- **Tamper-evident.** If a file's content changes after upload,
  the change is detectable.
- **Deletable.** A document can be removed on request (DPA 2019
  right to erasure, though SACCO records have legal retention
  floors).
- **Cheap at scale.** 500 SACCOs × 1,000 members × 3 documents ×
  ~500 KB is approximately 750 GB. Nothing extraordinary; nothing
  that should require exotic storage.

### What lives in this decision's scope

- Member NIN cards, photographs, signatures, and other documents.
- The presigned-URL protocol for upload and download.
- The storage key format.
- The dev-environment fallback.

### What does not

- The `member_documents` table's columns. Those are in
  `docs/04_functional_spec_sacco.md` section 8 and the Phase 2
  plan.
- KYC rules about *which* documents are required. Those are
  ADR-0021 and the spec.
- Report PDFs, statement PDFs, and other generated documents.
  Those are transient and are produced on demand, not stored.

---

## Decision

### D1 — Object storage, not the database and not the app server

Documents live in **S3-compatible object storage**:

- **Production:** AWS S3 in `af-south-1` (Cape Town), the same
  region as the database. This keeps data resident in the EAC
  region and avoids cross-region egress charges.
- **Staging:** S3, a separate bucket from production.
- **Development:** a local filesystem directory, exposed through
  the same interface (see D8).

The `member_documents.s3_key` column stores the object's key
within the bucket. The bucket is configured by
`MEMBER_DOCS_BUCKET` in `app/config.py`. The S3 client is
configured by standard `AWS_*` environment variables, loaded via
the existing secrets loader (ADR-0006's mechanism).

Rationale:

- **Postgres BLOBs are the wrong tool.** `BYTEA` columns larger
  than a few kilobytes make database backups enormous and slow,
  and they cannot be served without the application in the
  middle.
- **App-server filesystem is the wrong tool.** It does not
  survive a container restart, does not scale across replicas,
  and requires the application to serve file bytes.
- **Object storage is the right tool.** It is designed for
  infrequent, medium-sized, high-durability blobs. It has
  presigned URLs built in. It is cheap. It is where every other
  web application puts user uploads.

### D2 — One bucket per environment, prefix per tenant

There is one bucket per environment (`sacco-mis-docs-prod`,
`sacco-mis-docs-staging`, `sacco-mis-docs-dev`). Within the
bucket, every object's key begins with the tenant's id:

    tenant/<tenant_id>/member/<member_id>/<kind>/<uuid>.<ext>

Examples:

    tenant/42/member/1234/nin_card/8f3a-...-c7d2.pdf
    tenant/42/member/1234/photo/2b9e-...-a1f0.jpg
    tenant/7/member/8891/signature/4d5c-...-e3b8.png

Rationale:

- **One bucket per environment** is simpler to operate than one
  bucket per tenant. One bucket has one IAM policy, one lifecycle
  configuration, one replication rule. A bucket per tenant would
  multiply each of those by the tenant count.
- **Tenant id in the path** is defense in depth. RLS is the real
  isolation layer (ADR-0002); the key prefix is a second line.
  A bug in the application that reads the wrong tenant's
  documents would still be blocked by the database — but the
  prefix makes a leaked key self-describing, which helps incident
  response.
- **Member id in the path** groups a member's documents together,
  which makes lifecycle rules ("delete all documents for member
  X on erasure") a single prefix delete.
- **Kind as a folder** enables per-kind lifecycle rules. For
  example, `other` documents might be retained for 90 days,
  while `nin_card` might be retained for the SACCO's regulatory
  floor (7 years in Uganda).
- **UUID filename** avoids collisions, avoids leaking the
  member's name or NIN into the storage key, and avoids the
  "same filename, different tenants" class of bug entirely.

The UUID is a v4 UUID generated by the application at presign
time. It is stored in the `member_documents` row as part of the
`s3_key`. It is not the document's primary key; that is the
row's `id`.

### D3 — The bucket is private, always

- **No public access.** The bucket policy denies any principal
  other than the application's IAM role and the platform
  administrators.
- **Block Public Access** is enabled at the account level.
- **Bucket encryption** is on (SSE-S3 by default, SSE-KMS for
  production if the security review calls for it).
- **Versioning** is enabled. A deleted or overwritten object can
  be recovered for the retention window.
- **Access logging** is on. Every object access is recorded in a
  separate log bucket, retained for one year.
- **No presigned URL is longer-lived than 15 minutes.** See D5.

The bucket is never referenced in a template or HTML. A document
is displayed only through a short-lived presigned GET URL,
generated by a route that checks the caller's permissions.

### D4 — Uploads go directly to S3 via presigned PUT

The upload flow is:

1. The browser asks `POST /members/<id>/documents/presign` with
   the intended kind and content type.
2. The route:
   - Checks the caller has `members.write`.
   - Checks the caller's tenant matches the member's tenant
     (RLS enforces this, but the route is explicit).
   - Generates a UUID.
   - Computes the key from D2.
   - Asks S3 for a presigned PUT URL valid for 15 minutes.
   - Returns the URL, the key, and a client-side checksum
     instruction.
3. The browser PUTs the file bytes directly to S3. The Flask
   process is not involved in this step.
4. The browser computes the file's SHA-256.
5. The browser `POST`s to `/members/<id>/documents/complete`
   with the key and the checksum.
6. The route:
   - Verifies the object exists in S3 (a `HEAD` request).
   - Verifies the object's size and content type.
   - Verifies the checksum matches what S3 holds (or accepts the
     client-supplied checksum and stores it; see D7).
   - Records the `member_documents` row.
   - Returns the row's id.

The application never sees the bytes. Bandwidth from the browser
flows to S3 directly; the Flask container's network interface is
unaffected.

A presign that is never completed leaves an orphaned object.
S3's lifecycle rule deletes objects under a `pending/` prefix
after 24 hours. See D6.

### D5 — Downloads go directly from S3 via presigned GET

The download flow is:

1. The browser requests `GET /members/<id>/documents/<doc_id>`.
2. The route:
   - Checks the caller has `members.read`.
   - Checks the document belongs to the member's tenant.
   - Checks the document has not been deleted.
   - Generates a presigned GET URL valid for 15 minutes.
   - Redirects the browser (HTTP 302) to the presigned URL.
3. The browser fetches the file from S3.

The presigned GET URL is single-use in practice: S3 allows
repeated GETs of the same URL within its validity window, but
the URL is not exposed outside the browser session, and the
window is short.

For images displayed inline (photo, signature), the template
embeds the presigned URL from a short-lived in-request signing
(the same mechanism, called server-side). For PDFs (NIN card),
the template links to the redirect route rather than embedding.

No document is ever rendered inside a page as a base64 data URI.
That would defeat the point of presigned URLs and put the file
bytes through the template engine.

### D6 — Lifecycle

S3 lifecycle rules on the bucket:

| Prefix | Transition | Expiration |
|---|---|---|
| `pending/` | — | 24 hours |
| `tenant/*/member/*/nin_card/*` | → Glacier IR after 1 year | 7 years |
| `tenant/*/member/*/photo/*` | — | Retain while the member is active; delete 30 days after a soft-delete |
| `tenant/*/member/*/signature/*` | — | Same as photo |
| `tenant/*/member/*/other/*` | — | 90 days |

The `pending/` prefix is used for objects that were presigned but
never confirmed. If the upload-complete step takes longer than 24
hours to arrive (a lost tab, a crashed browser), the object is
deleted by lifecycle. This prevents the bucket from filling up
with abandoned uploads.

The 7-year retention on NIN cards matches the SACCO's regulatory
obligation under Uganda's Financial Institutions Act and UMRA
rules. Glacier IR (Instant Retrieval) is chosen over Glacier
Flexible because a NIN card may need to be retrieved for a
regulatory return or a dispute within minutes.

The 90-day retention on `other` documents is a conservative
default that a tenant administrator can extend. It is not
shorter than 90 days because some other documents (e.g., a
guarantor agreement) may be needed for a loan's life.

**Deletion is soft at the application, hard at S3.** Deleting a
document row sets `deleted_at` and schedules the S3 object for
deletion by lifecycle. The row remains for audit; the object is
gone after the retention floor.

### D7 — Checksums and tamper-evidence

Every object's SHA-256 is computed twice:

1. **Client-side**, by the browser, before upload.
2. **Server-side**, by the application, on the object as stored
   in S3, during the upload-complete step.

The application compares the two. If they differ, the upload is
rejected and the object is deleted. This catches a corrupted
transfer and a malicious replacement.

The verified checksum is stored in
`member_documents.checksum_sha256`.

S3's own multipart upload can provide an `ETag` that is a
content hash, but its algorithm (MD5 for single-part, a
different scheme for multipart) is not SHA-256 and is not
appropriate for tamper-evidence across the full object. The
client-supplied SHA-256 is the authoritative one.

For a file under 5 MB (the entire per-kind limit range), the
upload is a single PUT and the client-side SHA-256 is
trustworthy in practice. For a file above 5 MB, the application
would need to stream the object back from S3 to compute the
server-side checksum. In Phase 2, the per-kind limits are all
under 5 MB (see D9), so no streaming is required.

### D8 — Development uses the local filesystem behind the same interface

The document storage layer is an interface, not a direct S3
client. The interface:

    class DocumentStore:
        def presign_put(self, key, content_type, ttl_seconds) -> str: ...
        def presign_get(self, key, ttl_seconds) -> str: ...
        def head(self, key) -> ObjectInfo: ...
        def delete(self, key) -> None: ...

Two implementations:

- **`S3DocumentStore`** — production, staging. Uses `boto3`.
- **`LocalDocumentStore`** — development, tests. Stores files
  under `<instance_dir>/member_documents/<key>`. Presigned URLs
  are replaced by direct application routes that require the
  same `members.write` / `members.read` permissions and the same
  tenant checks.

The active implementation is chosen by
`app.config["DOCUMENT_STORE_BACKEND"]`:

    DevConfig:       "local"
    TestConfig:      "local"
    StagingConfig:   "s3"
    ProdConfig:      "s3"

A developer cloning the repo runs the full member flow without
AWS credentials. Tests run without network access. The interface
is the same in all four environments; the code that calls it does
not branch.

`LocalDocumentStore` is a dev convenience, not a dev-only
feature. It is deliberately not a "null store" that discards
writes; the developer needs to see the uploaded file to verify
the flow works.

The local backend stores files under `instance/member_documents/`
which is gitignored. It is deleted by `flask reset-dev-db` (Phase
1 script) so that "reset" is honest.

### D9 — Size limits are enforced at presign time

| Kind | Max size |
|---|---|
| `nin_card` | 5 MB |
| `photo` | 2 MB |
| `signature` | 1 MB |
| `other` | 10 MB |

The presign endpoint accepts a declared size from the browser.
If the declared size exceeds the limit for the kind, the presign
is refused before a URL is generated. This avoids wasted uploads
and reduces the window in which an oversized object could land in
the bucket.

S3's own POST policy can enforce a maximum size on the upload,
but a presigned PUT does not natively carry a size limit. The
application enforces it at presign and at upload-complete (via a
`HEAD` request). If a caller bypasses the presign (there is no
other way to get a URL, but a defensive check is worth the
round trip), the object is deleted at upload-complete if
oversized.

MIME type is checked against an allow-list per kind:

| Kind | Allowed MIME types |
|---|---|
| `nin_card` | `image/jpeg`, `image/png`, `application/pdf` |
| `photo` | `image/jpeg`, `image/png` |
| `signature` | `image/jpeg`, `image/png` |
| `other` | `image/jpeg`, `image/png`, `application/pdf` |

The MIME type is checked at presign and at upload-complete. The
server does not trust the browser's `Content-Type` header
alone; a `HEAD` on the object returns S3's own recorded
`Content-Type`, which is what the PUT sent. It is possible for a
malicious caller to declare a PNG and upload a PDF; the MIME
check is a robustness control, not a security boundary. The
security boundary is the permission check and the private bucket.

### D10 — Every document access is audited

A presign GET is an audited event. The audit row records:

- Actor user id.
- Tenant id.
- Member id.
- Document id.
- Kind.
- Action: `presign_get`.
- IP address.

The audit row does **not** include the file's content, the
checksum beyond what is already in the document row, or the
presigned URL itself (which contains a signature).

Presign PUT and upload-complete are audited as well: the
upload-complete step is the moment a document becomes part of
the member's record, and it is a write.

### D11 — Deletion is soft at the application, hard at S3

Deleting a document:

1. Checks the caller has `members.write`.
2. Checks the caller's tenant.
3. Refuses if the document is referenced by
   `members.photo_doc_id` or `members.signature_doc_id` — the
   reference must be cleared first.
4. Sets `member_documents.deleted_at`.
5. Enqueues a Celery task to delete the S3 object. This is
   deliberately asynchronous so that a transient S3 error does
   not fail the UI request.
6. Writes an audit row.

If the Celery task fails five times, it moves to the dead-letter
queue. An S3 lifecycle rule (D6) eventually deletes the object
regardless, so the worst case is delayed deletion, not
permanent retention.

The database row remains with `deleted_at` set. Auditors can see
that the document existed and when it was deleted. The row is
excluded from every normal query by a `WHERE deleted_at IS NULL`
filter (the same pattern as `members` itself).

---

## Consequences

### Positive

- **The application never serves file bytes.** The Flask
  process's network footprint is unchanged by document traffic.
- **Presigned URLs are the standard pattern.** Every engineer who
  has worked on a modern web app recognises the flow. No
  bespoke upload protocol to maintain.
- **Tenant isolation is layered.** RLS on the database,
  permission checks in the route, and tenant id in the object
  key. Each is independent; each would catch a bug in the
  others.
- **Dev works without cloud credentials.** A clone and a
  `flask run` are enough.
- **Tamper-evident.** The SHA-256 chain (client → S3 → server)
  catches corruption and, in practice, replacement.
- **Cheap at scale.** ~750 GB for the platform at 500 SACCOs is
  a few dollars a month on S3 standard, less with Glacier IR for
  archived NIN cards.
- **Retention is enforceable.** S3 lifecycle is authoritative,
  not advisory. A member's NIN card genuinely disappears on the
  SACCO's regulatory floor, whether or not the application is
  running.
- **Deletion is graceful.** A transient S3 error does not fail
  the delete UI; lifecycle is the backstop.

### Negative

- **Two storage backends to maintain.** `S3DocumentStore` and
  `LocalDocumentStore` must both be correct. Mitigation: the
  interface is small (four methods), and the integration tests
  run against the local backend while a small set of smoke
  tests can run against S3 in staging.
- **Presigned URLs leak by design.** Anyone with the URL can
  fetch the object for 15 minutes. A leaked URL in a browser
  history, a chat message, or a log file is an exposure.
  Mitigations:
  - TTL is short (15 minutes).
  - URLs are not logged.
  - URLs are not embedded in pages; they are generated on
    request.
  - The audit log records the fact of a presign, so a leak can
    be reconstructed after the fact.
- **Orphaned objects possible.** A presign that is never
  completed leaves an object. Mitigation: the `pending/` prefix
  plus the 24-hour lifecycle rule. See D6.
- **S3 becomes a hard dependency in staging/production.** If S3
  is down, uploads and downloads fail. This is acceptable: S3's
  availability is far higher than the platform's own. A
  fallback to a local filesystem in production would be worse,
  not better, because it would break across replicas.
- **The dev backend must be cleaned up.** `LocalDocumentStore`
  writes to `instance/member_documents/`. If a developer does
  not reset, the directory grows unbounded. Mitigation:
  `flask reset-dev-db` deletes it, and `.gitignore` keeps it out
  of commits.
- **Multi-region operation is not designed for.** If the
  platform ever runs a replica in Nairobi for Kenyan SACCOs,
  the bucket layout is fine but the cross-region latency for
  the presign step is not. A cross-region replication rule or
  a second bucket per region would be required. Not a Phase 2
  concern.

### Neutral

- The object key contains the member id, which is a database
  primary key. If a member is hard-deleted (never in practice),
  the key is still valid until lifecycle removes it.
- The object key does not contain the member's `member_no`. This
  is deliberate: the number is the member's public identifier
  and putting it in the key would leak it to anyone with S3
  access. The `id` is opaque.
- The `DOCUMENT_STORE_BACKEND` config selects the backend. No
  code path branches on `TESTING` directly.

---

## Alternatives rejected

### A. Store documents as `BYTEA` in Postgres

Rejected. A 5 MB NIN card per member × 1,000 members × 500
SACCOs is 2.5 TB in the database. Backups, restores, and
point-in-time recovery all become impractical at that size. The
database is for structured data; object storage is for blobs.

### B. Store documents on the application server's filesystem

Rejected. Does not survive container restarts. Does not share
between replicas (a document uploaded to pod A is not visible
to pod B). Requires the application to serve file bytes.
Requires a persistent volume per pod, which is an
infrastructure burden in Kubernetes.

### C. Store documents in a bucket per tenant

Rejected. One bucket per tenant multiplies the IAM policies,
lifecycle rules, replication rules, and monitoring by the
tenant count. It also complicates cross-tenant administrative
tasks (e.g., a compliance audit). The path-prefix approach gives
the same logical isolation with none of the operational cost.

### D. Proxy uploads through the application

Rejected. The Flask process would hold a file in memory or
stream it through, consuming bandwidth and worker time. The
presigned-URL pattern exists precisely to avoid this. Proxy is
occasionally necessary for legacy clients that cannot PUT to
S3; the platform's browser-based UI is not one of them.

### E. Encrypt each file client-side before upload

Rejected for Phase 2. Client-side encryption would require key
management in the browser, which is a hard problem to get right.
The bucket is private and server-side encrypted; the transport
is TLS; the access is permission-controlled. Client-side
encryption is a defence against a specific adversary (a
compromised S3 provider) that the platform's threat model does
not treat as primary. Revisit if the security review changes.

### F. Store the file in a database `LARGE OBJECT` (Postgres `lo`)

Rejected. `LARGE OBJECT` is a Postgres feature that stores
large binaries out-of-line but still within the database
cluster. It has the same backup and restore problems as `BYTEA`,
with additional complexity. Not the right tool.

### G. Use a CDN in front of the bucket

Deferred. A CDN (CloudFront) would reduce latency for members
retrieving their own documents, but Phase 2 has no member portal
and the staff UI is served from a small number of locations.
A CDN is a Phase 8 concern when the member portal goes live.
The bucket layout is compatible; no schema change is needed.

### H. Use `content-addressed` storage (key = SHA-256 of content)

Rejected. Content-addressing would deduplicate identical files
and provide implicit tamper-evidence (the key is the hash). But
it leaks information: two tenants uploading the same NIN card
would produce the same key, which a platform operator could
detect. The member id in the key preserves tenant isolation and
gives up deduplication, which is not a material cost at the
expected scale.

### I. Store only a hash of the document, not the document

Rejected. The document is the record. A regulatory request needs
the actual NIN card, not a hash of one.

### J. Reuse the member's `member_no` in the key instead of the `id`

Rejected. The `member_no` is the member's public identifier;
embedding it in the object key would leak it to anyone with
read access to the bucket (a platform operator, a compromised
IAM role, an S3 access log). The `id` is opaque and sufficient
for prefix operations.

### K. Skip the checksum; trust S3

Rejected. S3 provides integrity within its own storage (S3 will
detect its own corruption), but it does not detect a corrupted
transfer between the browser and S3 in every case. The client
checksum is cheap and catches a class of network-level
corruption. It also gives the application a value to compare
against on download.

### L. Presigned POST instead of presigned PUT

Considered. A presigned POST carries a policy document that can
enforce size limits, content types, and other conditions
directly in S3. The trade-off:

- **POST:** more constraints enforceable server-side by S3.
  Requires multipart form encoding from the browser.
- **PUT:** simpler client-side. Constraints enforced by the
  application at presign and upload-complete.

Phase 2 chooses PUT for the simpler client, with application-
level enforcement of size and type. If a future requirement
needs S3-enforced limits (e.g., a partner integration with a
non-browser client that cannot be trusted to respect the
presign endpoint's rules), POST is a drop-in replacement
behind the same interface.

---

## Implementation snapshot

Files created in Phase 2:

| File | Role |
|---|---|
| `app/core/storage/__init__.py` | Interface and backend selection |
| `app/core/storage/base.py` | `DocumentStore` abstract base |
| `app/core/storage/s3.py` | `S3DocumentStore` |
| `app/core/storage/local.py` | `LocalDocumentStore` |
| `app/tenants/members/services/document_service.py` | Presign, complete, delete, get; owns the `member_documents` row lifecycle |
| `app/tenants/members/routes.py` | `POST /documents/presign`, `POST /documents/complete`, `GET /documents/<id>`, `POST /documents/<id>/delete` |
| `app/tenants/members/templates/members/partials/_documents_table.html` | Upload and list UI |
| `app/tenants/members/static/members/js/upload.js` | Client-side presign, PUT, checksum, complete |
| `migrations/versions/0012_members.py` | The `member_documents` table |
| `app/config.py` | `MEMBER_DOCS_BUCKET`, `DOCUMENT_STORE_BACKEND` |
| `.gitignore` | `instance/member_documents/` |

The `DocumentStore` interface:

    from abc import ABC, abstractmethod

    class DocumentStore(ABC):
        @abstractmethod
        def presign_put(self, key: str, content_type: str,
                        ttl_seconds: int) -> str: ...

        @abstractmethod
        def presign_get(self, key: str, ttl_seconds: int) -> str: ...

        @abstractmethod
        def head(self, key: str) -> "ObjectInfo": ...

        @abstractmethod
        def delete(self, key: str) -> None: ...

    class ObjectInfo:
        key: str
        size: int
        content_type: str
        etag: str

The service selects the backend:

    def get_store() -> DocumentStore:
        backend = current_app.config["DOCUMENT_STORE_BACKEND"]
        if backend == "s3":
            return S3DocumentStore(
                bucket=current_app.config["MEMBER_DOCS_BUCKET"],
            )
        if backend == "local":
            return LocalDocumentStore(
                root=Path(current_app.instance_path) / "member_documents",
            )
        raise RuntimeError(f"Unknown document store backend: {backend}")

Verified at Phase 2 sign-off:

- Upload a photo in dev: the file lands under
  `instance/member_documents/tenant/<id>/member/<id>/photo/<uuid>.jpg`.
- Upload the same photo in staging: the file lands in the staging
  bucket under the same key prefix.
- A presigned URL expires after 15 minutes; a subsequent GET via
  the expired URL returns 403 from S3.
- A file above the kind's size limit is refused at presign with a
  clear error.
- A file whose MIME type is not on the kind's allow-list is
  refused at presign.
- A file corrupted in transit (checksum mismatch at
  upload-complete) is rejected and the S3 object is deleted.
- A `members.write` user cannot presign a document for a member
  in another tenant (RLS plus explicit check).
- A `members.read` user cannot presign a document at all (403).
- Deleting a document sets `deleted_at` and enqueues the Celery
  task; the S3 object is gone within the retry window.
- An upload that is never completed leaves an orphan in the
  `pending/` prefix, deleted by lifecycle within 24 hours.
- Every presign GET writes an audit row.

---

## Revisit criteria

This decision should be revisited if:

- **A CDN becomes necessary.** Phase 8 (member portal) is the
  earliest plausible trigger. Add CloudFront in front of the
  bucket; no schema change.
- **The threat model changes to include the cloud provider as
  a primary adversary.** Client-side encryption becomes
  attractive. This is a significant change and would warrant a
  new ADR.
- **A tenant requires documents in a specific jurisdiction.**
  The bucket layout supports a second bucket per region, but
  the app would need to route based on the tenant's
  `data_region`. Deferred until a real tenant needs it.
- **S3 costs become material.** Glacier IR is already used for
  NIN cards after a year. Deeper archival (Glacier Flexible) is
  a lifecycle rule change.
- **The presigned-URL pattern proves insufficient** (e.g., a
  partner integration that cannot PUT to S3). Add a proxy
  route behind the same service, used only by that partner.

None of these is on the roadmap.

---

## References

- `docs/04_functional_spec_sacco.md` section 8 — the source spec
- `docs/25_phase2_plan.md` section 3 decision 3
- `docs/06_data_model.md` — `member_documents` table
- `docs/08_security.md` — PII handling rules
- `docs/03_domain_glossary.md` — KYC, NIN definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0021 — NIN validation and the NIRA integration slot
- ADR-0023 — member status workflow (the document lifecycle is
  bound to the member lifecycle)
- `app/core/security/crypto.py` — the encryption layer the
  document metadata uses (checksums are hashed, not the files)
- AWS S3 documentation: presigned URLs, lifecycle policies,
  Block Public Access
- Uganda Data Protection and Privacy Act, 2019
- UMRA Tier-4 SACCO regulations — record retention floors