"""Pass 1 tests for the password gate's pure comparator (constant-time)."""
from __future__ import annotations

from app.ui.auth import _password_matches


def test_correct_password_matches():
    assert _password_matches("hunter2", "hunter2") is True


def test_wrong_password_rejected():
    assert _password_matches("nope", "hunter2") is False


def test_empty_never_matches():
    assert _password_matches("", "hunter2") is False
    assert _password_matches("", "") is False


def test_unicode_password_round_trip():
    assert _password_matches("पासवर्ड-✓", "पासवर्ड-✓") is True
    assert _password_matches("पासवर्ड", "पासवर्ड-✓") is False
