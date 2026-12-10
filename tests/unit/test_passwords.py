"""Unit tests for app.core.security.passwords."""

from app.core.security.passwords import (
    hash_password,
    needs_rehash,
    verify_password,
)


def test_hash_and_verify():
    h = hash_password("correct-horse-battery-staple")
    assert verify_password("correct-horse-battery-staple", h)


def test_wrong_password_fails():
    h = hash_password("correct-horse-battery-staple")
    assert not verify_password("wrong-password", h)


def test_hash_is_argon2id():
    h = hash_password("whatever")
    assert h.startswith("$argon2id$")


def test_same_password_different_hashes():
    """Argon2id uses a random salt per hash."""
    h1 = hash_password("same-password")
    h2 = hash_password("same-password")
    assert h1 != h2
    # But both verify
    assert verify_password("same-password", h1)
    assert verify_password("same-password", h2)


def test_verify_invalid_hash_returns_false():
    """A malformed hash should not raise; verify returns False."""
    assert not verify_password("anything", "not-a-real-hash")


def test_verify_empty_hash_returns_false():
    assert not verify_password("anything", "")


def test_needs_rehash_on_current_parameters():
    """A fresh hash uses the current parameters, so needs_rehash is False."""
    h = hash_password("whatever")
    assert needs_rehash(h) is False


def test_needs_rehash_on_malformed_hash():
    """Should not raise; returns False for unparseable input."""
    assert needs_rehash("not-a-real-hash") is False
