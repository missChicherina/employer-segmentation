"""V40 attribution tests on isolated SQLite, with no production credentials."""
import base64
from sqlalchemy import text
from fastapi import FastAPI
from fastapi.testclient import TestClient
from security.access_v38 import install_security, hash_password
from test_outcome_import_audit_v33 import env, CSV


def _header(user, password):
    return {'Authorization': 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()}


def test_review_is_attributed_to_server_authenticated_admin(env, monkeypatch):
    svc, api, engine = env
    saved = svc.process_csv(batch_id=6, filename='crm.csv', content=CSV, dry_run=False)
    monkeypatch.setenv('AUTH_ENABLED','true')
    monkeypatch.setenv('ACTION_AUDIT_ENABLED','false')
    monkeypatch.setenv('AUTH_ADMIN_USER','admin')
    monkeypatch.setenv('AUTH_ANALYST_USER','analyst')
    monkeypatch.setenv('AUTH_ADMIN_HASH',hash_password('admin_test_password_1234'))
    monkeypatch.setenv('AUTH_ANALYST_HASH',hash_password('analyst_test_password_1234'))
    app=FastAPI()
    install_security(app)
    app.include_router(api.router)
    client=TestClient(app)
    path=f"/api/outcome-csv/audit/{saved['import_id']}/review"
    body={'batch_id':6, 'decision':'REVIEWED', 'evidence_ref':'Registry reference 123'}
    assert client.post(path,json=body).status_code==401
    assert client.post(path,json=body,headers=_header('analyst','analyst_test_password_1234')).status_code==403
    resp=client.post(path,json={**body,'reviewed_by':'spoofed_operator'},headers=_header('admin','admin_test_password_1234'))
    assert resp.status_code==200,resp.text
    assert resp.json()['reviewed_by']=='admin'
    data=client.get('/api/outcome-csv/audit',params={'batch_id':6},headers=_header('admin','admin_test_password_1234')).json()
    assert data['imports'][0]['reviewed_by']=='admin'
    assert data['imports'][0]['reviewer_role']=='admin'
    with engine.connect() as con:
        row=con.execute(text('select reviewed_by, reviewer_role from outcome_source_review')).first()
        assert tuple(row)==('admin','admin')


def test_legacy_review_has_no_invented_operator(env):
    svc, _, _ = env
    saved=svc.process_csv(batch_id=6,filename='crm.csv',content=CSV,dry_run=False)
    svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REVIEWED',evidence_ref='Legacy document reference')
    a=svc.audit_history(6)['imports'][0]
    assert a['reviewed_by'] is None and a['reviewer_role'] is None


def test_service_rejects_forged_non_admin_actor(env):
    svc, _, engine = env
    saved=svc.process_csv(batch_id=6,filename='crm.csv',content=CSV,dry_run=False)
    import pytest
    with pytest.raises(ValueError):
        svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REVIEWED',
            evidence_ref='Internal review document',reviewed_by='analyst',reviewer_role='analyst')
    with engine.connect() as con:
        assert con.execute(text('select count(*) from outcome_source_review')).scalar()==0
