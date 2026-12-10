"""
Field encryption: blind index behavior.
"""

from app.core.security.crypto import blind_index


def test_blind_index_is_deterministic_within_tenant(app):
    with app.app_context():
        h1 = blind_index("CM1234567ABCD", tenant_id=1)
        h2 = blind_index("CM1234567ABCD", tenant_id=1)
        assert h1 == h2


def test_blind_index_differs_across_tenants(app):
    with app.app_context():
        h1 = blind_index("CM1234567ABCD", tenant_id=1)
        h2 = blind_index("CM1234567ABCD", tenant_id=2)
        assert h1 != h2
