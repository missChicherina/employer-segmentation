"""Keep legacy API contract tests independent of operator credentials.

The isolated security tests explicitly switch authorization back on. The
application's .env is never edited; this module affects pytest only.
"""
import os
import pytest

# Collection-time imports of main.py should not require workstation secrets.
os.environ['AUTH_ENABLED'] = 'false'
os.environ['ACTION_AUDIT_ENABLED'] = 'false'


@pytest.fixture(autouse=True)
def legacy_tests_have_no_operator_session(monkeypatch):
    # Authorization is exercised separately in test_access_v38,
    # test_review_attribution_v40 and test_operator_audit_v39.
    monkeypatch.setenv('AUTH_ENABLED', 'false')
    monkeypatch.setenv('ACTION_AUDIT_ENABLED', 'false')
