# Debt [94] -- PowerShell session conventions

**Status:** Filed 2026-11-07 session 21; drafted 2026-11-12 session 28.
Supersedes the scattered session-21/22 pipe entry and inline handoff
references. This document is the reference catalog; the handoff §9
trap-log rule remains the mechanical gate.

**Motivation:** The session ritual (check_docs, migration moves,
docs-close, trap-log gate, commit body) accumulated roughly 45 distinct
gotchas across sessions 21-27. Session 26 cost an 8h31m full suite from
env coupling; sessions 26 and 27 each required a docs-close fix-forward
from a `[Stale]` miss; roughly 6 anchored patcher aborts across the two
sessions were the correct response to typos or signature drifts. Each
gotcha cost at least one round trip the first time it bit, several cost
another when a fresh session re-discovered it. This document consolidates
them so the next session does not repeat the discovery cost.

**This document:** catalog grouped by class + session-close runbook +
positive patterns. Not a PowerShell tutorial; a field manual for this
repo's specific session shape.

---

## 1. Positive patterns (what already works -- do these)

- **Alembic autocombinators**: run ``flask db migrate`` without
  ``--autogenerate`` (the flag does not exist; autogenerate is the
  default). Capture to a scratch file, inspect, delete from
  ``migrations/versions/``, hand-write the real migration. Session 27
  pattern; use it.

- **Anchor-verified patchers**: every doc/migration patch goes through a
  Python script that checks ``count == 1`` per anchor, ``sys.exit``s on
  mismatch, ``validate()``s post-transform, and writes only after
  validation passes. Backs up to ``.bak``. This is the single biggest
  source of safety in docs-close.

- **Commit via ``-F`` file**: multi-line bodies with quotes, ``<``, ``>``
  all fine through ``git commit -F file.txt``. Never ``-m '...'`` for
  multi-line or special-char bodies.

- **UTF-8 no-BOM writes**:
  ``[System.IO.File]::WriteAllText($p, $t, (New-Object System.Text.UTF8Encoding($false)))``
  is the ONLY correct PS 5.1 form. Anything else writes a BOM.

- **Atomic multi-step mutations via Python**: if the operation has more
  than two steps (read + write + verify), do it in a Python file invoked
  from PS, not a chain of PS statements. ``return`` at REPL does not
  abort (gotcha #28 / #49); ``sys.exit(1)`` does.

- **Trap-log gate as two stages**: verify on-disk (``Test-Path``) AND
  staged (``git diff --staged --name-only``). Both. Different failure
  modes (see #22, #52, #54).

---

## 2. Gotcha catalog (grouped by class)

Each entry: ``#N  symptom -> fix``. Numbers are chronological across
sessions 21-27; classes are for scanning.

### 2.1 Here-strings, escaping, quoting

- **#1**  Multi-line Python in ``@'...'@`` here-strings fails silently
  above ~60 lines -> write via Python heredoc or file-drop pattern;
  verify byte count post-write.
- **#2**  Triple-backtick fences inside here-strings mangled on paste ->
  use ``~~~`` fences.
- **#9**  Here-strings cannot nest -> outer here-string + inner
  single-quoted literal strings.
- **#10** Backtick is PS escape -> use ``@'...'@`` (single-quoted) for
  literal content.
- **#17** ``<`` ``>`` in ``git commit -m`` args -> pathspec error from
  MSYS re-parse -> use ``-F file``.
- **#21** PS 5.1 + Git-on-Windows re-parses embedded ``"`` in
  ``-m '...'`` -> use ``-F file``.
- **#26** ``python -c $var`` mangles embedded ``"`` -> write a ``.py``
  file; never ``-c`` with variables.

### 2.2 Process-scope environment variables

- **#3**   ``$env:FLASK_ENV=dev`` at process scope overrides ``.env``
  -> verify via ``create_app('dev')`` one-liner before DB-touching
  commands.
- **#4**   ``FLASK_ENV`` values are ``dev`` / ``test`` / ``prod`` only;
  ``development`` is invalid.
- **#18**  Test DB has no ``alembic_version`` table -> migration
  assertions in app code must skip when ``TESTING=True``.
- **#47**  ``$env:FLASK_ENV`` + ``$env:DATABASE_URL`` at session-opener
  poison the full suite -> **8h31m in session 26** from
  ``test_sod_retirement.py`` spawning flask subprocesses that inherited
  the dev env and hung ~85 min each. Fix: clean shell (only
  ``TEST_DATABASE_URL`` set) before ``pytest -q``. Codified as debt
  [98].

### 2.3 External commands (flask, git, pytest)

- **#5**   ``flask db migrate`` has no ``--autogenerate`` flag;
  autogenerates by default.
- **#6**   ``SAWarning`` triggers fatal under
  ``$ErrorActionPreference=Stop`` + ``2>&1 |`` -> use
  ``cmd /c "flask ... 1> log.txt 2>&1"`` to bypass PS stderr promotion.
  This is required whenever the ``member_documents`` / ``members`` FK
  cycle warning fires.
- **#8**   ``exit 1`` in a ``catch`` block kills the host PowerShell
  process -> run risky scripts as subprocesses, not inline ``try/catch``.
- **#16**  ``flask db heads`` / ``db current`` write startup logs to
  stdout -> filter output to ``^[a-z0-9_]+\s+\(head\)`` shape.
- **#20**  ``DROP DATABASE WITH (FORCE)`` requires ``pg_signal_backend``
  -> retry plain ``DROP DATABASE``.
- **#31**  Windows ``subprocess.run(..., shell=False)`` does NOT honor
  ``PATHEXT`` -> fake ``.bat`` on PATH invisible to ``CreateProcess`` ->
  shim the function (see #32) or install a real ``.exe``; do NOT enable
  ``shell=True`` just to make tests pass.
- **#32**  Subprocess-SUT tests must control the SUT's external deps ->
  wrapper entrypoint that monkeypatches the helper, not a fake binary.
  Session 25 ``check_docs`` test pattern.
- **#49**  Never assume causality from timing -> isolate the failing
  test file in clean env before reverting. Session 26 ``[93]`` was proven
  innocent this way: 3 targeted + 26 regression + 3 clean-env all green
  before AND after; the 6 full-suite failures were the [98] env coupling.

### 2.4 File I/O and encoding

- **#7**   ``Get-Content`` on PS 5.1 reads CP1252 (not UTF-8) -> use
  ``[System.IO.File]::ReadAllLines($p, [System.Text.UTF8Encoding]::new($false))``.
- **#11**  ``ReadAllLines()`` returns a fixed-size array -> convert to
  ``List[string]`` before ``.Insert()``.
- **#13**  ``-Encoding utf8NoBOM`` is PS 7+ only; PS 5.1 ``-Encoding
  utf8`` writes a BOM -> use
  ``[System.IO.File]::WriteAllText`` with explicit
  ``UTF8Encoding($false)``.
- **#27**  PS ``-join $nl`` + ``WriteAllText`` drops the trailing empty
  array element -> append explicit ``\n`` per line; use
  ``AppendAllText`` per append, not ``-join`` + ``WriteAllText``.
- **#29**  Single-letter PS function names collide with built-in aliases
  (``r`` -> ``Invoke-History``) -> the alias wins, the body never runs
  -> use 3+ char verb-noun names (``ReadUtf8Lines``, ``AppendLine``,
  ``GrepLines``).
- **#30**  ``Get-Content -Raw`` on a large single-line file truncates
  through chat-paste -> diagnose from ``ReadAllBytes`` prefix, not
  pasted text.
- **#58**  ``py_compile`` on a 0-byte file passes silently -> assert
  content presence + size > threshold, not just syntax.
- **#61**  ``$null.Replace(...)`` in PS 5.1 silently returns ``$null``;
  ``WriteAllText(path, $null)`` creates a 0-byte file -> do file
  mutations in Python, not PS pipelines. Combined with #28/#49, a chain
  of "this should have stopped" errors led to a 0-byte file that
  ``py_compile`` accepted.
- **#63**  ``Tee-Object`` captures ANSI escape codes -> ``^...$`` regex
  anchors fail against output lines that actually do match ->
  use ``-match`` or strip ANSI (``-replace '\x1b\[[0-9;]*m',''``)
  before asserting.

### 2.5 Control flow and abort semantics

- **#12**  ``elseif`` / ``else`` on their own lines fail to parse in
  PS 5.1 -> must be one statement block.
- **#28**  ``throw`` at REPL top-level does NOT abort subsequent pasted
  statements -> wrap multi-step mutations in ``try { } catch { }``.
- **#49**  (re-confirmed session 27) ``return`` at REPL top-level does
  NOT stop the rest of a pasted block, even 20 lines long -> put aborts
  inside ``if`` gates or wrap in a function + call; bare ``return`` is
  advisory, not guaranteed.

### 2.6 Anchors and idempotent patchers

- **#14**  ``git diff --stat`` line counts are unreliable for gate
  assertions -> gate on file existence + claim lines, not ``+/-`` sums.
- **#24**  Template orphan scan must be forward (first ``templates/``
  occurrence) -> backward (last) matches nested paths incorrectly.
- **#37**  Anchor string typos are silent in review, loud in patcher
  (``count == 0`` fails) -> keep the count-based discipline; a
  partial-apply is worse than an abort. Session 27 ``UPDATEgress_events``
  typo was caught only because the count-verify discipline failed loud.
- **#51**  Anchoring on partial-line text is safe if the pattern is
  unique -> for multi-edit long lines, split opening + tail anchors;
  do not pin the entire long line.
- **#59**  Verify-migrate steps must exclude the migration-under-test
  by NAME, not ``LastWriteTime`` -> LastWriteTime false-positives on
  the exact file you are trying to verify (session 27: 0069 got
  matched, copied to ``.recon_40_verify_generated.py``, then deleted
  from ``versions/``).
- **#60**  Deleting ``.recon_*`` "cleanup" files without first verifying
  the primary file still exists is a trap -> always ``Test-Path`` the
  primary first. Combined with #59 this produced a 0-byte migration file
  (session 27).

### 2.7 Trap-log gate discipline

- **#22**  Never delete cited artifacts between trap-log gate and push
  -> keep logs until the commit is pushed.
- **#23**  Recovery commands must be inside ``if ($LASTEXITCODE -ne 0)``
  gates.
- **#52**  ``git add`` of a ``.gitignore``-matched path prints a
  warning but returns exit 0 -> after all adds, verify with
  ``git diff --staged --name-only`` that every intended file is
  present.
- **#53**  Patcher's ``sys.exit()`` must be *checked* by the caller
  -> a patcher that aborts doesn't help if the next step
  (``git commit``) proceeds anyway. Session 24 ``28121bb`` proved this
  the hard way.
- **#54**  Commit body that describes *intent* vs. *actual* staged diff
  is a trap-log violation -> mechanically compare body claims against
  ``git diff --staged --name-only`` and log file content. Session 26
  ``9e0b6be`` had 5 false claims; ``14ce2f5`` corrected.
- **#41**  NEVER write placeholder content (``NNNN passed``, ``M
  skipped``, ``<sha>``) into a ``WriteAllText`` command as if runnable
  -> session 26 lost the certified marker file AND truncated a
  3648-line handoff to 0 bytes from exactly this.
- **#42**  ``git restore <path>`` should be followed by content
  verification (``.Count``, first byte, first line), not just
  ``git status`` clean -> restored file can be present but structurally
  wrong if the on-disk state was truncated by an out-of-band
  ``WriteAllText``.

### 2.8 check_docs / migration-head ritual

- **#34**  ``check_docs`` gates only what it explicitly checks -> HEAD
  row, session blocks, Phase line in §15 are NOT gated. Adding a
  ``grep -c "^### Session NN shipped"`` to session-close ritual is
  overdue.
- **#35**  Triplicate §15 blocks pass ``check_docs`` but poison the
  handoff -> session 25 found a 3x duplicate from a bad paste; caught
  only by manual window dump during recon. Grep after each docs-close.
- **#38**  §15 State row can be stale even after session-close commits
  -> ``git log --format=%h -1`` must equal §15 HEAD row after each
  close.
- **#43**  ADR ref count changes (e.g. 56->54) can mean a doc lost its
  body -> check ``wc -l`` on tracked docs when a semantic count shifts.
- **#55**  Alembic's ``compare_server_default`` callback signature
  drifted between versions (docs say 5 args; installed version passes
  6) -> ``TypeError: ... takes 5 positional arguments but 6 were
  given`` -> prefer ``include_object`` (stable 5-arg signature for
  years) for object-level suppression.
- **#56**  Alembic autocombinators are called *inside* their own context
  -> signature errors surface as ``TypeError: ... takes N arguments but
  M were given`` with ``M = N + 1`` for the missing ``self``. Check the
  installed version's ``_user_<callback>`` call site, not docs.
- **#57**  SQL string typos in heredoc survive ``py_compile`` -> session
  27 ``UPDATEgress_events`` (missing space) parsed fine but PostgreSQL
  rejected it at ``db upgrade`` time. Review ``op.execute`` keywords
  character-by-character, or test on scratch DB first.
- **#62**  ``[State]`` is too loose (accepted a `0069` mention inside
  the §8 [40] closure note as proof the migration head was documented,
  even while L57 and §15 State row stayed at 0068). ``[Stale]`` is the
  check that actually catches this. Session-close ritual: **read both**
  ``[State]`` and ``[Stale]``, pipe ``check_docs`` through
  ``Select-Object -Last 25`` (or unfiltered), never ``-Last 15``
  (truncation hid the ``[Stale]`` block in session 27 docs-close).
  Session 27 ``04795db`` closed with `1 check(s) failed` visible but
  under-described due to truncation; ``300676b`` corrected.

### 2.9 Alembic / migration mechanics

- **#19**  Extracting functions to a new module needs a module-level
  import audit -> ``py_compile`` passes but bare ``random`` /
  ``datetime`` / ``Decimal`` raises at runtime.
- **#40**  ``Out-File -Encoding utf8NoBOM`` fails at parameter
  validation on PS 5.1 (only accepts ``utf8``, not ``utf8NoBOM``);
  ``-Encoding utf8`` writes a BOM -> for no-BOM, use
  ``[System.IO.File]::WriteAllText`` with explicit ``UTF8Encoding($false)``.
  Do NOT port PS 7 syntax into PS 5.1 fallback blocks.
- **#46**  Session-opener ``check_docs`` can pass despite
  ``.pytest-last-run.xml`` from last session's run being stale ->
  certified marker drives the state gate (session 25 fix); the XML is
  irrelevant to correct behavior. Do not chase phantom "XML is
  truncated" issues during recon.

### 2.10 Subprocess / test infrastructure

- **#45**  Testing "no app context" inside Flask test suite: physical
  absence impossible (fixture pushes context) -> monkeypatch the
  predicate (``flask.has_app_context`` -> ``False``) and prove
  delegation is skipped by making the delegated function raise if
  called. More stringent than physical absence.
- **#44**  ``except Exception: return False`` in ``feature_enabled``
  was masking "no app context" (a programming error for a Jinja global)
  not "no tenant" (legitimate degrade, handled by edition default) ->
  replace with explicit ``has_app_context()`` guard (session 26 [93]).
- **#48**  Full-suite invocations MUST include ``--timeout=300
  --durations=20 --junit-xml=...`` -> without ``--durations``, timing
  regression is undiagnosable from the log alone; without ``--timeout``,
  one hung test costs hours.
- **#50**  Tracked ``.pytest_*`` / ``.check_docs_*`` files disappear
  from worktree without git touching them (Windows Defender quarantine
  candidate; 3rd occurrence session 26; carried into debt [99]) ->
  ``git restore`` recovers; watch for recurrence, do not chase one-offs.

### 2.11 Cross-session safety

- **#25**  ``git checkout -- .`` does not restore untracked files
  deleted by ``Remove-Item``.
- **#36**  Porting a sanity check across file types requires
  re-evaluation -> ``compile(src, ...)`` on markdown aborts valid input.
  File-type-aware validators, or drop the check.

---

### 2.12 Session-30 additions (#64-#76) and session-log convention

- **#64**  Post-write assertions are verification, not protection. File
  is already on disk when they fire. For safety-critical writes, assert
  on CONTENT before ``target.write_text()``.
- **#65**  Line-count budget assertions diverge across counters
  (``.splitlines()`` vs ``Measure-Object -Line``). Use
  ``Measure-Object`` on the file for behavior gates.
- **#66**  Nested-quote levels in PS 5.1 (``"..."`` > ``$(...)`` >
  ``{ $_ -match '...' }`` > ``'...'`` with ``"`` inside) break at
  paste-time; parser enters ``>>`` continuation. Fix: use
  ``.ReadAllText()`` + ``.Contains()`` for exact-match checks.
- **#67**  After unhandled parse continuation, PS 5.1 can leak a
  subsequent line into a filesystem object whose name is a command
  fragment. Cosmetic; delete before ``git add -A`` territory.
- **#68**  Anchor strings reconstructed from prose get typos.
  Count-verify catches cleanly — patcher aborts, zero file damage.
- **#69**  ``[State]`` + ``[Stale]`` do NOT catch all doc drift. The
  pattern "last full-suite verified session X (see .pytest_full_N.log)"
  can stay stale forever. Session-close ritual: grep for "last
  full-suite verified" and verify it names the CURRENT session + log.
- **#70**  ``[99]`` eats BOTH tracked and untracked artifacts from prior
  checkpoints. Session 29 lost 17 tracked + 1 untracked. Time-trigger
  hypothesis (per-file age) tested and disproven.
- **#71**  Patterns inside ``-SimpleMatch '...'`` arrays cannot contain
  either quote character. Workaround: separate ``$var = '...'``
  assignments, or ``.Contains()``.
- **#72**  ``matplotlib.lines.Line2D`` (returned by ``ax.plot()``)
  accepts only line-specific kwargs. Patch-specific kwargs (``fill``,
  ``facecolor``, ``edgecolor``, ``boxstyle``) raise
  ``AttributeError``. Use ``matplotlib.patches.Polygon`` /
  ``FancyBboxPatch`` / ``FancyArrowPatch`` for shapes; ``ax.plot()``
  only for lines between points.
- **#73**  Variable expansion applies to *bare* arguments, not just
  ``"..."`` strings. Any ``$`` inside a bare path/glob is treated as
  variable syntax. ``git rm path/~$foo.docx`` silently becomes
  ``path/~.docx``. Fix: wrap in **single quotes**
  (``git rm 'path/~$foo.docx'``) — single quotes are literal in PS 5.1.
- **#74**  ``git commit -F body.txt`` will commit whatever body.txt
  contains, including placeholder markers. Post-commit verify:
  ``git log -1 --format=%B`` must not contain ``<``, ``TODO``,
  ``PASTE``, ``FIXME``. Amend is cheap; verify before considering
  shipped.
- **#75**  When supplying ``-F``-based commit bodies, paste the FILLED
  body verbatim, not a placeholder-with-instructions. Split into
  fill -> verify -> run if a placeholder is unavoidable.
- **#76**  "Clean shell" for full suite = clear **``FLASK_ENV`` and
  ``DATABASE_URL`` only.** Do NOT clear ``TEST_DATABASE_URL`` —
  required by
  ``tests/architecture/test_migration_chain.py::test_fresh_migration_chain_applies``
  and by ``test_schema_matches_migrations.py`` (which skips 4 tests
  without it). Clearing all three produces 1 error or skews totals
  from 2599/4 to ~2595/8.

- **#77**  ``return`` inside an ``if`` block at the top-level interactive
  PS 5.1 prompt does NOT abort subsequent pasted lines; it only exits
  the block. Paste-safe abort requires ``throw`` (halts the statement
  stream) or a flag-and-check pattern on each subsequent write.
  Refinement of #28/#49: a ``Contains()`` pre-check that fails still
  lets the patcher write, because ``return`` doesn't stop the paste.
- **#78**  Section-header greps must include the target subsection
  range. ``Select-String '^## |^### 2\.10'`` missed the pre-existing
  ``### 2.11 Cross-session safety``, so inserting "at 2.11" produced a
  duplicate header. When appending to a numbered series, grep the full
  set (``'^### 2\.\d+ '``), not just the last known number.
**Session log convention** (new, session 30):

- Each session gets ``docs/sessions/YYYY-MM-DD_session_NN.md``.
- Created once per session, **never patched after close** (avoids
  ``[Stale]`` gate risk).
- Role split:
  - **Session log** = immutable historical record (state, work,
    gotchas, decisions, blocked items).
  - **``docs/23_handoff.md``** = mutable current state (state block,
    debt ledger, artifacts list).
- Session log cites ``23_handoff.md`` for current state; handoff does
  **not** cite session logs (breaks circular staleness).
- ``check_docs`` ``[Docs]`` gate scans ``docs/*.md`` (non-recursive) —
  ``docs/sessions/`` is deliberately exempt. No whitelist needed.
- Template: ``docs/sessions/2026-11-13_session_30.md`` — copy for N+1.
## 3. Session-close runbook

Run in this order, at session close, every session.

### Before the final suite

1. ``Remove-Item Env:FLASK_ENV, Env:DATABASE_URL`` (both must be empty)
2. Confirm ``TEST_DATABASE_URL`` is set (only)
3. ``git status`` clean; ``git log --oneline -1`` matches expected HEAD

### Full suite

4. ``python -m pytest -q --timeout=300 --durations=20 --junit-xml=.pytest_full_NN.xml 2>&1 | Tee-Object -FilePath .pytest_full_NN.log``
5. Confirm exit 0; count matches baseline + expected additions

### Cert write (only if green)

6. ``[System.IO.File]::WriteAllText(".pytest_certified_summary.txt", "NNNN passed, M skipped\n", [System.Text.UTF8Encoding]::new($false))``
7. Replace NNNN / M with **real** numbers from step 5. Never placeholders.

### Handoff docs-close patch

8. Anchor EVERY state field that can advance: **HEAD, migration head,
   tests certified, phase** -- all four need their own anchor. Session
   27 missed the last one and required a fix-forward.
9. Run patcher; verify all anchors + ``validate()`` pass
10. ``check_docs`` piped to ``Select-Object -Last 25`` (or unfiltered);
    verify BOTH ``[State]`` AND ``[Stale]`` blocks
11. If ``[Stale]`` fires: classify each ref -- historical -> add
    ``(superseded)`` qualifier; current -> update to actual head

### Trap-log gate (both stages)

12. On-disk: ``Test-Path`` every cited artifact
13. Staged: ``git diff --staged --name-only`` must contain every
    staged-cited artifact; unchanged-in-HEAD cited artifacts pass with
    ``HEAD-OK`` (do not over-flag as session 26 did)

### Commit + push

14. ``git commit -F file.txt`` (never ``-m '...'`` with special chars)
15. Verify commit body matches actual staged diff -- if body claims X
    and diff does not contain X, corrective commit required
16. ``git push origin main``
17. Confirm ``origin/main`` advanced; final ``check_docs`` green

---

### 3.10 Phase-close ritual (from [84], closed 2026-11-13)

A phase may be tagged CLOSED **only** after:

1. Full suite green in a **daytime** window (Kampala 08:00–18:00).
2. `.pytest_certified_summary.txt` matches the run's summary.
3. Full-suite log committed or referenced in handoff §9.
4. `check_docs` 10/10 green.

Rationale: [84] — session 22 (2026-11-06) tagged Phase 10.5a close based
on subset verification inside the 00:00–03:00 forbidden window. First
authoritative daytime run (2026-11-07) surfaced [83] + 5 test-harness
failures that subset runs had masked. Nighttime windows were retired
after 10.7's UTC normalization; daytime green is now the standard.

Enforcement: `.pytest_certified_summary.txt` and `check_docs` are checked
by the session-close ritual. Phase-close additionally requires the commit
body to cite the run log path.

## 4. Cross-session invariants

- ``.pytest_certified_summary.txt`` is **tracked** -- it carries the
  certified truth across sessions. Never gitignore it.
- ``.pytest_full_NN.log`` and ``.pytest_full_NN.xml`` are
  **force-added** -- ``.gitignore`` excludes ``.pytest_*`` patterns, so
  ``git add -f`` is required for evidence-of-cert.
- Session-numbered docs-close commits are **one per session close**,
  not one per debt. Corrective commits are ``fix(docs):`` prefixed.
- The trap-log rule (handoff §9) is **live**: every commit body must
  cite on-disk artifacts at declared paths.

---

## 5. Cross-references

- Handoff §5 (Verify current state): canonical session-opener commands
- Handoff §8 (Debt ledger): [98] (test_sod_retirement env-coupling) --
  the 8h31m full-suite root cause
- Handoff §8 (Debt ledger): [99] (tracked-artifact disappearance) --
  the recurring mystery
- Handoff §9 (Trap-log rule): the mechanical gate the runbook enforces
- Handoff §15 (Handoff summary): where §15 State lives
- ``docs/audits/audit_40_2026-11-07.md``: Alembic-specific gotchas from
  session 21

---

*Last updated: 2026-11-13 session 30. Supersedes the scattered §8 pipe
entry and inline handoff §X references.*


---

## 2.13 Test isolation and reproducibility (#104, #106, #107, #110, #111, #112, #113)

#104 RLS blind on raw SQL in dev.
     A raw SELECT COUNT(*) FROM members WHERE tenant_id=... on
     create_app('dev') with no tenant context returns 0 even when
     members exist -- RLS filters the tenant-scoped rows. Fix: use
     ORM in tests (auto-scoped in test context), or explicitly call
     set_tenant() + SET LOCAL app.current_tenant before raw SQL.
     Manual verification in s48 read members:0 until ORM path used.

#106 Fixture provisioning vs autouse wipe.
     When a test's tenant fixture calls ProvisioningService.create(),
     the path may seed reference/catalogue tables (governance:
     BOARD, SUPERVISORY, VETTING, CHAIR, TREASURER, MEMBER). The
     autouse per-function wipe runs BEFORE the test body, so the
     FIRST test in a file sees provisioning-seeded rows; subsequent
     tests see wiped state. First-test-only PK violations on
     reference tables are the tell. Fix: make helper seeders
     idempotent (query-then-insert), or provision without side-effect
     seeds.

#107 "Pre-existing flake" is not "pre-existing test".
     Verify via git stash before blaming a new patch. Same failure
     with patch stashed -> pre-existing bug now surfacing. Different
     failure -> investigate. Stash-proof took 30s in s49 and
     prevented an hour of wrong-path debugging.

#110 Partial-unique index trip on multi-row test seeds.
     ix_governance_members_active_unique is (tenant_id, body_code,
     person_user_id) WHERE status='ACTIVE'. A test helper hardcoded
     body_code="BOARD", person_user_id=1; second insert in same test
     collides. Fix: keyword-extend the helper and pass distinct
     body_code (or person_user_id) for the second seed.

#111 Full-suite green != focused-file green.
     A passing full-suite at SHA X does not guarantee any individual
     test file will pass in isolation at SHA X, especially when the
     file spawns subprocesses or reads dev-DB state. "Targeted tests
     green" must mean the file plus immediate dependency set;
     "full suite green" is a separate gate. Never infer one from
     the other.

#112 Subprocess-invoking tests inherit parent DATABASE_URL, not
     TEST_DATABASE_URL.
     Same family as #104 (dev-DB state is not test state). Tests
     that call subprocess.run(["flask", ...]) inherit os.environ
     unless they explicitly set env=. Session-opening sets
     DATABASE_URL=sacco_dev; subprocess-invoking tests must override
     env["DATABASE_URL"] = env["TEST_DATABASE_URL"] explicitly.

#113 Cert at SHA X is not reproducible from a focused run of a
     subset at SHA X.
     Corollary of #112. Before relying on the previous cert as a
     safety net, verify at least one previously-green file that
     spawns subprocesses or reads dev-DB state; if it fails in
     isolation, the cert was environment-dependent.

## 2.14 AST, regex, and code inspection (#95, #96, #97, #98, #99, #101, #102)

#95 AST extraction preserves source verbatim; verbatim is not
     correct across packages.
     Inline "from .X" in app/cli.py (= from app.X) must become
     "from ..X" in app/seeds/Y.py. AST extracts find; the extract
     script must rewrite indented function-body imports. Module-level
     HEADER imports stay 1-dot (from ._common is correct in
     app.seeds.*).

#96 import-green != call-green.
     "from app.seeds.tenants import create_tenant" passes without
     executing the function body; an inline ModuleNotFoundError
     hides until called. Post-extraction commits must include a test
     that CALLS the extracted functions, not just imports them.

#97 Regex [^.] matches whitespace and newlines.
     A "no double-dot" guard using ^\s+from \.\.[^.] will false-
     positive on docstrings/comments containing "from .. " at line
     start. Print the match, don't abort. Real validator is
     compile() + behavior tests, not span cleanliness.

#98 \s+ matches newlines and form-feeds, not just horizontal
     whitespace.
     A regex like ^(\s+)from \.(?!\.) will match module-level
     "from ..extensions" because "\n" is \s. Use [ \t]+ when you
     mean indentation, not \s+.

#99 name-scan != import-scan.
     Text-search for a helper name in test files produces false
     positives on LOCAL function definitions with the same name
     (test_ussd_handler.py defines its own _seed_savings /
     _seed_shares). AST check: walk test AST, look for
     ast.ImportFrom with node.module == 'app.cli' and alias.name
     in targets.

#101 Extraction from nested scope needs dedent.
     s46 moved module-level functions (col-0 -> col-0). s47's
     [92c-b] moves functions nested inside register_cli (4-space
     indent -> target module col-0). Verbatim extraction fails AST
     parse with "unexpected indent". Fix: strip exactly N-space
     indent where N = source nesting depth. Verify post-dedent by
     (a) first non-blank line at col-0 with expected decorator,
     (b) AST parse succeeds.

#102 Log preamble pollutes grep.
     flask CLI output interleaves "app.core.security.startup_checks"
     log lines before the actual Help text. A loose grep like
     'accrue|post' matches "postgres" in the preamble AND "posture"
     in security info. Fix: anchor grep with '^  (name)\s'
     (2 spaces indent = Commands section, excludes preamble).

## 2.15 Commit and git workflow (#100, #103, #109)

#100 Push only at chunk boundary, not at chunk commit.
     Amend is safe only for local-only commits. Fixup-at-chunk-
     commit works only if the chunk was not yet pushed. Pattern:
     commit-per-chunk is local; push-per-session at doc-close.

#103 Commit message line-count approximations acceptable.
     C5 message said "~105 -> ~75" when actual was 78. The "~"
     hedge is in the message text (not a claim of precision). Not
     worth amending -- session log documents actual numbers.

#109 Red-test commit.
     A feat commit landed with 2 failing tests; required
     git reset --soft HEAD~1 + retry. Commit gate must treat
     "targeted tests green" as a hard precondition on the commit
     command, not a checklist tail. Failure mode: pytest output is
     in the same terminal buffer as the commit command; easy to
     miss at the tail.

## 2.16 Shell syntax and redirection (#114, #117, #119, #120)

#114 PowerShell treats < in command args as redirection.
     python script.py <C3> fails with "The '<' operator is
     reserved for future use" before the tool runs. Convention:
     never encode placeholders in angle brackets in PS-facing
     commands. Use bare values ($c3 = "abc1234"), shell variables,
     or __UPPER__ placeholders.

#117 exit in an interactive PowerShell session kills the terminal.
     Every branch of a paste-in block that ends with exit 1 will
     close the terminal on error. Use throw "msg" (catchable;
     prints red error; returns to prompt) or Write-Error
     -ErrorAction Stop. Never exit in a paste-in block.

#119 In interactive PowerShell, if/elseif/else on separate lines
     paste as separate statements.
     elseif and else fail with "command not found". Use
     single-line: if (X) { Y } elseif (Z) { W } else { V }, or wrap
     in a script file. Bug hit s51: elseif failed, $seol was unset,
     -join with $null produced one giant concatenated line.

#120 -SimpleMatch disables regex.
     Select-String -Pattern '^#117 ' -SimpleMatch treats ^ as a
     literal caret, not "start of line". If you mean "line start",
     omit -SimpleMatch. If you mean "literal text", use it but
     don't include regex metacharacters.

## 2.17 File I/O and EOL handling (#115, #116, #118)

#115 Handoff S15 state block carries current SHA in three places.
     Header "**Last updated ... HEAD `<sha>`**", "| HEAD | `<sha>` |",
     and "| Tests (certified) | ... at <sha> |". A docs-close +
     fill-script pair must cover all three. Before writing a fill
     script, grep the handoff for the parent SHA and enumerate
     every hit.

#116 check_docs does not validate that "| HEAD |" matches
     git rev-parse HEAD, nor that placeholder tokens are resolved.
     Green check_docs != clean handoff. Verify SHA consistency
     separately via Select-String; the check_docs [State] and
     [Stale] checks are narrower than they appear.

#118 Multi-line .Replace() patterns in PowerShell must match the
     file's EOL.
     A pattern built with backtick-n (LF, 0x0A) will not match a
     CRLF file (0x0D 0x0A). ReadAllText preserves disk EOLs
     exactly. Mitigation: split multi-line replace targets into
     single-line pairs, or detect EOL first via
     [regex]::Matches(content, CRLF).Count.

## 2.18 Write-safety and canary discipline (#105, #108)

#105 Canary must run BEFORE write, not after.
     A canary that writes-then-checks-then-exits-on-error does not
     undo the write. Pattern: build content in memory, verify,
     write only if clean. Applied in s48's decision-file fix.

#108 Canary-fix iteration bug: (index, ord) tuples need the right
     comparison form.
     bad = [(i, ord(c)) for i, c in enumerate(src) if ord(c) > 0x7F]
     then "for i, cp in bad:" gives cp as int. Do NOT use ord(cp)
     (TypeError). Also: check_docs does NOT scan session logs for
     mojibake -- only handoff.md. Enforce ASCII in the write path,
     not via check_docs.

## 2.19 Backlog: #79-#94 (source text unreconstructed)

The following gotcha numbers are referenced in session-opening
blocklists and handoff section-8 pipe rows, but their full text was
not captured in any surviving session log. They require
reconstruction from memory or from a separate audit before they can
be added as proper section-2.x entries.

- #79-#91 (13 gotchas, sessions 30-45). One-liner retained from
  session-50 kickoff: extraction, dedent, import-green-vs-call-
  green, name-scan-vs-import-scan, push-at-chunk-boundary applied
  across s44-s45 CLI split work. Full text lost.
- #92-#94 (3 gotchas, sessions 44-46 boundary). Referenced in s46
  log as preceding-session gotchas. Full text lost.

Action for s52+: either (a) reconstruct from memory in a dedicated
30-min session, or (b) leave as backlog and rely on the substantive
gotchas in section 2.13-2.18 which cover the same territory in more
detail.

*Last updated: 2026-11-15 session 51. Consolidated #95-#120 into
section 2.13-2.18 (26 gotchas with full text); section 2.19 lists
#79-#94 as stub-backlog (source text lost; reconstruction deferred).*


## 2.20 Session 75 traps ([111b] arc, 2026-11-23)

Five traps plus one positive-pattern note, all from the [111b] arc.

- **Backtick-hash adjacency inside a PowerShell here-string is split by
  the paste handler**, even mid-text, not just at column 0. The sequence
  ` # ` inside a commit body became three physical lines in the buffer.
  Mitigation: build every hash via `$H = [char]35`; never emit a literal
  hash in a paste buffer.

- **Out-File -Encoding utf8 in Windows PowerShell 5.1 emits UTF-8 WITH
  BOM** (U+FEFF). Subsequent `python -c ast.parse(open(..., encoding='utf-8'))`
  fails with 'invalid non-printable character U+FEFF' on line 1.
  Mitigation: `[IO.File]::WriteAllText($path, $s, [Text.UTF8Encoding]::new(False))`
  for any file a Python parser will read. Or read with `encoding='utf-8-sig'`.

- **`git commit -m` with a here-string body containing quote characters
  is paste-unreliable.** The paste handler may split the message so git
  receives multiple pathspecs instead of one string. No commit is produced
  (safe failure), but the leftover `$bodyPath` file can then be reused by a
  subsequent `--amend` against stale content. Mitigation: write body via
  `[IO.File]::WriteAllText` and use `git commit -F <file>` / `git commit --amend -F <file>`
  exclusively.

- **Interactive PowerShell `throw` terminates the current statement only;**
  subsequent statements in the same paste still execute. A failed gate
  inside a paste does not stop later cleanup. Mitigation: wrap multi-
  statement edits in a `function` or `try/catch` that re-throws; place
  cleanup inside the catch.

- **Stale `$body` / `$bodyPath` from a previous paste can fire `--amend`
  against wrong content.** PS session variables persist across pastes.
  If `$body` assignment fails (e.g. here-string header parse error), later
  `--amend -F $bodyPath` can silently amend using the OLD body file.
  Mitigation: set `$body = $null; $bodyPath = $null` at start of every
  block; scope both inside a function so they do not inherit session vars.

- **Positive pattern: empty-cached-diff gate** (record as design, not trap).
      if (-not (git diff --cached --stat | Select-String 'files? changed')) {
          throw 'EMPTY staged diff -- abort'
      }
  Fired correctly in s75 when `git add docs/` staged nothing. Pair with
  `$LASTEXITCODE` check on `check_docs.py` so silent pass-through cannot mask
  a real failure.

## 2.21 Sessions 76-79 traps ([111c] arc, 2026-11-24)

Eight traps from the [111c] cleanup arc (sessions 76-79). Distinct
from section 2.20 paste-handler traps: these are PowerShell
variable semantics, regex-on-CRLF, ruff-auto-fix-in-ORM, and
push-under-Stop classes.

- **`$H` and `$h` are the same variable in PowerShell.** Variable
  names are case-insensitive. `$H = [char]35` followed by
  `$h = git rev-parse` in the same scope silently overwrites the
  hash char with a SHA. Result: .gitignore comments that read
  `0f2b85f vsla_mobile: ...` instead of `${H} vsla_mobile: ...`
  (session 78).
  Mitigation: use distinct multi-character names -- `$Hash` for
  hash char, `$headSha` for commit SHAs, `$le` for line ending.

- **`(?m)^foo/$` in PowerShell `-match` fails on CRLF files.** The
  anchor lands before LF but the preceding character is CR, so it
  does not land after `foo/`. Verification against a CRLF file
  with `-match '(?m)^foo/$'` returns $false even when `foo/` is
  present (session 78).
  Mitigation: verify by line iteration -- `[IO.File]::ReadAllLines`
  and compare each line with `-ceq`, OR append `\r?$` to the regex
  so it tolerates an adjacent CR.

- **`-notmatch` on an array filters elements; it does not return a
  boolean.** `$arr -notmatch 'X'` returns the elements of `$arr`
  that do NOT match `X`. A non-empty result is truthy, so a check
  like `if ($staged -notmatch 'docs/')` throws even when `docs/`
  IS in the array -- because other elements never matched
  (session 78).
  Mitigation: use `-contains` / `-notcontains` for exact-membership
  checks. Reserve `-match` / `-notmatch` for strings, not arrays.

- **Backslash is not an escape in PowerShell double-quoted
  strings.** `foo\"bar` does not contain a quote; the string
  terminates at the first embedded double quote and the rest is
  parse-error garbage. In a paste this shows up as `Unexpected
  token` on a line that looked fine (session 78).
  Mitigation: use single quotes for any string with embedded
  quotes, or construct quotes via `[char]34`. For Python-source
  snippets embedded in PowerShell, prefer single-quoted outer.

- **`ruff E712 --unsafe-fixes` produces SQLAlchemy-invalid code.**
  Auto-fix converts `col == True` to bare `col`, and `col == False`
  to `not col`. Inside a SQLAlchemy `.filter(...)` call, bare `col`
  is accepted but `not col` invokes `bool(Column)` which SQLAlchemy
  raises `TypeError` from at query-construction time. The
  generated code parses and passes `ruff check` but raises at
  runtime (session 79).
  Mitigation: never trust `--unsafe-fixes` for E712 on ORM
  columns. Hand-apply `.is_(True)` / `.is_(False)` matching the
  existing codebase idiom. Reserve E712 auto-fix for genuine
  boolean Python values only.

- **Assertions on `ruff --fix` output must be semantic, not
  syntactic.** Ruff formats rule-closures multiple valid ways --
  e.g. SIM103 may emit `return not (X)` on one line, wrap it
  across lines, or write the guard clauses longhand depending on
  surrounding context. A syntactic assertion like "count of
  return-not-getattr equals 1" fails against a correctly-fixed
  file (session 79 attempts 2-4).
  Mitigation: assert three independent invariants -- (a) absence
  of the antiform pattern (count == 0); (b) presence of the intent
  data (guard dict still referenced); (c) structural check
  (function still contains the right number of decision points).
  Do not assert on formatting idioms.

- **`git push 2>&1 | ...` under `$ErrorActionPreference = Stop`
  pre-throws on stderr success messages.** Git writes "Everything
  up-to-date" or "To https://..." to stderr even when the push
  succeeds with exit 0. Piping `git push 2>&1` into
  `ForEach-Object` turns that stderr line into a terminating
  NativeCommandError and `$LASTEXITCODE` is never checked
  (session 79).
  Mitigation: never pipe `git push`. Call it plain, then check
  `$LASTEXITCODE`. Wrap the call in a temporary
  `$ErrorActionPreference = Continue` block if the caller needs
  Stop elsewhere in the function.

- **Any `SaveLines`-style helper must append a trailing newline.**
  `$content = ($lines -join $nl)` where `$nl` is LF produces a file
  that parses but fails ruff W292 (missing-newline-at-end-of-
  file). One batch that writes 7 files with `SaveLines` produces
  7 new W292 residuals at once (session 78).
  Mitigation: trim trailing whitespace from the joined body then
  append exactly one line-ending:
    `$content = (($lines -join $nl).TrimEnd() ) + $nl`
  Never trust a bare join without an explicit terminator.

*Sources: docs/sessions/2026-11-23_session_76.md,
docs/sessions/2026-11-23_session_77.md,
docs/sessions/2026-11-24_session_78.md,
docs/sessions/2026-11-24_session_79.md.*

## 2.22 Sessions 80-83 traps (Phase B arc, 2026-11-24)

Eleven traps surfaced during the Phase B editions-extraction
arc (B.1-B.4 across sessions 80-83). Grouped by pattern: PowerShell
gate-assertion precision, in-place surgical file edits, and
delegation to authoritative tooling (ruff, ast) over reimplementation.

- **`-match` is case-insensitive substring, not word-boundary.**
  PowerShell `-match` behaves like SQL `ILIKE`, not `LIKE`:
  `'get_label_defaults' -match '_DEFAULTS'` returns True because
  `_defaults` is a case-insensitive suffix. A "check identifier X is
  absent" guard written with `-match` silently passes when X appears
  inside unrelated lowercase constructs. Session 82 threw a spurious
  "stale references" error on correct code this way.
  Mitigation: use `-cmatch` for case-sensitive absence assertions, or
  combine `[regex]::Escape()` with `-cmatch` to eliminate both
  case-folding and regex-metacharacter surprises.

- **Preflight gate assertions must match script output, not briefing
  prose.** Session 80 preflight asserted `-notmatch '10/10'`
  against `check_docs.py` because the briefing described the state as
  "10/10". The script actually emits `All checks passed.`, runs 12
  checks not 10, and lives at `ops/scripts/check_docs.py` not
  `scripts/`. Fully-green repo, aborted preflight.
  Mitigation: before writing a preflight assertion for a script, run
  it once and copy the actual success string and exit code verbatim.
  Never transcribe from session notes or briefing prose.

- **Line-array writers must emit a blank line between module
  docstring and first import.** Every Python file the writer creates
  needs a blank line after the module docstring before the first
  `from` import. Omitting it produces syntactically valid code that
  fails `ruff format --check`. Session 80 B.1 recovery cost one
  format round.
  Mitigation: include the blank line in every writer line-array, or
  (cheaper long-term) always follow the write with `ruff format
  <file>`. The formatter is the authority on layout.

- **Never blind `.Replace()` on mixed-content prose files.**
  `docs/23_handoff.md` mixes a live "current state" table with
  per-session historical rows. A whole-file replace of
  `2673 passed` -> `2676 passed` corrects the current row but
  falsifies history rows where 2673 was true. Worse:
  `check_docs.py` only validates substring presence, so corrupted
  history passes all 12 checks silently. Session 80 recovery cost
  one commit.
  Mitigation: anchor edits to the row's surrounding text, or assert
  occurrence count equals expected before replace. Never assume "this
  number appears only where I want to change it" in a document that
  also contains historical records.

- **Commit helper must re-run gates before `git commit`.**
  PowerShell does not halt a sequence of typed commands when a
  function throws. Session 80: `Test-S80B1` threw on ruff residuals;
  user typed `Send-S80B1Commit`; that function had no gates; a
  ruff-dirty commit landed on `main` and required a follow-up fix.
  Mitigation: every commit helper re-runs all its gates (ruff check,
  ruff format, full-suite log tail) immediately before `git commit`.
  The gate is the linter, not the caller.

- **"Add N tests" and "cert unchanged" are mutually exclusive.**
  Session 80 brief said "add 3 tests" and "full suite must stay
  2673/4". Both cannot be true. The cert must be bumped and the
  handoff test-summary row updated in the SAME commit that adds the
  tests, or the next preflight trips `[State] test summary` on a
  fully green repo.
  Mitigation: adding tests requires same-commit
  `.pytest_certified_summary.txt` update plus handoff test-summary
  row update. No exceptions.

- **Import-insertion heuristics must use Python `ast`, not line
  greps.** Session 81 writer failed at "find insertion point" because
  the target file used relative imports (`from ..registry import`)
  which `^from\s+app\.tenants\.` cannot match. Fix: `ast.parse()` and
  read the last Import/ImportFrom node's `end_lineno`.
  Mitigation: any "insert after the last import" or "extract this
  node" operation uses `ast`. Line heuristics fail on relative
  imports, parenthesised multi-line imports, and TYPE_CHECKING blocks.

- **Never hand-sort imports in PowerShell - delegate to `ruff check
  --fix`.** isort via ruff is the authoritative sorter. A hand-ordered
  insert will disagree with `ruff check` on `TYPE_CHECKING` imports,
  redundant-alias re-exports, or line-length thresholds. Session 81
  cost one recovery round.
  Mitigation: write the new import at any safe location, then `ruff
  check --fix <file>` immediately. The formatter is the authority;
  reproductions are wrong.

- **Cycle-avoidance when adding a re-export at a public boundary.**
  B.2 (s81): moving `FLAG_DEFAULTS_BY_EDITION` to `flags.py` created
  `editions/__init__ -> registry -> flags` if the dispatcher kept its
  old import path. B.3 (s82): moving `member_labels._DEFAULTS` to
  `labels.py` created `member_labels -> editions/__init__ ->
  member_labels`. Two cycles, same fix-shape.
  Mitigation: the new dispatcher (`editions/__init__.py`) imports from
  the leaf module (`flags.py`, `labels.py`) directly, not through the
  re-export. Dependency direction: `dispatcher -> leaf` only.

- **Surgical insertions into multi-line Python expressions require a
  `ruff format` pass afterward.** B.4 (s83): inserting a one-line
  `FileSystemLoader` into a multi-line `ChoiceLoader([...])` produced
  code `ruff format --check` refuses because the trailing-comma
  layout disagrees with ruff's multi-item collection rule (each item
  on its own line, trailing comma). Same class as the missing
  docstring blank line.
  Mitigation: any PowerShell writer that touches a multi-line Python
  compound expression (function call, collection literal, dict
  literal) runs `ruff format <file>` after writing. Always.

- **Don't guess Flask config names in smoke tests.** B.4 smoke test
  `create_app("testing")` threw KeyError - the app's config_by_name
  dictionary has no "testing" key. Failure was benign (the pytest
  suites create a real app with the correct config and pass), but
  aborted the writer's cleanup steps.
  Mitigation: use `jinja2.Environment(FileSystemLoader([path]))`
  directly to verify template resolution - it needs no app context.
  Prefer that over `create_app(name)` in smoke checks.

*Sources: docs/sessions/2026-11-24_session_80.md (if present);
sessions 80-83 reconstructed from `docs/23_handoff.md` Phase B rows
(appended in B.7a at `e013cc9`).*



## 2.23 Session 87 traps (Phase 13a [113]+[114] close arc, 2026-11-24)

- **.NET `Replace(Char, Char)` overload.** `"abc".Replace("a", "b")` in PowerShell binds to the Char overload, replacing individual characters not substrings. `"abc".Replace("ab", "xy")` silently no-ops. Cast both args to `[string]`: `.Replace([string]$old, [string]$new)`.

- **Numbered markdown lists are paste-poison.** A pasted `1. ...` is parsed as a numeric literal followed by `.`. The console may throw or silently misparse. Write bullets into a here-string or a `[string[]]`; never paste as raw input.

- **Strict `-eq` count checks break against a mental model.** s78 assumed 13 bare `#` in ADR-0060 from a code read; actual was 6. Split-then-count, assert on the actual integer, never predicted. Correction belongs in the diagnostic, not the guard.

- **`check_docs` passing is not markdown semantic correctness.** ADR-0060 cleared 12/12 with a broken heading hierarchy. Do not treat as semantic validation. Hand-inspect heading levels when editing markdown.

- **Speculative debt closure — gate CLOSED on writer success evidence.** Do not write `CLOSED` in the handoff based on phase-end arrival. Gate on: file diff present, test count matching, `git status` clean of the corresponding file. s86 wrote a speculative `[114] CLOSED` when the writer threw before writing; recovery needed a follow-up commit (9400aab).

- **`IndexOf` on CRLF misses LF-anchored patterns.** `[IO.File]::ReadAllText` preserves CRLF. `$content.IndexOf("...`n")` returns `-1` on `...\r\n`. Normalize the file to LF before edits (`-replace "\r\n", "\n"`) or match content without terminators.

- **`Select-String -Recurse` removed in PowerShell 7.** Use `Get-ChildItem -Recurse -File | Select-String`, or wildcard `-Path`. Windows PowerShell 5.1 syntax is not pwsh 7 syntax.

- **Only gate preflight on `$LASTEXITCODE` + `All checks passed.`** `check_docs.py` colorizes output with ANSI escapes (`ESC[32m`), so anchored regex `(?m)^\[Fact\]` returns 0 matches on colorized lines. Do not gate on cosmetics. The exit code and final summary line are the contract.

- **Stale CRLF diagnosis across sessions.** s86 recorded `app/seeds/vsla.py` as CRLF-and-broken-IndexOf. s87 read the same file as LF-only. Normalize-to-LF-before-edit remains correct; historical diagnosis does not. Re-run EOL recon per session.

- **Handoff HEAD field can silently drift.** `check_docs [Head]` validates only that the field is reachable in the last 10 commits — not that it equals `git rev-parse HEAD`. Observed s87: handoff head `76d2eb4`, actual head `9400aab`. Bump the field at session close.

- **Definition ≠ execution for cleanup/rollback functions.** `function New-Clean { ... }` alone performs no side effect. A subsequent guard depending on the cleanup having run will pass or fail incorrectly. In any paste where a function must mutate state, invoke it in the same paste, immediately after definition, before any dependent assertion.

- **Anchor ambiguity — escalate to provably-unique.** A single-line anchor may have count>1 across sibling tests. Two-line anchors can also have count>1. Escalation ladder: single → two-line → multi-line including a call site or fixture boundary (`cs.attach_to_loan(...)`, `db.session.add(...)`). Count must be 1 at every rung before write. Cost: two failed writes in s87 trying width 1 then 2 before landing on 5-line.

- **Post-write `N == 1` checks are contextual, not absolute.** When the inserted string legitimately exists in sibling code, `[regex]::Matches(insert).Count -eq 1` falsely fails. Correct pattern: (a) `anchor+insert` count was 0 pre and 1 post, (b) `anchor` count was 1 pre and 1 post (anchor preserved), (c) `insert` count was pre+N post. All three simultaneously.

- **Sibling-count predictions from code review are unreliable.** s87 briefing predicted 1 sibling `assert result["errors"] == []`; actual 4. The invariant `post = pre + 1` is the authority regardless of the reviewer guess. The writer reads `pre` at recon time; data beats prediction.

- **Reference patterns are structural; handoff notes are contractual.** `[113]` handoff said "2 tests + caplog assertion" pointing at `test_fine_sms_enqueue.py:285`. The reference shows `patch.object` + no-propagation + no-outbox — **no caplog**. The reference answers how to patch; the handoff row answers what to additionally assert. Honor the contract and pick implementation based on robustness (direct handler beat caplog because `configure_logging` clobbers root handlers).

- **Paste-level fault boundary — outer wrapper, not inner.** Multi-step chains (`Writer; Verifier`) must be wrapped in an outer function declaring `$ErrorActionPreference = 'Stop'` before invoking anything. Inner `Stop` does not prevent the outer paste scope from continuing if a throw unwinds through the outer. Only the outer wrapper is the boundary. Generalizes the §5 rule: it is not enough for statements to be wrapped; the fault boundary must be the outermost function.

- **Ruff "1 file reformatted" is expected intermediate, not failure.** Appending raw strings may make `ruff format` report reformatting — that is ruff doing its job. Final gate: `ruff check` exit-0 + `ruff format --check` exit-0 on second pass. Do not gate on the intermediate "reformatted" line.

- **Full-suite verification gates on parsed counts, not string equality.** Pytest summary format includes nondeterministic warnings count. Match with `^(\d+) passed,\s+(\d+) skipped` and assert on the two integers. Otherwise a harmless warnings summary causes false gate failure.

- **Untracked log/XML artifacts from suite must not be staged.** `.pytest_full_87.log`, `.pytest-last-run.xml`, scratch commit-message files. Commit commands use explicit path lists, never `git add -A` or `git add .`. Remove scratch commit-message files after their commit lands.

- **`git push` writes to stderr on success under redirect.** `git push 2>&1 | Out-Host` tags stderr lines with `NativeCommandError` even on exit 0. The rendering is cosmetic. `$LASTEXITCODE` immediately after the call is authoritative. Preferred form: plain `git push` (no redirect, no pipe) inside a temporary `$ErrorActionPreference = 'Continue'` wrapper.

*Sources: docs/sessions/2026-11-24_session_87.md (if present);
sessions 87 reconstructed from `docs/23_handoff.md` Phase 13a rows
(appended in s87 docs-close at `18a0f8c`).*

## 2.24 Session 88 traps ([112] close arc, 2026-11-25)

- **`use_tenant()` clears tenancy on exit, not restore-prior.** It calls `clear_tenant()` in its `finally`, so the ContextVar `_tenant_id` is `None` for anything that runs after the fixture-returning `with use_tenant(...)` block. The pre-s88 fixture masked this by running four internal HTTP POSTs, each of which tore down and recreated its own session-scoped tenancy. Post-refactor, tests that read the ORM after the fixture must explicitly re-arm (`_activate(app, tenant); db.session.commit()`).

- **Fixture refactors that remove a load-bearing side-effect expose latent assumptions in every consumer.** Removing the 4 HTTP roundtrips removed implicit per-request session removals. The fixture became more "correct" (fewer hidden dependencies) while 12 consumer test-file sites simultaneously required an explicit rearm. When a fixture loses an import, a dependency, or a side-effect, enumerate what that thing provided and check every consumer that may have relied on it.

- **"Either (a) or (b)" is not symmetric; (a) failing means (b) is the answer.** s72 documented the eventual fix as "(a) adapter commit **or** (b) refactor to int-returning helper". We tried (a) alone: `flush -> commit` in the adapter. Still failed; failure moved to the caller's first post-commit attribute read (`loan.id` triggers a refresh; tenancy is null; refresh RLS-filters to 0 rows). (b) -- `inspect(loan).identity[0]`, hold only `loan_id`, re-fetch -- eliminates rather than relocates. When (a) fails, do not search for a third option. Do (b).

- **`Session.refresh(obj)` in SA 2.0.32 has a narrow attached-check that fires even for `_attached=True` objects.** Observed: `InvalidRequestError: Could not refresh instance` for a loan whose `state._attached` printed `True` moments before. Not detach; not `ObjectDeletedError`. Symptom is specific to `.refresh()` after many commits expire the identity map repeatedly. Use `.get(Class, pk)` for re-hydration. `.get()` bypasses the attached-validation path entirely.

- **`inspect(obj).identity[0]` returns the primary key from `InstanceState.identity` without a DB round-trip and without triggering a lazy load.** Safe across null tenancy, unlike `obj.id` after `commit()` (which expires the attribute and forces a refresh the RLS policy may then filter to zero rows). Adapters that want to return only a PK should use `inspect(obj).identity[0]`, not `.id`.

- **Session-ID diagnostics: `id(proxy)` is not comparable to `Session._id`.** `id(db.session())` returns a Python memory address. `Session._id` (visible as `inspect(obj).session_id`) is a monotonic per-instance counter. Comparing the two guarantees nonsense output. The only reliable probes are booleans: `st.session is db.session()`, `obj in db.session`, `st._attached`, `st.persistent`, `st.expired`. Use those in instrumentation.

- **Bulk-edit writers need per-test shape detection, not a global transform.** A single regex applied to 13 tests in one file worked only because all 13 shared one shape. Applied across 6 files with different shapes it broke several. The safe pattern: `^def test_` boundaries, per-test analysis, skip-on-mismatch with explicit WARN + named test, ruff rollback per file. One writer round across six files with per-file rollback beats six writer rounds with one file each.

- **Rearm insertion is safe to over-apply; under-insertion breaks tests.** A test that already re-establishes its own tenancy will see the extra `_activate(); db.session.commit()` as a no-op. A test that needs rearm and does not get it fails at first post-fixture DB read. When the batch writer detects `make_disbursed_loan` in a test body, insert unconditionally at the first top-level `db.session.commit()`. Do not try to prove the test needs rearm; pytest proves or disproves it.

- **Probe-file pattern for reproduction: separate `.py` file, in-memory backup of source, `try/finally` restore.** Never instrument a real test file by editing it in place; a throw mid-run leaves the tree dirty with no way to distinguish probe state from repo state. Write the probe as its own file, back up any file you do modify in memory, and restore in a `finally`.

- **`load_dotenv()` with default args is caller-file-relative, not CWD-relative.** A probe script written to `$env:TEMP` will call `find_dotenv()` from `C:\Users\...\Temp\`, walk up to `C:\`, find no `.env`, and load nothing. Diagnostic probes that need repo `.env` either live under the repo tree or pass `dotenv_path=Path("<repo>/.env")` explicitly.

- **Test-order fragility: `tests/architecture/` collects before any `create_app()` call, so `os.environ` is raw-OS at collection time.** `.env` is loaded into `os.environ` by `create_app()`, which only fires in integration tests. Architecture tests read `os.environ.get("TEST_DATABASE_URL")` at fixture-execution time and get `None` unless the shell pre-exports the variable. Latent since the architecture tests were written; s87 passed only because the shell had the var exported. Filed as follow-up.

- **`python -c 'compound_expr'` piped through `&` from PowerShell is unreliable** for checks containing quotes, parens, `.` attribute chains, and `os.environ.get(...)` together. Child dies with `File "<string>", line 1` and no diagnostic text. For any check that matters, write a `.py` file and `python $path`. Better: if the check is derivable from the real operation's exit code, do not add the separate verification layer at all.

- **Do not let a probe failure override a positive ground-truth observation.** Correct sequence is (1) establish ground truth with the simplest primitive, (2) attempt the real operation, (3) treat any intervening probe as optional evidence that can be dropped on failure. Do not abandon the operation because a middle-man crashed.

- **Anchor-based file edits: prefer structural prefixes over date-stamped literals.** An earlier s88 docs-writer threw on a pattern like `^\*Last updated: YYYY-MM-DD session NN ` because the actual line ended the session number with a period, not a space. Replacement: anchor on `^\*Last updated: ` (invariant prefix), not the full literal. When editing a trailer that gets rewritten every session, never match the specific session-number-and-separator.

- **Search BACKWARD from end for the LAST occurrence of a repeated trailing anchor, PLUS run a semantic sanity check.** Deeper failure exposed by s88: switching to the invariant prefix alone was insufficient -- the forward-with-break search still matched the FIRST `*Last updated:` in the file, a stale session-30 trailer at L475, not the s87 trailer at L1011. The replacement spanned L475-L1013 (539 lines), deleting every trap-register section from 2.13 through 2.23. This shipped in commit bd87643; check_docs passed because it validates cross-file structural invariants, not content integrity within a markdown file. **Rule:** any edit targeting a trailing element must (a) search backward (`for ($i=$len-1; $i -ge 0; $i--)`, break on first hit) AND (b) run a semantic sanity check before write (the found line must contain the expected session marker, e.g. "session 87"). Alone, backward search is fooled by earlier valid-looking predecessors if the pattern is broad; the sanity check gates the write on semantic identity, not just textual position. Cost of missing both: one corrupted docs commit on origin, one recovery commit, ~15 minutes recovery.

- **Never build markdown section-header prefixes in the paste buffer as literal hash characters.** PowerShell paste/display tools can strip or newline-substitute hash characters, silently corrupting a quoted section-header literal into a broken one that fails to match. Build the hash pair via `[char]35` (e.g. `$h2 = [string][char]35 + [string][char]35`) and interpolate it into both the section header and any section-presence checks. Diagnosed s79 as trap #1 in the original briefing; s88 recovery hit it again on the section-header sanity check despite the trap being on the active register. Cost of forgetting: one wasted recovery round.

*Sources: docs/sessions/2026-11-25_session_88.md (if present);
sessions 88 reconstructed from `docs/23_handoff.md` Phase 13a rows
(appended in s88 docs-close at `4d795ac`).*

*Last updated: 2026-11-25 session 88. Added section 2.24 (sixteen
traps from the s88 [112] close arc). Sections 2.1-2.23 unchanged.
No content edits prior to 2.24.*

## 2.25 Session 89 traps ([115] close arc, 2026-11-25)

- **`(git status --porcelain)` on a clean tree is `$null`, not `""`; `.Trim()` throws.** A parenthesized capture of empty external output is null. Fix: `(@(...) -join [Environment]::NewLine).Trim()`. Aborted preflight at s89 start.

- **Preflight `ruff format --check .` scope differs from CI gate (`app tests`).** CI checks `app tests`; working directory has 22 pre-existing unformatted files outside that scope. Not regressions. Preflight ruff scope must match the CI gate scope.

- **Writer-paste ceiling: ~50 lines of `$lines = @(...)` safe; ~85 mangles.** Split writers >~50 lines into `Invoke-X-Step1..N` with per-step post-checks.

- **Chunked-append: `-join` does not add a trailing newline between chunks.** `$existing + $block` glues "verbatim.## When to commit" without a blank separator. Adjacent chunks must supply an explicit blank element `''`. Verify by inspecting the boundary after append.

- **Do not paste briefing markdown prose alongside code fences.** Unfenced commentary is executed as shell (`CommandNotFoundException`). Only the fenced PowerShell is pasteable. Round-trip verify cannot catch this: mangling is paste-tool-side, pre-write.

- **`{1:mm\:ss}` Stopwatch format drops the hours component.** `"{0:mm\:ss}" -f $ts` renders 1h23m33s as "23:33". Pytest reports elapsed independently and is authoritative. Use `{1:hh\:mm\:ss}` for anything over 59 minutes.

- **Pre-commit guards are single-shot; a second invocation must throw.** A guard on `git status --porcelain == "?? X ... ?? Y"` correctly throws after the commit lands. That throw is a POSITIVE signal (commit succeeded). Do not retry or "fix" the guard.

- **Multi-line single-quoted PS string literals splice actual newlines into writer output.** PS accepts a string literal that spans two source lines as a single array element; the resulting file gets a real newline where the writer intended a literal backslash-n escape. Round-trip verify passes because write equals read; defects only surface on render. Symptom in s89: the null-capture Trim trap split an inline-code span across two physical lines, and a When-to-commit illustration landed as a live level-2 markdown header inside a bullet. Rule: never allow a newline inside a PS string literal within the lines array; build every output character, including newlines, from explicit concatenation or character codes.

*Sources: docs/sessions/2026-11-25_session_89.md (if present); sessions 89 reconstructed from chat s89 (eight traps above; [115] CLOSED at `1df2c06`; full suite 2680 passed, 3 skipped).*

*Last updated: 2026-11-25 session 89. Added section 2.25 (eight traps from the s89 [115] close arc). Sections 2.1-2.24 unchanged.*

## 2.26 Session 90 traps (ADR-0051 close arc, 2026-11-25)

- **`.Trim()` on `git status --porcelain` strips the first-line leading space, breaking exact-match guards.** A worktree-only mod renders as ` M file`; the space is the boundary character. `(@(git status --porcelain) -join [Environment]::NewLine).Trim()` eats it, producing `M file` at position 0 while lines 2+ keep the space. Guard reports drift on a clean tree. Fix: `.TrimEnd()`, not `.Trim()`. Cost in s90: one aborted commit.

- **`git push` emitting `Recv failure: Connection was reset` is transient network; `LASTEXITCODE=128`.** Not a code error, not a corrupted state. Retry once after 5-10s. If it fails twice, investigate the network path; do not blame the code.

- **check_docs [State] test-summary gate is pre-commit, not post-push.** Cert file and `docs/23_handoff.md` test-summary row are a matched pair; bumping one without the other gates failure at whatever point check_docs next runs. Correct sequence: edit cert + handoff together, run check_docs, commit, push. Inverting produces an intermediate commit that fails by construction; the fixup-commit tax that follows is pure waste.

- **Advancing the cert value is an atomic two-file docs change, not a code change.** `.pytest_certified_summary.txt` and the handoff state-table `| Tests (certified) |` row move together. Any commit touching one but not the other is broken-by-construction against check_docs.
- **Whole-row table updates need `[regex]::Replace` with `(?m)^...$`, not `.Replace()` with a partial prefix.** A prefix-only replace of a row leaves the stale tail intact behind the updated head. Anchor on the row-start and consume the full line with `.*$` so the tail is rewritten or removed. Use `[regex]::Escape()` on literal segment chars, and count-verify the anchor occurrence before mutating.

- **Positive-with-plus delta formatting produces `+-N` for negative deltas.** `"...delta +{2}" -f ...` emits `+-254` when `delta = -254`. Use `{2:+#;-#;0}` to render the sign correctly, or gate the literal `+` on `delta -ge 0`.

- **Two-commit sequencing (code then docs) is correct; three-plus means the pre-commit full gate was skipped.** Every additional fixup commit in a close arc is a commit that failed check_docs (or equivalent) after the previous landed. Two commits is the natural shape. Three signals the pre-commit gate was bypassed. Six-plus (the s88 arc) signals the sequence was inverted at multiple points. Count commits per close-arc as a diagnostic; more than three is a signal to add a gate, not to add a fixup.

- **Multi-writer sequences must halt on writer throw; proceeding to commit lands a commit that claims content the file does not contain.** Behavioral rule stated but not enforced in s91: Writer G passed, Writer H1 passed, Writer H2 threw on a stale tail anchor. The subsequent check_docs block ran regardless (check_docs validates structural invariants head/migration/cert, not register completeness) and passed 12/12. The commit block then landed as `cc18f98` with 4 of 7 planned traps present and a body claiming all seven including three (regex whole-row, delta format, two-commit sequencing) that were never written. Fix requires this second commit. Rule: the sequence [writer 1 -> check -> writer 2 -> check -> writer N -> check -> commit] must have the commit step predicated on ALL writers exiting 0, not on the call chain reaching that line. Each gate must be an actual `if ($writerExitedOk) { ... }`, not a prose discipline.

*Sources: docs/sessions/2026-11-25_session_90.md (if present); sessions 90 reconstructed from chat s90 (ADR-0051 DSR export close at `c5b799a`; docs follow-up at `9d15c73`). Sessions 91 reconstructed from chat s91 (fillip [88-demo-3mo] close at `cc18f98`; trap 17 added at this fixup).*

*Last updated: 2026-11-25 session 91. Section 2.26 completed with traps 14-17 (eight traps total from the s89-s91 close arcs). Sections 2.1-2.25 unchanged.*

## 2.27 Sessions 92-93 traps (ADR-0044 + ADR-0045 close arcs, 2026-11-25)

- **Compound-paste parser failure is partial execution, not clean abort.** A PowerShell paste truncated at ~97L caused the outer function definition to fail parse (Missing closing brace); every trailing line of the buffer then executed raw against the shell instead of inside the never-defined function. Side effects on those lines fired; `git push` pushed a hash that lacked its sibling docs commit. Recovery required re-splitting the paste and finishing the pair. **Rule:** compound-paste failure is not "nothing happens"; it is "the outer function does not exist and every subsequent line runs against shell scope." Split at ~50 lines (§2.25-4), hard cap 80.

- **Paste ceiling empirical threshold ~50-60 lines (sharpens §2.25-4).** s92 collected the data point §2.25-4 needed: writers at 42L, 31L, 64L all succeeded; the 175L writer in the same session truncated at ~97L. Failure is not uniformly random; it clusters near the transport cutoff. Target 50, hard cap 80. Split every writer above 60 with per-step verification.

- **`git push 2>&1` under outer `$ErrorActionPreference = Stop` scope throws on cosmetic stderr, aborting before `$LASTEXITCODE` is checked.** §2.25-6 and §2.26-2 both called push stderr cosmetic; correct under `Continue`, never tested against outer `Stop`. s92 B2 was the first to combine them: the push succeeded server-side, but the To https://... stderr line was converted to a `NativeCommandError` record, aborted the function, and skipped all downstream verify. Fix: scope `Continue` tightly around `git push 2>&1 | Out-Host`, capture `$LASTEXITCODE` before `finally` restores the outer scope, then check. Validated s93 B2; same pattern completed a two-commit close with no abort.

- **Tenant-scoped query outside `use_tenant()` returns zero rows under RLS.** Test 3 of s93 called `_gl_account_id(tid)` before entering `with use_tenant(t):`; RLS on `gl_accounts` hid the row and `scalar_one()` raised `NoResultFound`. Tests 1-2 passed because `_run_seed()` disables RLS for the whole session before querying, so the guard never ran against live RLS. **Rule:** any query against a tenant-scoped table outside an explicit RLS-disabled envelope must be wrapped in `use_tenant(tenant_orm)`. Symptom is silent (zero rows, not an error) unless the caller uses `scalar_one()`, in which case the error is a plain `NoResultFound` with no RLS hint.

- **RLS-wrap helper pattern for migration-semantics tests.** Testing migration-internal SQL (s93 `0043_bank_gl_codes.py`) requires reproducer code that mirrors the migration upgrade `try/finally`: `ALTER TABLE ... DISABLE ROW LEVEL SECURITY` on every involved table, then the SQL, then `commit` in the try block; `rollback()` then `ENABLE + FORCE` on the same tables, then `commit` in the finally block. Rollback on a committed session is a no-op; on a failed INSERT it clears the failure state before the ALTER ENABLE statements run, which would otherwise raise on an aborted transaction. Encapsulate in a `_run_seed()` helper; do not inline in each test. Reusable for any future test that needs to exercise migration SQL semantics without running Alembic.

*Sources: docs/sessions/2026-11-25_session_92.md (if present); sessions 92 reconstructed from chat s92 (ADR-0044 D12 RLS close at `13a31e7`; docs follow-up at `349d716`; cert 2684 to 2686). Sessions 93 reconstructed from chat s93 (ADR-0045 D2 migration close at `14ed3d9`; docs follow-up at `94ee7ee`; cert 2686 to 2689).*

*Last updated: 2026-11-25 session 94. Added section 2.27 (five traps from the s92 and s93 ADR-0044 and ADR-0045 close arcs). Sections 2.1-2.26 unchanged.*

## 2.28 Sessions 96-97 traps (RLS + teller approval + sales-kit rebrand, 2026-11-25)

- **`Get-ChildItem -Filter` treats brackets as literal glob characters, not regex character classes.** A pattern like `007[34]_*.py` matches literally nothing; the bracketed segment is not rendered as either-3-or-4. Fix: fall back to `Get-ChildItem -Recurse | Where-Object` with a regex `-match` filter, or split into per-file checks. Cost: one probe round in s96.

- **Advancing the migration head requires a full-handoff sweep, not just the state-table row.** `check_docs [Stale]` also catches stale verify-command comments that name the prior head. Advancing the row without sweeping the surrounding `alembic ... upgrade` examples produces a pre-commit failure on the next check. Cost: one re-attempt in s96.

- **The `if __name__ == "__main__": main()` guard must remain the last executable statement in a script.** Append-at-end writers that add helpers after the guard break the file at runtime -- `py_compile` and ruff both pass; only execution raises `NameError`. Fix: remove-then-reappend the guard as the final statement, or insert helpers before it. Cost: two s97-ext build failures.

- **Using `.Contains` on a bare def-line does not verify col-0 indentation; use `-cmatch` with a multiline `^def` anchor.** A nested method silently satisfies contains and appears to be a real top-level definition. Same failure class as the -Filter misfire. Cost: s97-ext W2a-e all falsely passed.

- **`prs.save()` fails with `PermissionError` when the file is open in PowerPoint.** python-pptx cannot overwrite an open presentation. Fix: move-to-backup, save, restore-on-failure pattern is the fallback; add retry-loop on OneDrive transient locks. Cost: one failed s97-ext P7.

- **A literal apostrophe in a PowerShell single-quoted string closes the string early.** Content containing SACCO-with-apostrophe-s cascade-fails into < and & operator errors. Fix: escape every apostrophe in HTML content as the `&apos;` entity (HTML), or use a double-quoted PS string. Cost: one aborted s97-ext paste.

- **`.Contains()` is case-sensitive in PowerShell** (ordinal). `'Cross-tenant'` misses `'cross-tenant'`. Use `-match '(?i)...'`. Cost: false-negative diagnostic in s97-ext.

- **Div balance across multi-paste card splits.** Writer W9a opens a card; W9b closes it. Intermediate file is off-by-1 on open/close div count and cannot pass a whole-file balance check. Splitting a multi-card write is fine; pre-commit balance checks must tolerate the split (per-card, not per-file). Cost: one throw mid-sequence in s97-ext.

- **Regex `[^<]+` fails when a table cell contains `<strong>`.** A per-cell extractor anchored on `[^<]+` truncates at the opening tag of nested markup. Fix: match per-table-class with positive patterns, or count with `(?s)` multi-char group. Cost: false-negative diagnostic in s97-ext.

- **Capture `$originalLen` before any mutation.** Snapshotting after the first `.Replace()` renders the delta calculation useless -- delta always shows +0 because the reference equals the mutated state. Cost: cosmetic diagnostic bug in s97-ext.

- **Paste ceiling sharpens to ~100 array lines with long string literals.** Writers under ~50 array lines never fail; over ~100 with long strings intermittently lose parse containment mid-array. This tightens the section 2.25-4 band (~85 mangles with default strings). Split writers accordingly. Cost: one aborted paste in s97-ext.

- **Single-shot commit or build guards correctly throw on second invocation.** The throw is a POSITIVE signal, not a bug -- the guard has done its job. Do not retry, do not soften, do not eliminate the guard. A guard that fails on second call has proven it works.

*Sources: docs/sessions/2026-11-25_session_96.md (if present); sessions 96 reconstructed from chat s96 ([100] close at `0f3c2ff`; cert 2690 to 2691). Sessions 97 reconstructed from chat s97 ([101] close at `86fea65`; cert 2691 to 2694; _WIPE_ORDER fix in conftest.py). Sessions 97-ext reconstructed from chat s97-ext (sales kit rebrand at `0fc0f88` and `69882e4`; deck 12 to 22 slides; one-pager 13 to 27 cards).*

*Last updated: 2026-11-25 session 98. Added section 2.28 (twelve traps from the s96 through s97-ext close arcs: RLS on savings_requests + loan_repayment_requests, teller approval flow, sales-kit rebrand to Jamii Sacco MIS). Sections 2.1-2.27 unchanged.*



## 2.29 Sessions 98-99 traps (bare pytest + PowerShell encoding + Windows/IANA tz + git binary classification, 2026-11-25 to 2026-11-30)

- **Bare-vs-explicit pytest drifts collection silently.** `pyproject.toml` declares `testpaths = ["tests", "app"]`. `pytest tests/` bypasses it and drops 185 tests under `app/**/tests/`. The cert certs what ran, not how. Rule: full-suite runs must be bare `python -m pytest`; a summary differing from cert by more than new-test count halts and diagnoses. Cost: 74-min run wasted + 2 recon cycles (s98).

- **Docs-only commits that do not advance the HEAD row break `[Head]` on next invocation.** The gate looks in the last 10 commits (widened 4 -> 10 in s77). A docs commit that lands without touching `| HEAD |` in `docs/23_handoff.md` shifts the real HEAD out of the window. Rule: every docs close advances the HEAD row in the same commit. Cost: one fix-up commit + recon (s98).

- **`[IO.File]::ReadAllText($path)` uses CP1252 on Windows, silently corrupting non-ASCII UTF-8.** Section-dagger (§ = C2 A7) decodes to U+00C2 U+00A7 and re-encodes to 4 bytes. Round-trip passes because both reads use the same wrong codec. Fix: `Path.read_bytes().decode("utf-8")` / `.write_bytes(text.encode("utf-8"))` in Python, or explicit `[System.Text.Encoding]::UTF8` in PowerShell. Cost: 2 corrupted files, ~450 false diff lines, 4 round-trips (s98).

- **`(git status --porcelain).TrimEnd()` on a clean tree throws rather than returning empty.** Clean tree emits `$null`, not `""`; `.TrimEnd()` on `$null` throws. Fix: `@(git status --porcelain) -join [Environment]::NewLine` then `.TrimEnd()` -- the `@()` wrap forces array; join produces `""` for empty input. Cost: one throw after rollback (s98).

- **Preview snippets labelled "for the next block" can be pasted alone and execute silently.** A snippet was pasted without its wrapper and ran as a no-op, capturing `$out` (240 KB) with nothing printed. Rule: emit previews wrapped in a working function, or print an explicit "preview only, do not paste" header. Cost: one silent run (s98).

- **PowerShell single-quote string containing a literal apostrophe breaks the paste buffer mid-string.** Reworked trap content containing an apostrophe inside a single-quoted PS string terminated the string and truncated the paste. Fixes: `&#39;` (HTML), backslash-escaped (JS), or `&apos;` if HTML rendering is not required. Also: never put a literal `#` alongside single-quoted strings in a paste buffer -- the parser may read `#` as comment start. Cost: one aborted paste (s98).

- **Python byte-I/O is preferred over `[IO.File]::WriteAllText` for any edit touching non-ASCII content.** Pattern (positive): `raw = Path(p).read_bytes()`, `text = raw.decode("utf-8")`, modify string, `Path(p).write_bytes(text.encode("utf-8"))`, verify round-trip against `git show HEAD:file` for end-to-end byte drift. Eliminates the codepage class. Cost: -- (positive pattern, s98).

- **Windows does not resolve IANA timezone IDs via `[System.TimeZoneInfo]::ConvertTimeBySystemTimeZoneId()`.** `Africa/Kampala` throws `TimeZoneNotFoundException`; the Windows ID is `E. Africa Standard Time`. Fix: use arithmetic `[DateTime]::UtcNow.AddHours(3)` for fixed-offset zones (Kampala = UTC+3, no DST, correct since 1942), or `FindSystemTimeZoneById` if tz-aware lookup is truly needed. Cost: one aborted preflight invocation (s99).

- **Mixed-encoding log files get classified as binary by `git diff --stat` while blob content is intact.** `Set-Content -Encoding utf8` writes UTF-8-with-BOM (PS 5.1); `Tee-Object -Append` may write UTF-16 LE. Appending produces a mixed-encoding blob with NUL bytes. `git add -f` accepts it. `git commit` reports `create mode 100644` with 0 line insertions in `--stat` because git binary heuristic fires on NUL. `git show HEAD:file` decodes all content. Rule: when commit stat shows suspiciously low insertions for a large added file, verify with `git show HEAD:file | Measure-Object -Line` before aborting -- do not trust `--stat` for encoding-mixed files. Fix (production): single encoding throughout -- `Set-Content -Encoding utf8NoBOM` for header, `[System.IO.File]::AppendAllText($log, $text, [System.Text.Encoding]::UTF8)` for stream body. Cost: one false-alarm adverse diagnostic cycle (s99); no data loss.

*Sources: s98 close arcs (bare pytest drift, docs-only HEAD-row, PS encoding, null-safe porcelain, preview paste, single-quote apostrophe, Python byte-I/O). s99 close arc (Windows IANA tz, mixed-encoding binary classification).*

*Last updated: 2026-11-30 session 99. Added section 2.29 (nine traps from the s98 through s99 close arcs: bare-vs-explicit pytest collection drift, HEAD-row advance rule, PowerShell encoding corruption, null-safe porcelain, preview paste hazard, single-quote apostrophe break, Python byte-I/O preferred pattern, Windows IANA tz mismatch, mixed-encoding binary classification). Sections 2.1-2.28 unchanged.*

## 2.30 Sessions 99-101 traps (verification/gate hazards, PowerShell BOM, test-order effects, s99-s101)

- **Literal # at any position inside a PowerShell verbatim here-string can break parsing, not just at column 1.** # is normally safe inside a verbatim here-string, but during paste a # adjacent to a quote, mid-statement, or at line start can be read by the terminal layer as a comment marker, inserting a newline and truncating the string mid-token. Observed mid-line in s102: an if-guard comparing against a markdown header string split on the double-# before the # could reach the parser. Fix: build every # character via chr(35) concatenation, use a sentinel token replaced at runtime, or omit the character entirely. Any paste buffer containing a literal # is at risk regardless of column position. Cost: aborted pipelines in s99 [104] and s101 seeder-api-consistency, plus s102 mid-line failure that the original column-1 wording missed. Sharpened s104.

- **db.metadata.tables is empty in bare python -c context.** Flask-SQLAlchemy registers models only when create_app() runs (or a model module is imported). python -c "from app.extensions import db; print(len(db.metadata.tables))" returns 0 without create_app(). Any structural test touching db.metadata MUST depend on the app fixture. Cost: abort cycle on [104] (s99).

- **-SimpleMatch with regex metacharacters (dot, star, pipe, bracket) searches literals.** Select-String -Pattern with + -SimpleMatch looks for the literal chars, not a regex. Silent zero-match on every gate that used it. Same for regex-escaped brackets. Cost: three false-negatives across s98-s101 (HEAD-row check, [104] anchor checks, CLI-removal blocker scan).

- **Full-suite ordering masks per-test bugs the cert never sees.** A test whose fixture depends on prior-test state passes in the full suite (2698/3) but fails in a targeted batch of sibling tests. The cert certs the count, not the coverage property. Cost: _branch helper bug in test_group_full_cycle.py (s99) -- passed at HEAD for many sessions, exposed only by targeted [104] verification.

- **Targeted batch runs catch bugs full-suite hides (POSITIVE).** The correct test for any file you edit is a targeted batch of that file + siblings + prior-order neighbors, not the full suite. The full suite hides ordering bugs; the batch exposes them. Cost: -- (positive pattern from s99 [104] and s101 seeder-api-consistency attempts).

- **Set-Content -Encoding UTF8 writes a BOM; git commit -F poisons the subject.** PS 5.1 emits UTF-8-with-BOM (EF BB BF prefix). Git commit -F file treats those bytes as part of the first line; subject renders as the CP437-mojibake prefix. Fix: New-Object System.Text.UTF8Encoding with $false arg plus [System.IO.File]::WriteAllText, or PS 7 -Encoding utf8NoBOM. Cost: one message amend (s99 2.29 filing).

- **git show sha and git log --format=S render commit BOM differently through PowerShell pipe.** Same commit SHA shows the BOM artifact via git show --stat piped through Select-Object and clean via git log -1 --format=S piped through Out-String. Root cause: PS 5.1 native-command stdout decoding uses [Console]::OutputEncoding; different cmdlet wrapping paths decode differently. Rule: never conclude BOM presence from terminal rendering -- read bytes via [System.Text.Encoding]::UTF8.GetBytes and check bytes 0..2 for EF BB BF. Cost: one false-alarm amend cycle (s99-s100).

- **Format-then-check ordering in write pipelines.** Writing a file with hand-chosen formatting then running ruff format --check directly on fresh content always fails. Correct pipeline: write -> ruff check --fix (auto-fix SIM300/F841/I001) -> ruff format (canonical wrap) -> ruff check plus ruff format --check gates -> tests. Skipping the intermediate fix/format steps aborts the pipeline post-write. Cost: two aborted pipelines in s100 ([107-b]) and s101 (seeder-api-consistency).

- **Length-counted slice assertions are off-by-one prone; use str.startswith for anchor validation.** Slice equality against an N-char literal silently truncates the last char if N is miscounted. Traceback shows a plausible-looking slice -- looks correct at glance because the visible prefix matches. s.startswith(expected, at) has no length to miscount and fails with False, not a plausible-looking slice. Cost: one aborted seeder-api-consistency attempt (s101).

- **create_app with 'testing' config name is convention, not contract.** Flask projects name config dicts arbitrarily; 'testing' is not guaranteed to exist even where a test suite is extensive. Raises KeyError: 'testing' inside app.config.from_object(config_by_name[config_name]) -- deep enough to obscure the real problem. Compounding: app.cli.list_commands(None) requires a real Click Context in newer versions. Fix: auto-discover via fallback chain of None plus common names; use app.cli.commands.keys() for direct enumeration. Cost: one abort cycle on s101 seeder-api-consistency verification.

- **CLI-removal blocker scans must be literal-string, not regex-adjacent.** Removing a CLI command requires finding every caller. A regex requiring mechanical proximity (runner.invoke of app.cli with the command name as adjacent literal) misses real code that uses multi-line calls, args in variables, or runner.invoke(app, ...) instead of app.cli. Result: silent zero blockers reported, actual fixtures break downstream at batch stage. Fix: literal substring containment on the command name, then judge each hit by eye. Cost: 10 test failures + 7 setup errors discovered at batch stage on s101 seeder-api-consistency attempt.

- **Test-fixture callers of a Click command must migrate with the function.** A @click.command-decorated seeder has .callback users (editions.py, test fixtures) that will break when the decorator is dropped. Removing the decorator is 5-line work; migrating fixture callers that use CliRunner().invoke(app.cli, [command-name, ...]) is O(N fixtures) and must be planned in the item scope. seeder-api-consistency was estimated 0.25 session; real scope ~1.5 sessions because five test files all invoke the command by CLI name. Cost: one aborted session in s101.

*Sources: s99 close arcs (hash here-string, db.metadata empty, SimpleMatch, full-suite ordering, positive targeted batch, Set-Content BOM, git show vs git log BOM rendering). s100 close arc (format-then-check ordering). s101 seeder-api-consistency attempt (slice-vs-startswith, create_app testing, literal-string blocker scan, test-fixture Click caller migration).*

*Last updated: 2026-12-09 session 102. Added section 2.30 (twelve traps from the s99 through s101 close arcs: hash here-string, db.metadata empty, SimpleMatch+metachars, full-suite ordering mask, targeted batch positive, Set-Content BOM, git show vs git log BOM, format-then-check ordering, slice-vs-startswith, create_app config assumption, CLI blocker literal-string, test-fixture Click caller migration). Sections 2.1-2.29 unchanged.*

## 2.31 Sessions 101-105 traps (recovery discipline + PowerShell parsing hygiene + filing-prose drift, 2026-12-09)


- **`str.count(old) == 1` passes for prefix-overlap; `str.replace` then corrupts silently.** Searching for a shorter-indented version of an actual line (4-space `while` body inside 8-space actual indentation) matches via substring overlap at offset 4. `count == 1` returns True. `replace` consumes only the trailing difference, leaving the `while` header and its body at the same indent level. py_compile fires `IndentationError` with a plausible-looking line reference because the stack already consumed the overlap. `text[idx - 1] != newline` guard catches the overlap; anchoring with a leading newline in both `count` and `replace` prevents it. Cost: one failed [ruff-ops-scripts] fix cycle (s104), tree restored cleanly via `git restore`, retry with corrected 8-space-prefix / 12-space-body landed green.

- **Backtick-quote in a PowerShell string concat tears the parser apart and kills every function bound in the same paste.** A pattern like `Write-Output ("x" + $y + `": " + $z)` -- the backtick escapes the quote before the lexer sees it, drops string context, cascades ParserErrors, and if inside a function definition the whole function block fails to bind. Symptom: ParserError cascade with one line flagged, then CommandNotFoundException when the caller runs against nothing. Occurred three times in three sessions: s104 Invoke-S104-Commit2-Docs v1, s105 Invoke-S105-Commit2 trap-verify block, s105 Test-S105Final diagnostic. Fix: never use a backtick-quote inside a string concat expression; use single-quoted concatenation or emit the verify block as a separate parse-safe construct. Cost: three aborted session-close cycles, zero data loss.

- **Briefing item prose drifts from code by the time the item opens as a session.** Items observed: [104] filed with path `audit.py` but actual was `app/core/security/audit.py` (s99); [105] filed describing a `clear_stale_flask` function, port 5000, and call-site lines 117-118, none of which existed by s103 (actual at s103: `kill_port`, port 7000, lines 138-139); [seeder-api-consistency] filed at 0.25 sess but five test fixtures invoked the CLI by command name making real scope ~1.5 sess (s101). Rule: recon for named identifiers before assuming item shape. If grep returns zero for a filing primary claim, the item needs re-diagnosis, not recon-then-fix. Cost: one wasted recon round per stale item, or worse -- a false-clean audit if not caught.

- **`$ErrorActionPreference = "Stop"` at the top of a function truncates `git push` output before exit confirmation.** PS 5.1 native-command handlers wrap git stderr (the `To https://...` banner, `Everything up-to-date`, `remote: ...`) as NativeCommandError exceptions. Under Stop preference those terminate the function immediately, before `$LASTEXITCODE`, `local=`, `origin=`, `tree:` can print. Result: push succeeds but the wrapper reports mid-output like `git : To https://github.com/... NativeCommandError` with no exit confirmation. Occurred twice: s104 Invoke-S104-Push, s105 Invoke-S105-Commit2. Fix: set `$ErrorActionPreference = "Continue"` at function top for any function that calls `git push`, or wrap the push call in try/finally that swaps preference locally. `$LASTEXITCODE` remains correct; only the block reachability is broken. Cost: two ambiguous push states, both verified clean afterward by separate Test-Sync checks.

- **`-join [Environment]::NewLine` inside a commit-message array collapses to one line in PS 5.1.** The formula `$body = @("subject", "", "body") -join [Environment]::NewLine` occasionally evaluates the right-hand side as a single token, producing one long line joined with spaces instead of newlines. Result: commit message displays as one line -- `git log --oneline` shows the whole blob, subject/body boundary invisible to tooling that reads first-line. Observed s105 commit 74a8e97 where two intended paragraphs collapsed. Fix: literal newline escape inside single quotes, or bind to a variable first via `$nl = [Environment]::NewLine; $body = @(...) -join $nl` (explicit variable forces correct evaluation). Cost: one malformed commit message per session where it fires (code impact zero, gate impact zero -- Head and Placeholder unaffected, `--oneline` readability the only casualty).

*Sources: s101 seeder-api-consistency abort (filing-scope drift); s103 [105] close (filing prose drift); s104 ruff-ops-scripts close (prefix-overlap, backtick-quote in Invoke-S104-Commit2-Docs, ErrorActionPreference push truncation); s105 100-b audit (backtick-quote in Commit2 and Test-S105Final, ErrorActionPreference push truncation, Environment-NewLine join collapse). Two recurrences logged inline: 2.30 trap 1 (literal hash in here-string) violated s105 audit v1; 2.30 trap 3 (-SimpleMatch with metachars) violated s105 recon1.*

*Last updated: 2026-12-09 session 106. Added section 2.31 (five traps from the s101 through s105 close-and-recover arcs: str.count prefix-overlap, backtick-quote parser break, filing-prose drift, ErrorActionPreference push truncation, Environment-NewLine join precedence). Sections 2.1-2.30 unchanged.*

## 2.32 Sessions 112 traps (newline normalization + Click-flag migration, 2026-12-09)

- **Normalize-then-denormalize, not per-anchor newline translation.** When a CRLF file is edited by elementwise translation of every anchor's LF to CRLF, pre-existing CRLF sequences become CR-CR-LF on the second pass (2 bytes grow to 3), anchors stop matching, count=0 on the next edit. Cost: one full retry cycle on s112 Part 2b (r\r\n prefix observed on the fourth edit anchor). **Rule:** read -> normalize ALL newline variants to LF -> edit as LF -> denormalize once at save -> verify via read_bytes().decode().replace(CRLF, LF) == text_lf. Never translate individual anchors. Normalize-once / denormalize-once is the only safe pattern for a mixed-NL workspace.

- **Click is_flag=True defaults are parser-side, not signature-side.** Migrating CliRunner.invoke(args=[cli-name, ...]) to direct function calls must pass every Click-supplied default explicitly. In Click, click.option(--reset, is_flag=True) supplies False when the flag is omitted. The underlying Python function seed_demo_sacco(tenant, members, reset, seed, history_days=0) has NO default for reset; Click's parser supplied it. Direct form raises TypeError: missing 1 required positional argument 'reset'. Caught at s112 batch round 1 on 7 call sites (test_demo_seeders x5, test_seed_history x2, test_seed_history_90days x1); fixed, retry batch green 19/19 in 1:14. **Rule:** when migrating CLI->direct-call, enumerate the Click spec first: every is_flag=True (default False) and every click.option(default=X) becomes an explicit kwarg at every call site. Per-parameter, per-call-site.

*Sources: s112 [seeder-api-consistency] close-and-recover arc (per-file newline normalization caught on Part 2b retry 2; Click-flag defaults caught on batch round 1 of the close script). Both traps caught by targeted-batch discipline under the s112 verification-policy change -- full-suite would have hidden both until the ~90-min mark. Register after this filing: 40 traps across 2.27-2.32.*

*Last updated: 2026-12-09 session 113. Added section 2.32 (two traps from the s112 [seeder-api-consistency] close-and-recover arc: per-file newline normalization, Click-flag defaults in direct-call migration). Sections 2.1-2.31 unchanged.*

## 2.33 Sessions 124-126 traps (recurrence efficacy + 97a-email close + PowerShell arg-quoting, 2026-12-10)

- **-SimpleMatch with metachars fired again after 2.30 filed it (recurrence).** s124 recon1 used -SimpleMatch with a literal pipe pattern and got silent false-zero on two scans. Pattern fired at s100, s104, s105 x3, s118, s124 x2 -- about ten fires after the entry existed in 2.30. Filing did not prevent. Guardrail beyond documentation required: use regex mode unconditionally for recon, or require an explicit metachar-preflight before any Select-String with -SimpleMatch.

- **Filing prose drifts from code by the time the item opens (recurrence).** s122 said 3 doc refs (actual 4); s123 said 2 docs to update (actual 1); s124 said 3-of-4 premise items false (actual 4-of-4 false: templates absent since efa685e, both email_service.py files populated, populated templates exist under app/core/templates/emails/). 2.31 filed the pattern at session 106; three more fires at s122, s123, s124. Rule: recon against actual before every filing first edit; recon always finds drift.

- **Literal hash in a paste buffer fired again after 2.30 filed it (recurrence).** s126 write attempt included literal double-hash inside a Python assert string; PowerShell paste engine inserted newlines on the hash sequence even inside a verbatim here-string, breaking the assertion at parse. Caught by SyntaxError before write; no mutation. Sentinel discipline was applied on the header placeholder but not on two assert strings -- inconsistent application of a documented rule. Guardrail: sentinel every hash-shaped sequence in any buffer, not just the ones at column 0.

- **Commit-stat authoritative over commit-body.** s123 ac713a2 claimed "annotated doc/20 L1498" in the body but showed 32 files changed with 0 insertions(+) and 0 deletions(-) in the stat. Stat was correct -- the annotation was not staged. Cost: followup commit b352029. Rule: after every commit, git show --stat must match body intent. A 0-insertion commit on a body saying "edited" is a contradiction, not a coincidence.

- **Handoff row-format blindness in recon filters.** s121 recon anchored on strict-list-line format; handoff rows written in narrative pipe-table format were invisible. Result: reported "zero open items" while 7 existed. Rule: grep for tag occurrence and status marker independently, then intersect; never filter on combined row-format pattern.

- **Identifier-form blindness (snake_case vs PascalCase).** Grepping email_service in snake_case will not match EmailService (PascalCase). Same family: vsla_history / VSLAHistory, loan_product / LoanProduct. Two distinct strings; one grep cannot cover both. Rule: for class-usage recon, grep the file path AND the class name AND the instantiation site independently; never treat module-path grep as exhaustive for class usage.

- **Split-Path -Leaf collapses distinct path owners.** Two routes.py hits from different tenants rendered as routes.py:34 and routes.py:54 -- indistinguishable in recon output. Same file? Different modules? Cannot tell. Rule: recon output prints the relative path via $_.Path.Substring($root.Length + 1), never Split-Path -Leaf when cross-file comparison matters.

- **git log -S searches content, not filenames.** git log -S 'statement.html' -- path/ returns blank because no other file contained the literal string statement.html. Pickaxe tracks text within files, not filenames. Filename history requires git log -- path (no -S). Blank pickaxe output is not evidence the file was never there.

- **ClassName-parenthesis regex misses static-method call sites.** A pattern like EmailService-followed-by-open-paren will not match EmailService.send(...) or EmailService.send_password_reset(...). Real call sites exist (imports confirmed at routes.py:34 and routes.py:54) but the recon pattern showed 0 hits. Rule: for call-site recon on any class with static methods, use the word-boundary form or the dot-anchored form, not a plain open-paren anchor.

- **Parameter-placeholder pass-through without git-state validation.** A Mandatory [string] parameter $New1 accepted the literal placeholder <NEW1_FROM_STEP_2> and proceeded -- the length assertion (7-40 chars) passed, and no function validated the parameter against git rev-parse --short HEAD. check_docs [Head] failed at postflight; both broken commits were already on origin. Cost: fixup 865cece, three-commit session, message-body archaeology permanent in 2e98a7f. Rule: any helper receiving a SHA parameter must assert git cat-file -e succeeds before proceeding to commit.

- **PowerShell native-arg re-quoting strips embedded double quotes from git commit -m bodies.** Both a4ae77a and 2e98a7f message bodies lost quote characters: the emails template f-string became femails template, template-equals-statement became template-equals-statement. File content unaffected (both wrote via Python stdin). Fixup 865cece preserved quotes by using git commit -F - (stdin) instead of -m $var. Rule: pipe commit messages via -F - or -F file, never -m $var, for any body containing double-quote characters.

*Sources: s124 recon arcs (SimpleMatch+metachar false-zeros on two gates; filing-prose-drift finding 4-of-4 premise items false); s125 commit-1 close of 97a-email; s125 commit-2 skip (parameter placeholder accepted as SHA without git-state validation, caught only at postflight); s125 fixup 865cece (corrected HEAD row placeholder to a4ae77a); s126 register recon (located real trap register at docs/debt/94-powershell-conventions.md sections 2.27-2.32); s126 FileS233 first attempt re-fired 2.30 hash-in-paste-buffer trap (SyntaxError before write, no mutation).*

*Last updated: 2026-12-10 session 126. Added section 2.33 (eleven traps from the s124 through s126 arc: 8 new + 3 recurrences of prior 2.30 and 2.31 filings; third recurrence is s126 itself, caught during this section write). Sections 2.1-2.32 unchanged.*

## 2.34 Sessions 129-131 traps (AST recon hygiene + boot-test discipline + auto-revert + check_docs flake, 2026-12-10)

- **Path.relative_to(Path('.').resolve()) fails on rglob-prefixed relative paths.** rglob(Path('app')) yields paths starting with 'app/' -- already relative, but NOT rooted at Path('.').resolve(). Path.relative_to(Path('.').resolve()) raises ValueError: not in the subpath of. s129 recon-1 crashed on app/i18n/en/LC_MESSAGES/messages.po. Fix: use str(p) directly (rglob-relative paths are already the right shape), or resolve both sides (p.resolve() and Path('.').resolve()).

- **Stem-match false-positive in import classification.** s129 stem-grep classifier reported 19 LIVE / 4 ORPHAN; s130 AST audit gave 0 LIVE / 23 ORPHAN. dashboard/forms.py reported 14 hits -- one per module -- because pattern 'from .forms' matches every module's forms.py, not dashboard's specifically. Same false-positive family as 2.33 identifier-form blindness, applied to filenames. Fix: resolve ast.ImportFrom with source_file.parent plus node.level depth math, then compare resolved target to residual path. Validate the classifier with positive+negative sanity that fires BEFORE the main classification -- positive: a known import resolves correctly; negative: two unrelated modules do not cross-resolve.

- **PowerShell 5.1 pipe mangles non-ASCII in commit bodies even via the stdin flag.** s129 commit 55d2863 body contained the section-sign character which rendered as '?' on origin. Cause: piping $msg into git commit encodes to [Console]::OutputEncoding (OEM codepage, e.g. CP437/CP850), substituting unrepresentable chars before git reads them. The stdin flag preserves ASCII byte-fidelity and remains correct for the -m quote-strip rule (2.33), but non-ASCII bytes need one of: (a) keep the body pure ASCII and translate section-sign to 'section', em-dash to '--', smart quotes to straight; or (b) prepend [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) before the pipe; or (c) write the body to a temp file via Python byte-I/O, then git commit -F with that file. Choose (a) whenever the body permits -- it is the only mitigation that requires zero state setup.

- **create_app('testing') re-fires section 2.30 despite being filed in s105.** s130 boot smoke test threw KeyError: 'testing' because the string was written without first grepping app/config.py for the actual config_by_name dict. Actual keys are 'dev', 'prod', 'staging', 'test'. Root cause pattern: guardrails had been applied to the commit path (SHA cat-file validation, stdin commit body, hash sentinel) but NOT to the smoke-test path. The filed rule fired at eight sessions stale because the discipline was scoped to one code path, not the general pattern. Fix: use pytest --collect-only as boot gate -- it uses the conftest's established config path, cannot get the config name wrong, replaces hand-written create_app with a config string entirely.

- **Recon protocol gate exists in prose but not in code.** s130 opening recon reported CHECK_DOCS=1 in block 1 and then continued through blocks 2-5 producing output that happened to be correct. The recon preamble said abort-on-gate-failure but the script had no throw. Same shape as the parameter-validation entry in 2.33: gate exists but does not block. Fix: any recon that says 'abort on gate failure' in its preamble must include the corresponding if (LASTEXITCODE -ne 0) { throw } at the same block, before any downstream block runs -- not just in the prose description above the code.

- **Fail-path throw messages are not automatic revert.** s130 first delete-sweep failed at boot smoke test with throw 'boot failed -- revert: git reset HEAD ; git checkout -- .'. The throw printed the instructions but did NOT execute them. Tree was left dirty (23 files staged-deleted, missing from worktree), requiring manual recovery. Fix: for multi-mutation scripts where a mid-flow assertion can fail after irreversible state changes, wrap every post-mutation failure through a Revert-Safely helper that runs git reset HEAD plus git checkout, then throws. Belt-and-braces: print the manual command in the helper body too, but the commands must execute, not just display.

- **check_docs can flake once and stabilize.** s130 opening recon reported 1 check(s) failed at CHECK_DOCS=1; three consecutive identical invocations (same HEAD, tree clean, same cert) returned All checks passed exit 0. Transient -- likely pytest or test-runner leaving filesystem state, or filesystem-cache timing. Fix: stability probe -- run check_docs three times consecutively before treating a failure as real. A single fail at preflight is not evidence of drift; sustained fail (2 of 3 or 3 of 3) is. Newly characterized flakiness, not a code defect in check_docs; treat the three-run probe as standard preflight discipline.

- **Positive pattern -- 3-signal delete confirmation for orphan sweeps.** s131 dashboard.js delete relied on 3 independent artifacts: phase13_gating_audit.md L129 'stale stub'; s128 handoff 'confirmed orphan'; s130 commit body flagged cleanup. When 3+ independent sources agree, the delete is safe. Contrast with s130 AST audit -- also multiple independent signals (0 dir-resolved importers, sanity positive+negative classifier, collect-only boots green, retention_service imports clean, blueprints survive). Rule: orphan-sweep deletes require 2+ independent verification signals, 3+ preferred. Single-signal deletes are single points of failure -- the s129 stem-match result was one signal that happened to be wrong, caught only because s130 re-derived with AST.

*Sources: s129 recon arc (relative_to rglob crash, stem-match false positive); s129 close 55d2863 (post-mutation pipe mangled section-sign in commit body); s130 abort-and-recover (create_app('testing') fired 2.30 rule -- boot-test guardrail gap; fail-path throw did not auto-revert); s130 recon (check_docs 1-check flake, three-run stability proof); s131 close (3-signal delete confirmation for dashboard.js, ADR-blessed scaffold identification); s132 filing (this session: first write attempt broke on literal hash prefix inside single-quoted PowerShell regex and inside Python double-quoted assert string -- confirming 2.30 rule is scope-ambiguous: hash is toxic everywhere in a PowerShell paste buffer, not only inside verbatim here-strings).*

*Last updated: 2026-12-10 session 132. Added section 2.34 (eight entries from the s129 through s131 arc: seven traps plus one positive-pattern note; includes re-fires of prior 2.30 rules in the s129-s131 window, quantifying the register-not-preventative pattern first observed at 2.33). Register after this filing: 64 traps across 8 batches (2.27-2.34). Sections 2.1-2.33 unchanged.*
