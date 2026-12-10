"""Smoke test: new portal detail endpoints are registered."""


def test_loan_and_application_detail_routes_registered(app):
    rules = [str(r.rule) for r in app.url_map.iter_rules()]
    assert "/portal/api/loans/<int:loan_id>" in rules
    assert "/portal/api/applications/<int:app_id>" in rules
