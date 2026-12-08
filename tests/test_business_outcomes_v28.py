"""V28 tests: only real entered events, date guards, readiness counts."""
import importlib
import sys
import types
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

@pytest.fixture()
def env(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread':False})
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ('services.outcome_service', 'api.outcomes')
    for name in names: sys.modules.pop(name,None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY,source_name TEXT,snapshot_date DATE,status TEXT,imported_at TIMESTAMP)'))
        c.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY,inn TEXT,name TEXT,ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY,employer_id INTEGER,batch_id INTEGER,sme_category TEXT,employee_count INTEGER,employee_year INTEGER,okved_code TEXT,region_code TEXT,registration_date DATE,annual_income NUMERIC,income_year INTEGER)'))
        c.execute(text("INSERT INTO import_batch VALUES (6,'fns','2026-11-10','COMPLETED',NULL),(7,'fns','2026-11-10','FAILED',NULL)"))
        c.execute(text("INSERT INTO employer VALUES (1,'1234567890','Тестовая фирма',NULL),(2,'0987654321','Другая',NULL)"))
        c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category) VALUES (1,1,6,'MICRO'),(2,2,7,'MICRO')"))
    svc=importlib.import_module('services.outcome_service')
    svc.metadata.reflect(bind=db.engine, only=['import_batch','employer'])
    svc.metadata.create_all(bind=db.engine)
    api=importlib.import_module('api.outcomes')
    yield svc,api,db.engine
    for name in names:sys.modules.pop(name,None)
    db.engine.dispose()


def payload(**updates):
    defaults = dict(batch_id=6,inn='1234567890',scenario='B2B',
                contact_date=date(2026,11,12),status='WON',
                result_date=date(2026,11,13), document_ref='CRM-TEST-001')
    return {**defaults,**updates}


def test_record_confirmation_and_readiness(env):
    svc,_,engine=env
    x=svc.save(**payload())
    assert x['feature_snapshot_precedes_contact'] is True
    rep=svc.report(6)
    assert rep['by_scenario']['B2B']['eligible_labeled']==1
    assert rep['by_scenario']['PAYROLL']['eligible_labeled']==0
    assert rep['rows'][0]['inn']=='1234567890'
    with engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM business_outcome')).scalar()==1
        assert c.execute(text('SELECT COUNT(*) FROM employer_observation')).scalar()==2


def test_exclusion_of_post_event_snapshot(env):
    svc,_,_=env
    result=svc.save(**payload(contact_date=date(2026,11,1),result_date=date(2026,11,2)))
    assert result['feature_snapshot_precedes_contact'] is False
    assert svc.report(6)['by_scenario']['B2B']['eligible_labeled']==0


def test_pending_cannot_be_mislabeled(env):
    svc,_,_=env
    with pytest.raises(ValueError,match='дата результата'):
        svc.save(**payload(status='CONTACTED'))
    with pytest.raises(ValueError,match='дату результата'):
        svc.save(**payload(status='LOST',result_date=None))
    ok=svc.save(**payload(status='CONTACTED',result_date=None,scenario='PAYROLL'))
    assert ok['status']=='CONTACTED'


def test_duplicate_and_wrong_batch_or_inn(env):
    svc,_,_=env
    svc.save(**payload())
    with pytest.raises(ValueError,match='уже сохранено'):
        svc.save(**payload())
    with pytest.raises(ValueError,match='отсутствует'):
        svc.save(**payload(inn='0987654321'))
    with pytest.raises(ValueError,match='завершенную'):
        svc.save(**payload(batch_id=7))


def test_validate_dates_and_document(env):
    svc,_,_=env
    with pytest.raises(ValueError): svc.save(**payload(contact_date=date.today()+timedelta(days=1)))
    with pytest.raises(ValueError): svc.save(**payload(result_date=date(2026,11,10)))
    with pytest.raises(ValueError): svc.save(**payload(document_ref='  '))
    with pytest.raises(ValueError): svc.save(**payload(inn='1234'))
    with pytest.raises(ValueError): svc.save(**payload(scenario='BAD'))


def test_fastapi_response(env):
    _,api,_=env
    app=FastAPI();app.include_router(api.router)
    client=TestClient(app)
    d={k:v.isoformat() if isinstance(v,date) else v for k,v in payload().items()}
    r=client.post('/api/business-outcomes',json=d)
    assert r.status_code==200,r.text
    rep=client.get('/api/business-outcomes/batches/6')
    assert rep.status_code==200,rep.text
    assert len(rep.json()['rows'])==1
    assert client.post('/api/business-outcomes',json=d).status_code==422


def test_complete_pending_once(env):
    svc, _, engine = env
    item = svc.save(**payload(status='CONTACTED',result_date=None))
    result = svc.complete(outcome_id=item['outcome_id'],status='WON',
                          result_date=date(2026,11,15),document_ref='CRM-OUTCOME-155')
    assert result['updated']
    with engine.connect() as c:
        row=c.execute(text('SELECT document_ref,result_document_ref,status FROM business_outcome')).first()
        assert row==('CRM-TEST-001','CRM-OUTCOME-155','WON')
    with pytest.raises(ValueError, match='уже зафиксирован'):
        svc.complete(outcome_id=item['outcome_id'],status='LOST',
                     result_date=date(2026,11,16),document_ref='CRM-OUTCOME-156')
    assert svc.report(6)['by_scenario']['B2B']['eligible_labeled']==1


def test_complete_api_rejects_invalid(env):
    _,api,_=env
    client=TestClient(FastAPI())
    client.app.include_router(api.router)
    assert client.post('/api/business-outcomes/999/complete',json={'status':'WON',
           'result_date':'2026-11-15','document_ref':'CRM-DOC'}).status_code==422
