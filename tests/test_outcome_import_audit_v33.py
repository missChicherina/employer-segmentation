"""V33 provenance verification on an isolated SQLite database; no user/CRM data."""
import importlib
import sys
import types
from datetime import date
import hashlib

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from fastapi import FastAPI
from fastapi.testclient import TestClient

MODULES = ('services.outcome_service', 'services.outcome_csv_service', 'api.outcome_csv',
           'services.outcome_readiness_service', 'services.outcome_temporal_service',
           'services.outcome_dataset_service', 'services.outcome_feature_timing_service')

@pytest.fixture()
def env(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread':False})
    monkeypatch.setitem(sys.modules, 'database', db)
    for name in MODULES: sys.modules.pop(name,None)
    with db.engine.begin() as con:
        con.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY,source_name TEXT,snapshot_date DATE,status TEXT,imported_at TIMESTAMP)'))
        con.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY,inn TEXT,name TEXT,ogrn TEXT)'))
        con.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY,employer_id INTEGER,batch_id INTEGER,sme_category TEXT,employee_count INTEGER,employee_year INTEGER,okved_code TEXT,region_code TEXT,registration_date DATE,annual_income NUMERIC,income_year INTEGER)'))
        con.execute(text("INSERT INTO import_batch VALUES (6,'fns','2026-11-10','COMPLETED',NULL)"))
        con.execute(text("INSERT INTO employer VALUES (1,'1234567890','A',NULL),(2,'0987654321','B',NULL)"))
        con.execute(text('INSERT INTO employer_observation (observation_id,employer_id,batch_id) VALUES (1,1,6),(2,2,6)'))
    outcome=importlib.import_module('services.outcome_service')
    outcome.metadata.reflect(bind=db.engine, only=["import_batch","employer"])
    outcome.metadata.create_all(db.engine)
    service=importlib.import_module('services.outcome_csv_service')
    api=importlib.import_module('api.outcome_csv')
    yield service,api,db.engine
    for name in MODULES: sys.modules.pop(name,None)
    db.engine.dispose()

CSV=('inn;scenario;contact_date;status;result_date;document_ref\n'
     '1234567890;B2B;2026-11-12;WON;2026-11-13;CRM-TEST-1\n'
     '0987654321;PAYROLL;2026-11-15;CONTACTED;;CRM-TEST-2\n').encode()

def test_preview_never_writes_audit_or_events(env):
    svc, _, engine=env
    resp=svc.process_csv(batch_id=6,filename='sensitive_client_file.csv',content=CSV,dry_run=True)
    assert resp['rows']==2
    with engine.connect() as con:
        assert con.execute(text('select count(*) from outcome_import_audit')).scalar()==0
        assert con.execute(text('select count(*) from business_outcome')).scalar()==0

def test_commit_creates_one_audit_and_linked_rows(env):
    svc,_,engine=env
    resp=svc.process_csv(batch_id=6,filename='personal_customer_list.csv',content=CSV,dry_run=False)
    assert resp['saved']==2 and resp['import_id']>0
    report=svc.audit_history(6)
    assert len(report['imports'])==1
    row=report['imports'][0]
    assert row['sha256']==hashlib.sha256(CSV).hexdigest()
    assert (row['records'],row['linked_records'],row['b2b'],row['payroll'],row['won'],row['pending'])==(2,2,1,1,1,1)
    with engine.connect() as con:
        assert con.execute(text('select count(*) from business_outcome where import_id=:i'),{'i':resp['import_id']}).scalar()==2
        assert 'personal_customer_list' not in repr(con.execute(text('select * from outcome_import_audit')).mappings().all())

def test_repeat_file_does_not_create_extra_audit(env):
    svc,_,engine=env
    svc.process_csv(batch_id=6,filename='crm.csv',content=CSV,dry_run=False)
    with pytest.raises(ValueError):
        svc.process_csv(batch_id=6,filename='crm.csv',content=CSV,dry_run=False)
    with engine.connect() as con:
        assert con.execute(text('select count(*) from outcome_import_audit')).scalar()==1
        assert con.execute(text('select count(*) from business_outcome')).scalar()==2

def test_invalid_file_does_not_write_anything(env):
    svc,_,engine=env
    with pytest.raises(ValueError):
        svc.process_csv(batch_id=6,filename='crm.csv',content=CSV.replace(b'0987654321',b'1111111111'),dry_run=False)
    with engine.connect() as con:
        assert con.execute(text('select count(*) from outcome_import_audit')).scalar()==0

def test_api_audit_empty_and_populated(env):
    _,api,_=env
    app=FastAPI();app.include_router(api.router);client=TestClient(app)
    assert client.get('/api/outcome-csv/audit',params={'batch_id':6}).json()['imports']==[]
    resp=client.post('/api/outcome-csv/import',data={'batch_id':'6','dry_run':'false','confirmed_real':'true'},
                     files={'file':('crm.csv',CSV,'text/csv')})
    assert resp.status_code==200,resp.text
    data=client.get('/api/outcome-csv/audit',params={'batch_id':6}).json()
    assert data['imports'][0]['linked_records']==2
    assert client.get('/api/outcome-csv/audit',params={'batch_id':999}).status_code==422

def test_manual_records_not_claimed_as_imported(env):
    svc,_,engine=env
    with engine.begin() as con:
        con.execute(text("INSERT INTO business_outcome (batch_id,employer_id,scenario,contact_date,status,document_ref) VALUES (6,1,'B2B','2026-11-18','CONTACTED','MANUAL-TEST')"))
    assert svc.audit_history(6)['imports']==[]
    with engine.connect() as con:
        assert con.execute(text('select import_id from business_outcome')).scalar() is None
