from pathlib import Path
from datetime import date
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
import pytest
from services.data03_ml import indexed, read, ROOT, run
from services.data03_db import load_snapshot, load_bank_inputs
from hashlib import sha256

@pytest.fixture
def dataset_db():
    engine=create_engine('sqlite+pysqlite:///:memory:')
    with engine.begin() as c:
        for ddl in [
          'CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, imported_at TIMESTAMP, status TEXT, snapshot_date DATE)',
          'CREATE TABLE employer (employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT, ogrn TEXT)',
          'CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)',
          'CREATE TABLE outcome_import_audit (import_id INTEGER PRIMARY KEY, batch_id INTEGER, sha256 TEXT, is_demo BOOLEAN)',
          'CREATE TABLE business_outcome (outcome_id INTEGER PRIMARY KEY, batch_id INTEGER, employer_id INTEGER, import_id INTEGER, scenario TEXT, contact_date DATE, status TEXT, result_date DATE)',
          'CREATE TABLE enrichment_import (import_id INTEGER PRIMARY KEY, batch_id INTEGER, sha256 TEXT, source_snapshot_date DATE, source_code TEXT)',
          'CREATE TABLE enrichment_record (record_id INTEGER PRIMARY KEY, import_id INTEGER, employer_id INTEGER, registration_date DATE, annual_income NUMERIC, income_year INTEGER)']:
            c.execute(text(ddl))
        base=indexed('2025_employers.csv'); ids={k:i for i,k in enumerate(base,1)}
        c.execute(text('INSERT INTO employer (employer_id,inn,name) VALUES (:id,:inn,:name)'),[dict(id=ids[k],inn=k,name=r['name']) for k,r in base.items()])
        for year,batch in [(2023,11),(2024,12),(2025,13)]:
            c.execute(text('INSERT INTO import_batch (batch_id,source_name,status,snapshot_date) VALUES (:b,:n,\'COMPLETED\',:d)'),dict(b=batch,n=f'{year}_employers.csv',d=f'{year+1}-08-10'))
            rows=indexed(f'{year}_employers.csv')
            c.execute(text('INSERT INTO employer_observation (employer_id,batch_id,sme_category,employee_count,employee_year,okved_code,region_code) VALUES (:eid,:b,:sme_category,:employee_count,:employee_year,:okved_code,:region_code)'),[dict(r,eid=ids[k],b=batch,employee_count=r['employee_count'] or None,employee_year=r['employee_year'] or None) for k,r in rows.items()])
        c.execute(text('INSERT INTO outcome_import_audit VALUES (1,13,:h,1)'),dict(h=sha256((ROOT/'2025_crm_B2B_PAYROLL.csv').read_bytes()).hexdigest()))
        c.execute(text('INSERT INTO business_outcome (batch_id,employer_id,import_id,scenario,contact_date,status,result_date) VALUES (13,:eid,1,:scenario,:contact_date,:status,:result_date)'),[dict(r,eid=ids[r['inn']],result_date=r['result_date'] or None) for r in read('2025_crm_B2B_PAYROLL.csv',';')])
        c.execute(text("INSERT INTO enrichment_import VALUES (1,13,:h,'2026-07-15','OTHER_DOCUMENTED')"),dict(h=sha256((ROOT/'2025_enrichment.csv').read_bytes()).hexdigest()))
        c.execute(text('INSERT INTO enrichment_record (import_id,employer_id,registration_date,annual_income,income_year) VALUES (1,:eid,:registration_date,:annual_income,:income_year)'),[dict(r,eid=ids[r['inn']]) for r in read('2025_enrichment.csv')])
    yield engine
    engine.dispose()

def test_database_bound_training(dataset_db):
    with Session(dataset_db) as session:
        data={y:load_snapshot(session,b,y) for y,b in [(2023,11),(2024,12),(2025,13)]}
        crm,extra=load_bank_inputs(session,13)
        assert len(crm)==len(extra)==1000
        for scenario in ['B2B','PAYROLL','TRANSITIONS']:
            result=run(scenario,'9908000019',datasets=data,crm_rows=crm,enrichment_rows=extra)
            assert result['test_count']>30 and result['production_approved'] is False
        with pytest.raises(ValueError): load_snapshot(session,13,2024)

def test_bank_events_cannot_be_promoted_or_modified(dataset_db):
    with dataset_db.begin() as c:
        c.execute(text('UPDATE outcome_import_audit SET is_demo=0'))
    with Session(dataset_db) as s, pytest.raises(ValueError): load_bank_inputs(s,13)
    with dataset_db.begin() as c:
        c.execute(text('UPDATE outcome_import_audit SET is_demo=1'))
        c.execute(text("UPDATE business_outcome SET status='LOST' WHERE status='WON'"))
    with Session(dataset_db) as s, pytest.raises(ValueError,match='отличаются'): load_bank_inputs(s,13)

def test_api_uses_selected_database_rows(dataset_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.data03_ml import router
    import database
    monkeypatch.setattr(database,'engine',dataset_db)
    app=FastAPI();app.include_router(router)
    # SQLite must be shared between request threads for the API test. The actual
    # SQL queries are covered above; here execute sync handler in the same thread.
    from api.data03_ml import experiment
    r=experiment('TRANSITIONS','9908000019',13,12,11)
    assert r['data_source']=='POSTGRESQL_DATA03'
    assert r['batch_ids']=={'2023':11,'2024':12,'2025':13}
    assert r['prediction_period'].startswith('2025 → 2026')

def test_compare_requires_equal_observation_protocol():
    from services.ml_showcase_service import comparison_key
    a={'protocol':'p','features':['x'],'split':{'train_observation_ids':[1,2],'test_observation_ids':[3]}}
    assert comparison_key(a)==comparison_key({**a,'best_model':'different'})
    assert comparison_key(a)!=comparison_key({**a,'split':{'train_observation_ids':[2,3],'test_observation_ids':[1]}})
    assert comparison_key({}) is None

def test_readonly_preflight_reports_missing_tables(dataset_db):
    from scripts.check_schema import check
    with dataset_db.connect() as c:
        problems=check(c)
    assert 'Нет таблицы historical_batch_source' in problems
    assert 'Нет таблицы import_batch' not in problems

@pytest.mark.parametrize('scenario',['B2B','PAYROLL','TRANSITIONS'])
def test_rc3_save_and_reload_without_fit(dataset_db,monkeypatch,scenario):
    import database
    from services.temporal_registry import RegistryBase,train,listing,predict
    import services.working_records,services.rc3_audit_records
    monkeypatch.setattr(database,'engine',dataset_db)
    RegistryBase.metadata.create_all(dataset_db)
    result=train(scenario,'9908000019',13,12 if scenario=='TRANSITIONS' else None,11 if scenario=='TRANSITIONS' else None)
    run_id=result['saved_run_id']
    assert listing(scenario,13)[0]['run_id']==run_id
    from sklearn.pipeline import Pipeline
    def no_fit(*args,**kwargs):raise AssertionError('Saved prediction must not call fit')
    monkeypatch.setattr(Pipeline,'fit',no_fit)
    reapplied=predict(scenario,run_id,'9908000019')
    assert reapplied['predictions']==result['predictions'] and reapplied['applied_without_training']
    with pytest.raises(ValueError):predict(scenario,run_id,'0000000000')
    with pytest.raises(ValueError):predict('UNKNOWN',run_id,'9908000019')


def test_rc3_working_versions_preserve_original(dataset_db,monkeypatch):
    import database
    from services.temporal_registry import RegistryBase
    from services import working_records as svc
    monkeypatch.setattr(database,'engine',dataset_db)
    RegistryBase.metadata.create_all(dataset_db)
    r=svc.write(13,'9908000019',{'name':'Уточненное имя','employee_count':15},False,'Контроль изменения','admin')
    assert svc.list_current(13)[0]['values']['employee_count']==15
    with pytest.raises(ValueError,match='изменилась'):svc.write(13,'9908000019',{},True,'Устаревшая версия','admin')
    archived=svc.write(13,'9908000019',{},True,'Контроль архива','admin',r['revision_id'])
    assert archived['archived'] and len(svc.history(13,'9908000019'))==2
    with Session(dataset_db) as session:assert load_snapshot(session,13,2025)['9908000019']['employee_count']=='10'
    with pytest.raises(ValueError):svc.write(13,'0000000000',{},False,'Нет организации','admin')
    with pytest.raises(ValueError):svc.write(13,'9908000019',{'employee_count':-1},False,'Проверка','admin',archived['revision_id'])


def test_rc3_control_crm_isolated(dataset_db,monkeypatch):
    import database
    from services.rc3_audit_records import ControlOutcome
    from services import control_crm
    monkeypatch.setattr(database,'engine',dataset_db)
    ControlOutcome.__table__.create(dataset_db)
    values=dict(author='admin',batch_id=13,inn='9908000019',scenario='B2B',contact_date=date(2026,11,25),status='CONTACTED',result_date=None,document_ref='CONTROL-RC3')
    row=control_crm.create(**values)
    assert row['status']=='CONTACTED'
    with pytest.raises(ValueError):control_crm.create(**values)
    with pytest.raises(ValueError):control_crm.create(**{**values,'inn':'0000000000'})
    closed=control_crm.complete(row['outcome_id'],'WON',date(2026,11,26),'CONTROL-CLOSED')
    assert closed['status']=='WON' and closed['document_ref']=='CONTROL-RC3'
    assert control_crm.listing(13)[0]['result_document_ref']=='CONTROL-CLOSED'
    with pytest.raises(ValueError):control_crm.complete(row['outcome_id'],'LOST',date(2026,11,27),'CONTROL-REPEAT')
    with dataset_db.connect() as c:assert c.scalar(text('SELECT COUNT(*) FROM business_outcome'))==1000
