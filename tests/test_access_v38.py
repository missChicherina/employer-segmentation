"""Standalone V38 guard tests, no PostgreSQL and no application imports."""
import base64
import os
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from security.access_v38 import (
    hash_password, verify_password, parse_identity, permitted, Identity,
    install_security,
)


def test_hash_is_salted_and_verifies():
    one = hash_password('this_is_a_long_password')
    two = hash_password('this_is_a_long_password')
    assert one != two
    assert verify_password('this_is_a_long_password', one)
    assert not verify_password('wrong_password', one)
    assert not verify_password('x', 'invalid')


def test_read_only_and_write_roles():
    analyst = Identity('analyst', 'analyst')
    admin = Identity('admin', 'admin')
    assert permitted(analyst, 'GET', '/api/health')
    assert not permitted(analyst, 'POST', '/api/imports')
    assert not permitted(analyst, 'POST', '/api/outcome-csv/import')
    assert not permitted(analyst, 'POST', '/api/outcome-csv/audit/1/review')
    assert permitted(admin, 'POST', '/api/outcome-csv/audit/1/review')


def test_protection_enabled(monkeypatch):
    monkeypatch.setenv('AUTH_ENABLED', 'true')
    monkeypatch.setenv('AUTH_ADMIN_HASH', hash_password('admin_password_123'))
    monkeypatch.setenv('AUTH_ANALYST_HASH', hash_password('analyst_password_123'))
    monkeypatch.setenv('AUTH_ADMIN_USER', 'admin')
    monkeypatch.setenv('AUTH_ANALYST_USER', 'analyst')
    app = FastAPI()
    install_security(app)

    @app.get('/api/health')
    def health():
        return {'ok': True}

    @app.post('/api/imports')
    def write():
        return {'ok': True}

    @app.get('/dashboard')
    def page():
        return {'ok': True}

    client = TestClient(app)
    assert client.get('/api/health').status_code == 401
    assert client.get('/dashboard').status_code == 200
    analyst = {'Authorization': 'Basic ' + base64.b64encode(b'analyst:analyst_password_123').decode()}
    admin = {'Authorization': 'Basic ' + base64.b64encode(b'admin:admin_password_123').decode()}
    assert client.get('/api/health', headers=analyst).status_code == 200
    assert client.post('/api/imports', headers=analyst).status_code == 403
    assert client.post('/api/imports', headers=admin).status_code == 200
    assert client.get('/api/health', headers={'Authorization': 'Basic wrong'}).status_code == 401


def test_missing_hash_fails_closed(monkeypatch):
    monkeypatch.setenv('AUTH_ENABLED', 'true')
    monkeypatch.delenv('AUTH_ADMIN_HASH', raising=False)
    monkeypatch.delenv('AUTH_ANALYST_HASH', raising=False)
    with pytest.raises(RuntimeError):
        install_security(FastAPI())
