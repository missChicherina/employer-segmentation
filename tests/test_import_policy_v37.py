"""V37: server guards, regression reproduction and detection of demonstrative source labels."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_outcome_import_audit_v33 import env, CSV


def client_for(api):
    app=FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def upload(client, content=CSV, **fields):
    return client.post('/api/outcome-csv/import',
        data={'batch_id':'6','dry_run':'false',**fields},
        files={'file':('example.csv',content,'text/csv')})


def test_policy_can_identify_installed_backend(env):
    _, api, _ = env
    resp=client_for(api).get('/api/outcome-csv/import-policy')
    assert resp.status_code==200
    data=resp.json()
    assert data['version']==37
    assert data['real_requires_confirmation'] and data['demo_excluded_from_ml']


def test_commit_missing_confirmation_does_not_write(env):
    _, api, engine=env
    resp=upload(client_for(api))
    assert resp.status_code==422
    with engine.connect() as c:
        assert c.execute(text('SELECT count(*) FROM outcome_import_audit')).scalar()==0
        assert c.execute(text('SELECT count(*) FROM business_outcome')).scalar()==0


def test_conflicting_flags_does_not_write(env):
    _, api, engine=env
    resp=upload(client_for(api), is_demo='true', confirmed_real='true')
    assert resp.status_code==422
    with engine.connect() as c:
        assert c.execute(text('SELECT count(*) FROM outcome_import_audit')).scalar()==0


def test_labeled_educational_csv_cannot_be_imported_as_real(env):
    _, api, engine=env
    content=CSV.replace(b'CRM-TEST-1', 'УЧЕБНЫЙ_ПРИМЕР_01'.encode())
    resp=upload(client_for(api), content, confirmed_real='true')
    assert resp.status_code==422
    with engine.connect() as c:
        assert c.execute(text('SELECT count(*) FROM outcome_import_audit')).scalar()==0


def test_labeled_educational_csv_can_be_imported_as_demo(env):
    _, api, engine=env
    content=CSV.replace(b'CRM-TEST-1', 'УЧЕБНЫЙ_ПРИМЕР_01'.encode())
    resp=upload(client_for(api), content, is_demo='true')
    assert resp.status_code==200, resp.text
    assert resp.json()['is_demo'] is True
    with engine.connect() as c:
        assert c.execute(text('SELECT is_demo FROM outcome_import_audit')).scalar()==1


def test_preview_does_not_require_confirmation_or_write(env):
    _, api, engine=env
    client=client_for(api)
    resp=client.post('/api/outcome-csv/import',data={'batch_id':'6','dry_run':'true'},
        files={'file':('example.csv',CSV,'text/csv')})
    assert resp.status_code==200, resp.text
    assert resp.json()['dry_run'] is True
    with engine.connect() as c:
        assert c.execute(text('SELECT count(*) FROM outcome_import_audit')).scalar()==0
