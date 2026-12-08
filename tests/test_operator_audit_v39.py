import base64
from fastapi import FastAPI
from fastapi.testclient import TestClient
from security import action_audit_v39
from security.access_v38 import hash_password, install_security
from api.operator_audit import router


def credentials(user, password):
    encoded = base64.b64encode(f'{user}:{password}'.encode()).decode()
    return {'Authorization': 'Basic ' + encoded}


def make_app(monkeypatch):
    monkeypatch.setenv('AUTH_ENABLED', 'true')
    monkeypatch.setenv('ACTION_AUDIT_ENABLED', 'true')
    monkeypatch.setenv('AUTH_ADMIN_USER', 'admin')
    monkeypatch.setenv('AUTH_ANALYST_USER', 'analyst')
    monkeypatch.setenv('AUTH_ADMIN_HASH', hash_password('administrator_password_123'))
    monkeypatch.setenv('AUTH_ANALYST_HASH', hash_password('analyst_password_12345'))
    app = FastAPI()
    install_security(app)
    app.include_router(router)

    @app.post('/api/write/{item_id}')
    def write(item_id: int):
        return {'item_id': item_id}

    @app.get('/api/read')
    def read():
        return {'ok': True}

    return TestClient(app)


def test_mutation_audited_without_request_content(monkeypatch):
    calls = []
    monkeypatch.setattr(action_audit_v39, 'start_action', lambda **kw: calls.append(('start', kw)) or 17)
    monkeypatch.setattr(action_audit_v39, 'finish_action', lambda a, s: calls.append(('finish', a, s)))
    client = make_app(monkeypatch)
    h = credentials('admin', 'administrator_password_123')
    assert client.post('/api/write/123?secret=SHOULD_NOT_STORE', headers=h, json={'password':'SHOULD_NOT_STORE'}).status_code == 200
    assert len(calls) == 2
    assert calls[0][1]['path'] == '/api/write/123'
    assert calls[1] == ('finish', 17, 200)
    assert client.get('/api/read', headers=h).status_code == 200
    assert len(calls) == 2


def test_audit_failure_denies_mutation(monkeypatch):
    def broken(**kwargs):
        raise RuntimeError('unavailable')
    monkeypatch.setattr(action_audit_v39, 'start_action', broken)
    client = make_app(monkeypatch)
    assert client.post('/api/write/1', headers=credentials('admin','administrator_password_123')).status_code == 503


def test_analyst_cannot_read_audit_or_write(monkeypatch):
    monkeypatch.setattr('api.operator_audit.recent_actions', lambda n: [])
    client = make_app(monkeypatch)
    h = credentials('analyst', 'analyst_password_12345')
    assert client.get('/api/operator-audit/recent', headers=h).status_code == 403
    assert client.post('/api/write/1', headers=h).status_code == 403
    assert client.get('/api/operator-audit/recent').status_code == 401


def test_admin_read_audit(monkeypatch):
    monkeypatch.setattr('api.operator_audit.recent_actions', lambda n: [{'audit_id': 1}])
    client = make_app(monkeypatch)
    response = client.get('/api/operator-audit/recent', headers=credentials('admin','administrator_password_123'))
    assert response.status_code == 200
    assert response.json()['items'] == [{'audit_id': 1}]


def test_normalized_path():
    assert action_audit_v39.normalized_path('/api/write/42') == '/api/write/{id}'
    assert action_audit_v39.normalized_path('/api/write/fixed') == '/api/write/fixed'
