# ADR-0056: SBOM and Signed Container Images

- **Status:** Accepted (implemented 2026-11-04, commit 05464da)
- **Deciders:** Architect, Security Lead
- **Related:**
  - `docs/08_security.md` §7.9 (Containers) — the policy this ADR extends (new §7.10 for operator verification)
  - `docs/13_threat_model.md` — T17 (compromised dependency); A6 (malicious dependency as exfil actor)
  - `docs/adr/0055-egress-monitoring.md` — complementary runtime detection control for A6
  - `docs/21_development_phases.md` §9.2a item 8 ("SBOM + signed container images")

## Context

T17 (compromised dependency, STRIDE Tampering + Elevation of Privilege)
names SBOM as its missing control. The threat model records the residual
explicitly: "No reproducible build, no pinned hashes for pip installs.
SBOM is the missing piece." Adjacent to T17, adversary A6 (malicious
dependency or container image) is listed as exfil-capable; ADR-0055
delivers runtime *detection* against A6 — this ADR delivers build- and
provenance-side *evidence*.

### What exists today

Container and CI infrastructure are already in place:

- **Container:** `ops/docker/Dockerfile`, single-stage
  `python:3.12-slim`, gunicorn entry, `EXPOSE 8000`, `CMD` at
  `gunicorn -c gunicorn.conf.py wsgi:app`. `.dockerignore` present at
  repo root.
- **CI test gate** (`.github/workflows/ci.yml`, 2770 bytes): runs on
  every PR and push-to-main; ruff check + ruff format + bandit +
  `pip-audit || true` + full pytest with 70% coverage floor; image
  job builds `sacco-mis:${sha}`, scans with Trivy (`exit-code: "0"`),
  then discards the image (no push).
- **Security scan** (`.github/workflows/security-scan.yml`, 379 bytes):
  weekly cron (Monday 03:00), pip-audit + bandit against
  `requirements/base.txt`.
- **Release discipline:** 17 tags through `v0.17.0`, `CHANGELOG.md`
  with Keep-a-Changelog structure, per-tag entries.
- **`pyproject.toml` `[tool.bandit]`** configured.

### What does NOT exist today

- **SBOM generation** of any kind. No CycloneDX, SPDX, or `syft`/
  `trivy`-generated SBOM appears in the repo or the CI artifact
  stream.
- **Image signing / attestation.** No cosign, no in-toto, no
  signature anywhere.
- **Registry push.** `ci.yml` builds an image and then discards it.
  No `ghcr.io`, ECR, or other registry is configured.
- **Deploy pipeline.** `cd-staging.yml` and `cd-prod.yml` are
  **0-byte placeholder files** (both dated 2026-10-09). There is no
  live CD pipeline today.
- **`[tool.pip-audit]` policy config.** pip-audit runs with defaults;
  no severity threshold, no accepted-advisory list.
- **Pinned pip hashes.** `requirements/*.txt` carry version pins but
  not hash pins — T17's reproducibility residual.

### Security-control posture is warn-only throughout

`pip-audit || true` in `ci.yml`. Trivy `exit-code: "0"` in `ci.yml`.
Weekly scan finds issues but does not block. This is the current
baseline. ADR-0056 aligns to this pattern rather than contradicting
it: warn-only where the pipeline is a signal, fail-hard where the
artifact is an audit boundary.

### Adjacent debt noted, not addressed here

Four items adjacent to this arc; each belongs to a future
container-hardening ADR, not to ADR-0056:

- **Base-image drift:** `docs/08_security.md` §7.9 says
  `python:3.13-slim`; the Dockerfile uses `python:3.12-slim`; CI
  and security-scan also use 3.12. Docs are the outlier.
- **Non-root missing:** §7.9 says "Non-root user"; Dockerfile has no
  `USER` directive.
- **No-shell contradiction:** §7.9 says "No shell in the runtime
  image (distroless variant planned)"; Dockerfile installs
  `build-essential` and `curl` in the single stage and never
  removes them.
- **`sacco_mobile/` in build context:** the Flutter project is not
  in `.dockerignore`; `COPY . .` pulls it into the image (hundreds
  of MB). Not a security issue; a size and cache-efficiency issue.

These are not security-critical to the signing/SBOM arc — an image
with those defects can still be SBOM-captured and signed. Mixing
them into this ADR would widen scope without closing T17. Recorded
in §8 of `23_handoff.md` after session 2, revisited by the
"Container hardening ADR" trigger in Revisit criteria.

### Why this ADR is smaller than its name suggests

The deliverable name — "SBOM + signed container images" — sounds like
it should include verification at deploy. It cannot today: there is
no deploy. `cd-*.yml` are placeholders; no registry exists; no
substrate is named. A verify gate with no consumer is theatre.

ADR-0056 therefore delivers the *producer* side — SBOM generation,
image signing, SBOM attestation, registry push, release-tag workflow,
operator verification documentation — and explicitly defers the
*consumer* side (verify gate, admission policy) to when a real CD
pipeline exists. This matches the retention-arc discipline: scope to
what the current code and pipeline can support; add the rest when
the infrastructure exists. A well-scoped narrow ADR that closes on
time beats a speculative broad ADR that leaves uncommitted state.

## Decision

### D1 — Scope: Typical (producer side); defer consumer side

Deliver: SBOM generation, image signing, SBOM-to-image attestation,
registry push (`ghcr.io`), a new release-tag workflow, and operator
verification documentation in `docs/08_security.md`.

Defer (with explicit revisit criteria):
- **Verify gate** — requires a live CD pipeline to attach to.
  `cd-staging.yml` and `cd-prod.yml` are 0-byte placeholders; adding
  a verify step to a no-op file has no consumer. When the CD
  pipelines gain real content, add `cosign verify` per D11's
  invocation.
- **Admission policy** — requires a chosen deploy substrate (ECS/ECR,
  EKS, other). No substrate is named in `docs/08_security.md` §2 or
  `docs/21_development_phases.md`. Speculative admission policy would
  be an ADR without a system to enforce it.
- **SLSA level 3 provenance** — requires hash-pinned pip installs
  (T17 residual, separate concern). Deferred via D14.

Not Minimum: both the container build and CI substrate exist today;
committing the SBOM to the repo costs near-zero incremental effort
and provides audit-grade artifacts, whereas Minimum would leave the
SBOM as a transient CI artifact with no offline accessibility.

Not Full: see D1's deferral list. Full implies admission policy at
deploy substrate and SLSA level 3, neither of which is specifiable
against the current codebase.

### D2 — SBOM format: CycloneDX JSON

Standard: **CycloneDX 1.5** (or the latest version supported by the
generator at implementation time). Single-file JSON output,
`.cdx.json` extension.

Rationale:
- Broader tooling adoption than SPDX across scanners, SBOM
  repositories, and vulnerability databases (Snyk, Trivy, Grype,
  Dependency-Track).
- Python ecosystem depth: CycloneDX has a first-party `cyclonedx-python`
  reference implementation and clean handling of Python
  wheel/metadata semantics; SPDX's Python tooling is thinner.
- Machine-readable from day one, human-diffable when formatted.

SPDX has stronger standards pedigree (ISO/IEC 5962:2021) and is the
preferred format for some government procurement; CycloneDX is the
preferred format for most commercial tooling. At the current scale
(122 packages installed; one container image), CycloneDX's tooling
advantage outweighs SPDX's standards advantage. If a procurement
requirement names SPDX specifically, a converter exists (CycloneDX
publishes a reference cross-walk). Revisit trigger in Revisit
criteria if a downstream consumer requires SPDX.

### D3 — SBOM generator: syft

Tool: **anchore/syft**, invoked as `syft <image> -o cyclonedx-json`.

Rationale:
- Single tool produces both directory-tree SBOMs (source scanning)
  and container-image SBOMs (post-build scanning) with identical
  schema output. One less moving piece to maintain.
- Python dependency-graph quality is materially better than Trivy's
  SBOM output. Trivy's list-only approach loses transitive
  resolution (a package's parent chain); syft preserves it.
- Anchore's `sbom-action@v0` GitHub Action is established and
  frequently used — no custom integration needed.

Alternative (Trivy for both SBOM and vulnerability scanning) captured
in A1. Trivy is already in the pipeline for CVEs; adding a second use
would reduce tool count. Rejected because SBOM graph fidelity matters
more than tool minimization at this stage; but if a later ADR
consolidates scanners, revisit.

### D4 — Registry: ghcr.io/oyomthorm/sacco-mis

GitHub Container Registry. Image reference:
`ghcr.io/oyomthorm/sacco-mis:<tag>` and `<tag>@sha256:<digest>`.

Rationale:
- **Same trust domain as the release workflow.** Signing identity
  (cosign keyless via GitHub Actions OIDC) and image repository
  belong to the same GitHub org/repo — the OIDC claim binds to
  `repo:oyomthorm/sacco-mis:ref:refs/tags/<tag>`; the image
  provenance proof is aligned with the workflow's identity without
  a cross-account trust chain.
- **Free at current volume.** Private repos have generous storage;
  no billing setup required.
- **No additional authentication.** `GITHUB_TOKEN` (auto-injected)
  has `write:packages` scope when configured in the workflow; no
  `AWS_ACCESS_KEY_ID` or similar to manage.

Alternative (ECR) captured in A2. Rejected for v1: couples
image-registry choice to deploy-substrate choice (which is
undecided), adds IAM/STS configuration to the workflow, and would
need re-wiring if deploy never lands on ECS/EKS. If deploy later
lands on AWS, revisit.

### D5 — Signing: cosign keyless via GitHub Actions OIDC

Tool: **sigstore/cosign**, invoked as `cosign sign --yes <digest>` in
the release workflow. No private key material anywhere.

Rationale:
- **Zero key management.** Identity is derived from the workflow's
  OIDC token; cosign signs to a public transparency log (Rekor) and
  issues a short-lived certificate (Fulcio). No KMS, no Vault, no
  rotation debt.
- **Binding is auditable.** The certificate identity encodes the
  repo path and workflow ref — an attacker who compromises a
  signing key cannot impersonate this specific workflow without
  compromising GitHub itself.
- **Established pattern.** Keyless signing via OIDC is the canonical
  Sigstore workflow for GitHub Actions; `sigstore/cosign-installer@v3`
  is a first-party action.

Alternative (KMS-backed cosign key) captured in A3. Rejected for v1:
adds key rotation debt (annual per `docs/08_security.md` §6.4 pattern
for other secrets), requires a KMS/Vault account, and offers no
meaningful additional protection at current scale. Revisit for SLSA
level 3, which typically requires hardware-backed keys.

### D6 — SBOM attestation binds SBOM to image digest

Invocation: `cosign attest --yes --predicate sbom.cdx.json --type
cyclonedx <image-digest>`.

Rationale: an unsigned SBOM is not evidence — an attacker who
controls SBOM *contents* alone could submit misleading evidence
(e.g., removing a vulnerable package from the list before review).
Binding the SBOM to the image digest makes the SBOM tamper-evident
through the same signature that proves the image. Verification of
the image (`cosign verify`) proves the image signature; verification
of the attestation (`cosign verify-attestation --type cyclonedx`)
proves the SBOM matches the image.

Without this, D3's SBOM would be a claim ("here is what we think is
in the image") rather than an attestation ("here is what we prove
is in the image"). The distinction matters for audit. Attestation
is one line in the workflow; there is no reason to skip it.

### D7 — Release-tag workflow drives the pipeline

New workflow: `.github/workflows/release.yml`, triggered on push of
tags matching `v*`.

Steps (in order):
1. Checkout tag.
2. Install dependencies.
3. `docker build -f ops/docker/Dockerfile -t ghcr.io/oyomthorm/sacco-mis:${GITHUB_REF_NAME} .`
4. `syft` scan the built image → `sbom.cdx.json`.
5. `trivy` scan the image with `exit-code: "1"` on CRITICAL/HIGH
   (fail-hard, unlike `ci.yml` which uses `exit-code: "0"`).
6. `docker push ghcr.io/oyomthorm/sacco-mis:${GITHUB_REF_NAME}`.
7. `cosign sign --yes ghcr.io/oyomthorm/sacco-mis@<digest>`.
8. `cosign attest --yes --predicate sbom.cdx.json --type cyclonedx
   ghcr.io/oyomthorm/sacco-mis@<digest>`.
9. Upload SBOM as Release asset on the corresponding GitHub Release.
10. Commit `sbom/${GITHUB_REF_NAME}.cdx.json` to `main` (this is
    the one step that pushes back to the repo — see D8 rationale).

Rationale: a release tag is the moment the artifact becomes audit
evidence — the image is what runs in production; the signature is
what a compliance reviewer will check. This is the correct moment
to enforce fail-hard posture (D10). Adding these steps to `ci.yml`
would run on every PR for no benefit — PR images are never shipped.

The push-back step (step 10) is unusual for a release workflow. It
is required by D8 (dual storage); the alternative is a post-release
PR, which introduces a human delay between "tag exists" and "SBOM
committed" — during which the signature is unverifiable from the
repo alone. D8's dual-storage choice pays the cost of a release-
workflow push commit.

### D8 — Dual SBOM storage: committed + Release asset

Storage locations:
1. **Committed:** `sbom/<tag>.cdx.json` at repo root, on `main`,
   via the release workflow's final commit step (D7).
2. **Release asset:** attached to the GitHub Release created for
   the tag by `softprops/action-gh-release@v2` (or equivalent).

Rationale for dual:
- **Committed:** Offline audit. A compliance reviewer with a repo
  checkout but no GitHub authentication can inspect any historical
  SBOM. Air-gap. Blame/diff/history in git.
- **Release asset:** Discoverability. Auditors and downstream
  consumers checking a specific release see the SBOM linked from
  the release page without cloning the repo.

Approximate size: at 122 packages with typical CycloneDX verbosity,
~40-60 KB per release. At current release cadence (17 tags over
~14 months), cumulative cost is ~1 MB. Adequate. At 100+ releases,
~6 MB — still trivial for git. Revisit trigger in Revisit criteria
if the size grows super-linearly.

### D9 — `security-scan.yml` extended with SBOM freshness check

New step in `security-scan.yml`: regenerate SBOM from the currently
installed tree and diff against the most recent committed SBOM
(`sbom/<latest-tag>.cdx.json`).

Rationale: prevents silent drift between the shipped artifact and
the committed SBOM. If a base-image CVE forces an image rebuild
(e.g., a `python:3.12-slim` point release bumps `libssl3`), the
rebuilt image's SBOM will differ from the committed one. Without
this step, the drift is invisible until an auditor notices.
Weekly cron catches drift within 7 days; a diff signal in the
weekly scan becomes a "triage and re-release" event.

Alternate approach (SBOM freshness as a PR check) rejected: the
drift is not introduced by any PR — it is introduced by the
base-image updater on the registry side. A PR-blocking check would
not fire on a PR because no PR changed the dependency tree; only
the pinned base image digest changed on the registry. Weekly scan
is the correct cadence.

### D10 — Failure posture: warn-only in CI, fail-hard in release

`ci.yml` and `security-scan.yml` remain warn-only (current
`pip-audit || true` and Trivy `exit-code: "0"` pattern retained).
`release.yml` (D7) is fail-hard on any of: docker build failure,
Trivy CRITICAL/HIGH, cosign sign failure, cosign attest failure,
push failure.

Rationale:
- **CI is a signal.** PR and push-to-main CI runs ~2400 tests in
  35 minutes plus scans. Blocking PR on transient Trivy outage or
  pip-audit advisory flake would break developer flow for signal
  that already has a triage path. Keep warn-only; triage is
  already the workflow.
- **Release is a boundary.** A release is the moment the artifact
  becomes audit evidence. An unsigned or high-CVE image must not
  ship. Fail-hard is not friction — it is the point.

This mirrors ADR-0055 D1's reversible-choice discipline: log-first
at the signal tier; block at the evidence tier.

### D11 — Operator verification documented in §7.10

`docs/08_security.md` gains a new §7.10 "Image signing and SBOM
verification" with:

1. **The exact verification command:**

cosign verify
--certificate-identity-regexp '^https://github\.com/oyomthorm/sacco-mis/\.github/workflows/release\.yml@refs/tags/v.*$'
--certificate-oidc-issuer https://token.actions.githubusercontent.com
ghcr.io/oyomthorm/sacco-mis:<tag>
(The regex covers all `v*` tags; the exact identity string form
may need verification during implementation — the `refs/tags/...`
suffix is the load-bearing part.)

2. **The exact attestation verification command:**
cosign verify-attestation
--type cyclonedx
--certificate-identity-regexp '...'
--certificate-oidc-issuer https://token.actions.githubusercontent.com
ghcr.io/oyomthorm/sacco-mis:<tag>

3. **Expected output shape** (JSON with a `payload` field containing
the SBOM), so an operator can distinguish "signature valid" from
"signature absent".

4. **Where to find the SBOM if the attestation verification fails
for reasons other than tamper** (the committed `sbom/<tag>.cdx.json`
and the Release asset) — for triage, not as an alternative
verification path.

§12 per-PR checklist gains: "When deploying, verify image signature
per §7.10."

Rationale: The ADR cannot enforce the verify gate (no CD pipeline,
D1), but it can make the verification *possible* for any operator
who deploys manually today, and *documented* for when the CD
pipeline lands. A verified deployment path is better than an
enforced one that does not exist; a documented one beats both
until the enforcement point exists.

### D12 — Container-hardening drift is out of scope

The four §7.9 drift items noted in Context (base image version,
non-root, no-shell, `.dockerignore` coverage) are adjacent debt.
Fixing them changes the image build; mixing that change into the
SBOM/signing commit would conflate two concerns.

Rationale: SBOM generation is version-independent (syft captures
whatever is in the image, including `python:3.12-slim`), signing
is version-independent (cosign signs a digest), and the signing
workflow does not depend on the base image. Fixing the drift now
would add a Dockerfile diff to a workflow-only change, widening
review surface for a second-order benefit.

Recorded in `23_handoff.md` §8 traps / debt as a distinct item;
trigger for a future "container hardening ADR" in Revisit criteria.

### D13 — Threat-model update deferred to docs-close commit

`docs/13_threat_model.md` T17 mitigation row and residual are
updated in the same commit as the ADR's `Implementation snapshot`
fill (session 2 close). Change:
- Controls: "pip-audit, bandit, gitleaks in §12; **SBOM + cosign-
signed images since `<tag>` (ADR-0056)**."
- Residual: remove "SBOM is the missing piece" (replaced with the
hash-pinning residual alone, which is the separate concern).
- Status: "code-verified (ADR-0052) (SBOM not shipped)" → "code-
verified (ADR-0052, ADR-0056)".

Not part of this ADR's own commit; part of the implementation-close
commit. Same discipline as ADR-0055's D14.

### D14 — No SLSA provenance attestation in v1

SLSA level 3 requires a fully reproducible build chain — bit-identical
rebuilds from identical inputs. Reproducibility requires hash-pinned
dependencies (`pip install --require-hashes`) and pinned base-image
digests. Neither exists today (T17 residual, separate concern).

Therefore: v1 signs the image (proves *who built it* from a
specific workflow identity) and attests the SBOM (proves *what's in
it*), but does not emit `cosign attest --type slsaprovenance`
(proves *how it was built, reproducibly*). Two of three SLSA-relevant
guarantees delivered.

Revisit trigger in Revisit criteria when hash-pinning lands:
reopen this decision, add SLSA provenance step to `release.yml`.

### D15 — SBOM scope: container image only (post-build)

Syft scans the built image — captures OS packages, Python deps,
package versions, file digests at the exact digest that will be
pushed and shipped. A pre-build source-tree SBOM (from
`requirements/*.txt` or `pyproject.toml`) would be redundant for
audit purposes and would not reflect what is actually in the
container (base OS layer, system packages, pip transitive
resolution).

Rationale: The SBOM's job is to answer "what is in the artifact I
am running?" The answer requires scanning the artifact. A source-
tree SBOM answers "what was declared as a dependency?" — a
different, weaker question. §08 §12's existing pip-audit covers
the source-tree question; the SBOM covers the artifact question.

Trivy's vulnerability scan also operates on the built image; syft
SBOM and Trivy CVE reports describe the same artifact. This
coherence is the point.

## Alternatives considered

### A1 — SBOM generator: Trivy instead of syft

Use the Trivy scanner already in `ci.yml` to also produce SBOMs.

**Rejected.** Trivy's SBOM output is a flat dependency list — it
captures *what's installed* but not *how packages depend on each
other*. For an incident-response use case ("a CVE is announced;
which of our images are affected?") a flat list answers the
question, but a graph answers "what is the blast radius, given
that our app A depends on library B which depends on vulnerable
package C?". SBOM consumers — Dependency-Track, Grype, Snyk
Enterprise — all preserve and use the dependency graph; feeding
them a flat list degrades their analysis.

Syft produces the graph. Syft's license is Apache 2.0 (permissive);
Anchore's commercial product is a separate offering. No lock-in
concern.

Reconsider if a future ADR consolidates scanners (drops Trivy in
favor of syft or vice versa) — in which case the survivor's SBOM
quality determines the choice.

### A2 — Registry: AWS ECR

Push to AWS Elastic Container Registry instead of ghcr.io.

**Rejected for v1.** ECR adds IAM/STS configuration to the release
workflow — `aws-actions/configure-aws-credentials` with an OIDC
role, plus ECR-specific IAM policy. That coupling would be correct
if the deploy substrate is known to be ECS/EKS. No substrate is
named in `docs/08_security.md` §2 or `docs/21_development_phases.md`.
Naming ECR as registry now would pre-commit the deploy decision.

ghcr.io keeps the registry choice decoupled from the substrate
decision. If a later ADR names ECS/EKS, revisit (image can be
re-pushed to ECR; the cosign signature must be re-created for
the ECR identity, which is a release-workflow change, not an
ADR change).

### A3 — Signing: KMS-backed cosign key

Use a long-lived signing key stored in AWS KMS (or HashiCorp Vault
Transit) instead of keyless OIDC.

**Rejected for v1.** KMS adds: (a) a new AWS dependency for the
release workflow, (b) annual key rotation as `docs/08_security.md`
§6.4 requires for other secrets (the "quarterly" cadence in
§6.4 pattern), (c) a break-glass story for what happens if KMS is
unavailable at release time.

Keyless OIDC has none of those concerns — no key exists; identity
is derived per-workflow. The security difference is that a
compromised OIDC issuer (GitHub Actions, in this case) compromises
keyless signing, whereas a compromised KMS signing key compromises
every key-based signature. The threat-model question is: "how much
do we trust GitHub Actions OIDC?" The answer, at this scale, is:
"as much as we trust GitHub to run our tests and deployments,
which is already the trust level."

Reconsider for SLSA level 3, which typically requires
hardware-backed keys for stronger assurance. Revisit trigger in
Revisit criteria.

### A4 — Single SBOM storage: committed only (no Release asset)

Commit `sbom/<tag>.cdx.json` and skip the Release-asset step.

**Rejected.** Release assets are the discoverable artifact for
auditors checking a specific release — the auditor's workflow is
"find the release tag, find the artifacts, find the SBOM." Requiring
a git clone to find the SBOM adds friction to an external reviewer.

Dual storage costs one extra workflow step (`actions/upload-
release-asset`). The benefit is discoverability. Keep both.

### A5 — Single SBOM storage: Release asset only (no commit)

Attach to the Release, skip committing to the repo.

**Rejected.** Loses offline auditability. A compliance reviewer
with a repo checkout but no GitHub auth (air-gap scenario, some
enterprise procurement flows) cannot reach a Release asset. Also
loses git history semantics — "what did the SBOM look like at
v0.17.0 and how did it change by v0.18.0" is a `git log
sbom/v0.17.0.cdx.json` away when committed.

Keep both.

### A6 — Image signing only, no SBOM attestation

Sign the image with cosign; skip `cosign attest --type cyclonedx`.

**Rejected.** An unsigned SBOM is a claim, not an attestation —
"here is what we think is in the image" rather than "here is what
we prove is in the image." An attacker who controls SBOM *contents*
alone could submit misleading evidence (removing a vulnerable
package from the list). Attestation binds SBOM to image digest
through the same transparency-log-backed signature — verification
of the image proves the attestation.

The cost of attestation is one extra `cosign attest` line. The
benefit is tamper-evidence. Keep both.

### A7 — Block CI on signing failure now

Make `ci.yml`'s image job sign the image and fail the PR if
signing is broken.

**Rejected.** There is no consumer of the signature — no CD
pipeline exists (D1). Blocking a PR on signature existence adds
friction (a transient sigstore outage would block PRs) without
adding a gate (the image is discarded; signature is discarded).
Signature existence becomes meaningful only when it can be
verified by a consumer. Defer to `release.yml` (D7).

## Implementation snapshot

Session 2 (2026-11-04). Workflow + docs only; zero Python, zero
migration. Full suite unchanged at 2400 passed, 4 skipped (verified
at e2430bf before this session began). Migration head unchanged at
0060_egress_events.

Files created:

- .github/workflows/release.yml — tag-triggered pipeline (build,
  syft SBOM, Trivy fail-hard, push ghcr, cosign sign, cosign attest,
  Release asset, SBOM commit back to main).

Files modified:

- .github/workflows/security-scan.yml — SBOM freshness check step
  appended (D9). Warn-only; drift surfaces as ::warning::.
- docs/08_security.md — 7.10 "Image signing and SBOM verification"
  (D11) with cosign verify + verify-attestation commands; 12
  checklist gains "When deploying, image signature verified per 7.10".
- docs/13_threat_model.md — T17 Controls / Residual / Status rows
  updated (D13).

Deferred (unchanged from ADR):

- Verify gate in CD — cd-staging.yml and cd-prod.yml remain 0-byte
  placeholders; gate lands when they gain content.
- SBOM committed at first signed release — first v* tag after this
  commit will trigger release.yml; sbom/<tag>.cdx.json materializes
  at that point.
- SLSA provenance attestation (D14) — deferred; hash-pinning
  prerequisite not met.

Revision status: R0-only. Implementation matched D1-D15 without
deviation. Code fences in docs/08_security.md 7.10 use ~~~ style
(rendering-identical to backticks; avoids paste-pipeline corruption).
## Revision log

R0 — 2026-11-04 — initial draft.

Zero revisions at session-1 close. Retention closed with R0 only;
egress closed with R1 + R2 (four adaptations to codebase conventions
discovered during implementation). If SBOM ends R0, the ADR was
correct from day one; if R1 or later lands, the revision records
the reality-vs-assumption delta per the established discipline.

## Revisit criteria

- **CD pipeline exists.** When `cd-staging.yml` / `cd-prod.yml`
gain real content, add `cosign verify` step per D11's
documentation. If pipeline becomes deploy-enforcing, this becomes
an R1 on ADR-0056; if the pipeline lands with a broader deploy
ADR, this becomes a decision in that ADR and ADR-0056 simply
records the closure.
- **Deploy substrate chosen.** ECS/ECR: revisit A2 (image re-push
to ECR, cosign re-sign for new identity). EKS or other k8s:
consider admission policy (Kyverno, OPA Gatekeeper) as a
follow-up ADR.
- **SLSA level 3 target.** Requires hash-pinned dependencies and
pinned base-image digests. Revisit A3 (KMS-backed signing) and
D14 (provenance attestation) when hash-pinning lands.
- **Container hardening ADR lands.** Fixes §7.9 drift
(`3.13-slim`, non-root, no-shell, drop `sacco_mobile/`). Not this
arc; possibly Phase 10 or Phase 11 hardening.
- **SBOM size becomes problematic.** Current cadence ~1 MB/year.
If it exceeds 10 MB/release or 100 MB cumulative, reconsider
retention (drop older than N tags, or move to git LFS).
- **Tool consolidation.** If a later ADR consolidates Trivy and
syft into a single scanner, A1 is the decision to reopen.
- **Downstream consumer requires SPDX.** If a procurement or audit
requirement names SPDX explicitly, D2 is the decision to reopen;
a CycloneDX-to-SPDX converter exists.

## Consequences

Positive:

- **T17 mitigation story closes.** SBOM + signature together provide
build-side and provenance-side evidence; egress monitoring
(ADR-0055) provides runtime detection. T17 residual narrows to
hash-pinning (separate concern).
- **A6 story closes at two layers.** ADR-0055 gives runtime
detection (external call telemetry); ADR-0056 gives build-side
evidence (provenance proof of what shipped). Adversary A6
(compromised dependency) now faces both build-time and runtime
controls.
- **Releases become audit-grade artifacts.** Every release tag has
an attached, signature-bound SBOM that a downstream auditor can
verify without asking the team.
- **Zero key management.** Keyless signing means no rotation debt,
no KMS/Vault integration, no break-glass story.
- **Reuses existing infrastructure.** GitHub Actions, Dockerfile,
and `ghcr.io` are already the shape of the stack; no new tool
choices beyond syft and cosign.

Negative / accepted:

- **Verify gate is documented, not enforced.** D1 defers enforcement
because no CD pipeline exists. Operators who deploy manually
today must read §7.10 and run the verify command; the ADR does
not force it. Accepted: enforcement without a consumer is
theatre; documented verification is the honest deliverable until
a consumer exists.
- **`release.yml` pushes back to `main`.** Step 10 (SBOM commit)
makes the release workflow write to `main` after the tag is
published. This means a release requires a `GITHUB_TOKEN` with
push permission, and a signature is not verifiable from the repo
alone until the push-back commit lands (typically <1 minute
after the release finishes). Accepted: dual storage (D8)
requires this; the alternative (post-release PR) is worse for
audit accessibility.
- **Adjacent container debt remains.** §7.9 drift (`3.13-slim`,
non-root, no-shell) is real but out of scope. Accepted:
Deferred to a container-hardening ADR (Revisit criteria trigger).
- **SLSA level 3 not reached.** Provenance attestation deferred
(D14). Accepted: hash-pinning prerequisite not met; SLSA level
1-2 equivalent delivered implicitly through keyless signing +
SBOM attestation.
- **First signed release generates retroactive scope question.**
Existing tags through v0.17.0 are unsigned. Which tag triggers
the first SBOM+signature is an implementation decision (D7
workflow triggers on any new `v*` tag; backfilling existing
tags is possible but optional). Accepted: backfill is a
nice-to-have; new releases prove the pipeline.
- **SBOM depends on syft's dependency graph fidelity.** If syft
misses a Python transitive dependency (rare, but has occurred for
unusual packaging metadata), the SBOM under-reports. Accepted:
mitigated by D9's freshness check (weekly drift detection) and
by the fact that Trivy's CVE scan sees the same installed tree
independently.

## Update 2026-12-09 (s122): CD placeholder deletion

The `cd-prod.yml` and `cd-staging.yml` 0-byte placeholder files referenced
in the current-state annotations above (deploy pipeline, verify gate,
verify gate in CD, CD pipeline exists) were deleted at s122 as dead-weight
scaffolding never attached to a real pipeline. The four in-place annotations
in this ADR describe a past state (2026-10-09 to 2026-12-09); the files
no longer exist in the tree.

The signed-image and SBOM requirements documented in D11 remain in force.
When a real CD pipeline is built, wire it to `cosign verify` + SBOM
attestation per D11's decisions; do not restore the placeholder pair.

See git log for `.github/workflows/cd-prod.yml` for the deletion commit.
