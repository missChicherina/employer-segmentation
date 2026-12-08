"""V32 independent tests, no real banking data written."""
import importlib
import sys
import types
from datetime import date
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from fastapi import FastAPI
from fastapi.testclient import TestClient

@pytest.fixture()
def env(monkeypatch):
    db=types.ModuleType('database')
    db.engine=create_engine('sqlite+pysqlite:///:memory:',poolclass=StaticPool,
                            connect_args={'check_same_thread':False})
    monkeypatch.setitem(sys.modules,'database',db)
    names=('services.outcome_service','services.outcome_csv_service','api.outcome_csv')
    for n in names:sys.modules.pop(n,None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY,source_name TEXT,snapshot_date DATE,status TEXT,imported_at TIMESTAMP)'))
        c.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY,inn TEXT,name TEXT,ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY,employer_id INTEGER,batch_id INTEGER,sme_category TEXT,employee_count INTEGER,employee_year INTEGER,okved_code TEXT,region_code TEXT,registration_date DATE,annual_income NUMERIC,income_year INTEGER)'))
        c.execute(text("INSERT INTO import_batch VALUES (6,'fns','2026-11-10','COMPLETED',NULL)"))
        c.execute(text("INSERT INTO employer VALUES (1,'1234567890','A',NULL),(2,'0987654321','B',NULL)"))
        c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id) VALUES (1,1,6),(2,2,6)"))
    outcome=importlib.import_module('services.outcome_service')
    outcome.metadata.reflect(bind=db.engine, only=["import_batch","employer"]); outcome.metadata.create_all(bind=db.engine)
    service=importlib.import_module('services.outcome_csv_service')
    api=importlib.import_module('api.outcome_csv')
    yield service,api,db.engine
    for n in names:sys.modules.pop(n,None)
    db.engine.dispose()

HEAD='inn;scenario;contact_date;status;result_date;document_ref\n'
ROW='1234567890;B2B;2026-11-12;WON;2026-11-13;CRM-REAL-1\n'
ROW2='0987654321;PAYROLL;2026-11-15;CONTACTED;;CRM-REAL-2\n'
def csv_bytes(*rows):return (HEAD+''.join(rows)).encode()

def test_preview_no_write_then_atomic_commit(env):
    svc,_,db=env
    preview=svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW,ROW2),dry_run=True)
    assert preview['rows']==2 and preview['statuses']['CONTACTED']==1
    with db.connect() as c:assert c.execute(text('select count(*) from business_outcome')).scalar()==0
    final=svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW,ROW2),dry_run=False)
    assert final['saved']==2
    with db.connect() as c:assert c.execute(text('select count(*) from business_outcome')).scalar()==2

def test_repeated_import_rejected_no_extra_rows(env):
    svc,_,db=env
    svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW),dry_run=False)
    with pytest.raises(ValueError,match='уже сохранены'):
        svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW),dry_run=False)
    with db.connect() as c:assert c.execute(text('select count(*) from business_outcome')).scalar()==1

def test_file_duplicate_and_unknown_inn_rejected(env):
    svc,_,db=env
    with pytest.raises(ValueError,match='дубликат'):
        svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW,ROW),dry_run=False)
    with pytest.raises(ValueError,match='отсутствуют'):
        svc.process_csv(batch_id=6,filename='crm.csv',content=csv_bytes(ROW,ROW2.replace('0987654321','1111111111')),dry_run=False)
    with db.connect() as c:assert c.execute(text('select count(*) from business_outcome')).scalar()==0

def test_invalid_status_and_dates(env):
    svc,_,_=env
    with pytest.raises(ValueError):svc.parse_file(csv_bytes(ROW.replace('WON','FAKE')))
    with pytest.raises(ValueError):svc.parse_file(csv_bytes(ROW.replace('2026-11-13','2026-11-01')))
    with pytest.raises(ValueError):svc.parse_file(csv_bytes(ROW.replace('2026-11-13','')))

def test_bad_encoding_header_limit(env):
    svc,_,_=env
    for data in [b'\xff',b'',b'bad;header\n1;2\n',b'A'*(svc.MAX_BYTES+1)]:
        with pytest.raises(ValueError):svc.parse_file(data)

def test_api_preview_and_commit(env):
    _,api,db=env
    app=FastAPI();app.include_router(api.router);client=TestClient(app)
    form={'batch_id':'6','dry_run':'true'}
    response=client.post('/api/outcome-csv/import',data=form,files={'file':('crm.csv',csv_bytes(ROW),'text/csv')})
    assert response.status_code==200,response.text
    with db.connect() as c:assert c.execute(text('select count(*) from business_outcome')).scalar()==0
    response=client.post('/api/outcome-csv/import',data={**form,'dry_run':'false','confirmed_real':'true'},files={'file':('crm.csv',csv_bytes(ROW),'text/csv')})
    assert response.status_code==200,response.text
    assert response.json()['saved']==1
