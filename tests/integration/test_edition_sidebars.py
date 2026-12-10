"""Edition sidebar split tests (Phase 13, s54).

Verifies sacco / hybrid / moneylender / group editions each render their
own sidebar template, with expected sections present and absent.
"""

import uuid

import pytest


def _provision_and_login(client, app, edition):
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    slug = f"{edition}-{uuid.uuid4().hex[:8]}"
    with app.app_context():
        ProvisioningService.create(
            slug=slug,
            name=f"{edition.title()} Test",
            edition=edition,
            admin_email=f"admin@{slug}.test",
            admin_password="test-password-1",
        )
    base_domain = app.config.get("BASE_DOMAIN", "localhost")
    host = f"{slug}.{base_domain}"
    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "test-password-1"},
        headers={"Host": host},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), f"login failed for {edition}: {resp.status_code}"
    return host


@pytest.mark.parametrize(
    "edition,markers_in,markers_out",
    [
        ("sacco", ["Savings products", "Dividends", "Governance"], []),
        ("hybrid", ["Savings products", "Dividends", "Governance"], []),
        ("moneylender", ["Loan accounts"], ["Savings products", "Dividends", "Governance"]),
    ],
)
def test_sidebar_edition_split(app, client, edition, markers_in, markers_out):
    host = _provision_and_login(client, app, edition)
    r = client.get("/", headers={"Host": host}, follow_redirects=False)
    assert r.status_code == 200, f"GET / failed for {edition}: {r.status_code}"
    body = r.data.decode("utf-8", errors="replace")
    for m in markers_in:
        assert m in body, f"{edition} sidebar missing '{m}'"
    for m in markers_out:
        assert m not in body, f"{edition} sidebar should not contain '{m}'"


def test_sidebar_group_renders(app, client):
    host = _provision_and_login(client, app, "group")
    r = client.get("/", headers={"Host": host}, follow_redirects=False)
    assert r.status_code in (200, 302, 303), f"group edition dashboard failed: {r.status_code}"
