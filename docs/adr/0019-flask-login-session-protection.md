# ADR-0019: Flask-Login Session Protection

- **Status:** Accepted, implemented in Phase 1
- **Date:** Phase 1 closing sweep
- **Deciders:** Architect, Tech Lead
- **Related:**
  - ADR-0008 (server-side sessions in Redis)
  - docs/08_security.md section 3.6 (session management)

---

## Context

Flask-Login protects sessions by tying them to a fingerprint of the
client. When `session_protection = "strong"`, it records the client's
IP address and User-Agent at login time and re-checks them on every
subsequent request. If either changes, the session is invalidated and
the user is redirected to the login page.

This is a real security control. It prevents session hijacking by
making a stolen session cookie useless from a different network or
browser. It also hardens against CSRF and cookie replay attacks when
combined with SameSite cookies and CSRF tokens.

The problem is that the fingerprint is fragile in ways that hurt real
users and tests.

### Real-world problems with "strong"

1. Mobile networks change IP addresses frequently. A Ugandan teller
   on a 4G connection can be reassigned a new public IP by their
   carrier every few minutes. With "strong", the session is killed
   mid-shift and the teller is forced to log in again.

2. Shared offices and NAT gateways route many users through a single
   public IP. This does not break anything by itself, but it means
   the IP component of the fingerprint is less discriminating than
   it appears.

3. User-Agent strings change when a browser updates itself. Firefox
   and Chrome push updates silently. A user in the middle of a long
   session can lose it to a browser update they did not initiate.

4. Browser extension installs and removals can change the UA suffix.
   Some privacy extensions append tokens to the UA. Toggling them
   invalidates every active session.

### Test-suite problems with "strong"

The Flask test client sends requests from `127.0.0.1` with a fixed
UA. That is stable. But the fingerprint also includes an absolute
expiry, and the Flask-Login implementation compares the session's
`_id` and `_fresh` markers against the current request. In tests
where a fixture creates a client and logs in, then hands the client
to the test body, the fingerprint mismatch can still be triggered by
timing and by requests that carry a different Host header (e.g.
`acme.localhost` vs `localhost`). The result was a 302 redirect to
login on routes that the test expected to return 200 — a class of
flaky failures we chased for hours during Phase 1 Parts 6–10.

The specific failures we saw:

- `test_platform_admin_can_view_overview` intermittently redirected
  to `/auth/login` even after a successful login POST in the same
  test.
- `test_authorized_role_can_view` in the branches module failed
  intermittently for the same reason.
- The pattern was deterministic once isolated, but flaky in a full
  suite run, which made it very hard to debug.

We tried several workarounds before settling on the decision below:

- Re-logging in before every request in a fixture. Worked, but
  bloated the fixtures and slowed the suite.
- Sharing one client across the whole session. Worked, but leaked
  login state between tests and produced spurious cross-tenant
  failures.
- Setting `login_manager.session_protection = "basic"` for tests
  only. This is the decision we adopted.

## Decision

Set `session_protection` from configuration and use two different
values:

| Environment | Value | Rationale |
|---|---|---|
| dev | "strong" | Real browser; fingerprint is stable. |
| test | "basic" | Avoid fingerprint-induced flakiness; keep anti-fixation. |
| staging | "strong" | Production parity. |
| prod | "strong" | Production. |

The config key is `LOGIN_SESSION_PROTECTION`. It defaults to
`"strong"` in `BaseConfig`, and is overridden to `"basic"` in
`TestConfig`.

The app factory reads it:

```python
login_manager.session_protection = app.config.get(
    "LOGIN_SESSION_PROTECTION", "strong"
)
```

---

## Consequences

### Positive

- **Production runs "strong".** Session hijacking by a stolen cookie
  is mitigated in dev, staging, and production by tying the session
  to the client's IP and User-Agent.
- **Tests run "basic".** Anti-fixation protection (session ID
  regeneration on login) still applies; only the fingerprint check
  is relaxed. The test suite stops chasing the class of flaky
  failures described in the Context section.
- **One config key.** The behaviour is not a code branch; it is a
  value. A future environment (e.g. a test-staging hybrid) sets it
  to whatever it needs without a code change.
- **The default is safe.** `BaseConfig` sets `"strong"`. An
  environment that forgets to set the key inherits the stricter
  behaviour.

### Negative

- **The test suite does not exercise "strong" end to end.** A bug
  in the fingerprint-verification path could pass every test and
  only surface in production. Mitigation: the fingerprint logic is
  Flask-Login's, not ours; we do not modify it. A single
  integration test could exercise `"strong"` explicitly if the risk
  is judged material; it is not, at present.
- **Two configurations to keep in mind.** A developer reading a
  test failure has to remember that `TestConfig` differs from
  production here. Mitigation: this ADR is the reference; the
  config file carries a comment pointing at it.
- **The dev environment defaults to `"strong"`.** A developer on a
  mobile hotspot is logged out when their IP changes. Intentional
  (it matches production), but a paper cut.

### Neutral

- **No behaviour depends on the specific value at runtime.** The
  value is read once, at app creation, and passed to Flask-Login.
  Changing it requires restarting the process.

---

## Alternatives rejected

### A ? `"strong"` everywhere, including tests

Rejected on evidence. The full-suite flakiness in Phase 1 Parts
6-10 cost hours of debugging and produced no security benefit. The
test suite does not benefit from IP and User-Agent fingerprinting;
it benefits from determinism.

### B ? `"basic"` everywhere

Rejected. The whole point of the control is to protect real users
from session hijacking. Dropping it in production to simplify the
test suite is the wrong trade-off in the wrong direction.

### C ? `None` everywhere (disable session protection)

Rejected. This turns off Flask-Login's anti-fixation protection as
well as the fingerprint check. Fixation is a real attack and cheap
to prevent.

### D ? Custom fingerprint logic

Rejected. Flask-Login already provides the mechanism; writing our
own would duplicate a well-tested feature and add a maintenance
burden.

### E ? Condition on `TESTING` rather than a config value

Considered. Reading `app.config["TESTING"]` directly would work and
would avoid the extra config key. Rejected because:

- The config key documents the decision in the environment's own
  settings, not in the code that reads it.
- A future environment (e.g. a mock-production staging) can set the
  value independently of `TESTING`.

---

## Implementation snapshot

| File | Role |
|---|---|
| `app/config.py` | `LOGIN_SESSION_PROTECTION` on `BaseConfig` (`"strong"`) and `TestConfig` (`"basic"`) |
| `app/__init__.py` | Reads the value and assigns it to `login_manager.session_protection` |
| `docs/08_security.md` section 3.6 | Session management ? notes the two values and why |
| `docs/23_handoff.md` section 6.2 | Troubleshooting ? "HTTP test returns 302 to /auth/login despite being logged in" |

Verified:

- Dev server: login persists across requests from a stable browser
  session.
- Test suite: the flaky redirects described in the Context section
  no longer reproduce.
- `flask shell` with `app.config["LOGIN_SESSION_PROTECTION"]` on
  `DevConfig` prints `"strong"`; on `TestConfig` prints `"basic"`.

---

## Revisit criteria

This decision should be revisited if:

- **Flask-Login changes the fingerprint behaviour** in a way that
  affects the `"basic"` mode. The `session_protection` values are
  Flask-Login's; a change to their semantics would flow through.
- **The test suite is moved to a client that provides a stable
  fingerprint.** If a future pytest fixture sets a consistent
  `User-Agent` and the client's IP is stable (it is `127.0.0.1` in
  every test today), `"strong"` could be restored in `TestConfig`
  and the flakiness would not return. The IP instability described
  in the Context section was specific to a fixture pattern that no
  longer exists in the codebase.
- **A security requirement mandates `"strong"` in test
  environments.** An auditor or an internal security review could
  make this mandatory; the change is a one-line config edit.
- **A future environment wants a different value.** The key exists;
  set it. No ADR change required.

None of these is on the roadmap.

---

## References

- ADR-0008 ? Server-side sessions in Redis
- `docs/08_security.md` section 3.6 ? Session management
- `docs/23_handoff.md` section 6.2 ? Troubleshooting
- `app/config.py` ? `LOGIN_SESSION_PROTECTION`
- `app/__init__.py` ? `login_manager.session_protection`
- Flask-Login documentation, "Session Protection"
