"""Integration tests for OtpService (ADR-0050 section 2.1).

Covers:
  - send() happy path: MemberOtp row + SmsOutbox row with critical=True
  - send() silent on unknown member (anti-enumeration)
  - send() rate limit: 3 per member per hour
  - verify() happy path: consumed_at set, member_id returned
  - verify() wrong code: attempts incremented
  - verify() exhausts after 5 wrong attempts
  - verify() on expired row: returns None
  - verify() on consumed row: cannot reuse

The plaintext OTP code is captured from SmsOutbox.context_json["code"],
so these tests exercise the full send -> verify loop without mocking
SmsService. That verifies the critical=True plumbing end-to-end.
"""

import datetime as dt
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import MemberOtp
from app.tenants.identity.services.otp_service import OtpService
from app.tenants.notifications.models import SmsOutbox


def _make_member(app, tenant):
    """Create a test member via the canonical service path. Returns a
    detached dict so callers can use it inside any context."""
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tid).first()
            m = MemberService.create(
                tenant_id=tid,
                actor_id=None,
                data={
                    "first_name": f"Otp{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


@pytest.fixture
def sms_enabled(app, tenant):
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                TenantFeatureFlag(
                    flag="sms_notifications",
                    enabled=True,
                )
            )
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).delete()
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)


def _get_plaintext_code(app, tenant):
    """Read the OTP code from the most recent SmsOutbox row."""
    with app.app_context():
        with use_tenant(tenant):
            row = (
                SmsOutbox.query.filter_by(template_code="member_otp")
                .order_by(SmsOutbox.id.desc())
                .first()
            )
            assert row is not None, "no member_otp SMS was enqueued"
            return row.context_json["code"]


# ---------------------------------------------------------------------------
# send()
# ---------------------------------------------------------------------------


def test_send_creates_member_otp_row(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

            rows = MemberOtp.query.filter_by(member_id=m["id"]).all()
            assert len(rows) == 1
            row = rows[0]
            assert row.code_hash
            assert len(row.code_hash) > 20  # Argon2id output
            assert row.attempts == 0
            assert row.consumed_at is None
            now = datetime.now(UTC)
            expires = row.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            assert expires > now


def test_send_enqueues_critical_sms(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

            outbox = SmsOutbox.query.filter_by(
                template_code="member_otp",
            ).first()
            assert outbox is not None
            assert outbox.critical is True, "OTP SMS must be critical=True to bypass opt-out"
            assert outbox.recipient_member_id == m["id"]
            assert outbox.status == "pending"
            assert "code" in outbox.context_json
            assert outbox.context_json["expires_minutes"] == 10


def test_send_silent_on_unknown_member(app, tenant, sms_enabled):
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send("NOT-A-MEMBER-NO")
            db.session.commit()
            assert MemberOtp.query.count() == 0
            assert (
                SmsOutbox.query.filter_by(
                    template_code="member_otp",
                ).count()
                == 0
            )


def test_send_rate_limit_3_per_hour(app, tenant, sms_enabled):
    # TESTING mode relaxes the send limit to 1000 for dev quality-of-life.
    # Force the production gate via the explicit override so this test
    # exercises the real 3/hour control.
    app.config["OTP_SEND_LIMIT_OVERRIDE"] = 3
    try:
        m = _make_member(app, tenant)
        with app.app_context():
            with use_tenant(tenant):
                for _ in range(5):
                    OtpService.send(m["member_no"])
                    db.session.commit()
                assert MemberOtp.query.filter_by(member_id=m["id"]).count() == 3
                assert (
                    SmsOutbox.query.filter_by(
                        template_code="member_otp",
                    ).count()
                    == 3
                )
    finally:
        app.config.pop("OTP_SEND_LIMIT_OVERRIDE", None)


# ---------------------------------------------------------------------------
# verify()
# ---------------------------------------------------------------------------


def test_verify_succeeds_with_correct_code(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

        code = _get_plaintext_code(app, tenant)

        with use_tenant(tenant):
            result = OtpService.verify(m["member_no"], code)
            assert result == m["id"]
            db.session.commit()

            row = MemberOtp.query.filter_by(member_id=m["id"]).first()
            assert row.consumed_at is not None


def test_verify_fails_with_wrong_code(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

        code = _get_plaintext_code(app, tenant)
        wrong = "000000" if code != "000000" else "111111"

        with use_tenant(tenant):
            assert OtpService.verify(m["member_no"], wrong) is None
            db.session.commit()
            row = MemberOtp.query.filter_by(member_id=m["id"]).first()
            assert row.attempts == 1


def test_verify_exhausts_after_5_attempts(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

        code = _get_plaintext_code(app, tenant)
        wrong = "000000" if code != "000000" else "111111"

        with use_tenant(tenant):
            for _ in range(5):
                assert OtpService.verify(m["member_no"], wrong) is None
                db.session.commit()
            # Even the correct code fails once attempts == ATTEMPTS_PER_ROW
            assert OtpService.verify(m["member_no"], code) is None


def test_verify_fails_on_expired_row(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

        code = _get_plaintext_code(app, tenant)

        with use_tenant(tenant):
            row = MemberOtp.query.filter_by(member_id=m["id"]).first()
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            db.session.commit()
            assert OtpService.verify(m["member_no"], code) is None


def test_verify_consumed_row_cannot_reuse(app, tenant, sms_enabled):
    m = _make_member(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            OtpService.send(m["member_no"])
            db.session.commit()

        code = _get_plaintext_code(app, tenant)

        with use_tenant(tenant):
            assert OtpService.verify(m["member_no"], code) == m["id"]
            db.session.commit()
            # Second verify with same code returns None (consumed)
            assert OtpService.verify(m["member_no"], code) is None
