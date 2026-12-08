"""V27 diagnostic experiment: identical folds and no fabricated historical sources."""
import importlib
import sys
import types
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def env(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread': False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ('services.enrichment_service', 'services.enrichment_ml_service', 'api.enrichment_ml')
    for name in names:
        sys.modules.pop(name, None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY,source_name TEXT,snapshot_date DATE,status TEXT,imported_at TIMESTAMP)'))
        c.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY,inn TEXT,name TEXT,ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY,employer_id INTEGER,batch_id INTEGER,sme_category TEXT,employee_count INTEGER,employee_year INTEGER,okved_code TEXT,region_code TEXT,registration_date DATE,annual_income NUMERIC,income_year INTEGER)'))
        c.execute(text("INSERT INTO import_batch VALUES (6,'fns','2026-11-10','COMPLETED',NULL)"))
        for i in range(1, 91):
            count = 2 if i <= 54 else (25 if i <= 72 else 80)
            c.execute(text('INSERT INTO employer VALUES (:id,:inn,:name,NULL)'), {'id':i, 'inn':f'{i:010d}','name':f'ООО ПРИМЕР {i}'})
            c.execute(text('INSERT INTO employer_observation VALUES (:id,:id,6,\'MICRO\',:count,2025,\'46.90\',\'50\',NULL,NULL,NULL)'), {'id':i, 'count':count})
    enrich = importlib.import_module('services.enrichment_service')
    enrich.metadata.reflect(bind=db.engine, only=['import_batch','employer'])
    enrich.metadata.create_all(bind=db.engine)
    svc = importlib.import_module('services.enrichment_ml_service')
    api = importlib.import_module('api.enrichment_ml')
    yield svc, api, db.engine
    for name in names:
        sys.modules.pop(name, None)
    db.engine.dispose()


def enrich_all(engine, *, source_date='2026-09-15', limit=90, income_year=2025):
    with engine.begin() as c:
        c.execute(text("INSERT INTO enrichment_import (import_id,batch_id,source_code,source_title,source_snapshot_date,filename,sha256,matched_count,unmatched_count) VALUES (1,6,'GIR_BO','Проверка',:source,'file.csv','hash',:n,0)"), {'source':source_date,'n':limit})
        for i in range(1, limit+1):
            c.execute(text('INSERT INTO enrichment_record (record_id,import_id,employer_id,registration_date,annual_income,income_year) VALUES (:id,1,:id,\'2014-01-01\',:income,:yr)'), {'id':i,'income':100000*i, 'yr':income_year})


def test_no_enrichment_disables_experiment(env):
    svc,api,_ = env
    report = svc.readiness(6)
    assert report['positive_count'] == 90
    assert report['paired_records'] == 0
    assert not report['ready']
    with pytest.raises(ValueError, match='не менее'):
        svc.compare(6)
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    assert client.get('/api/enrichment-ml/batches/6/readiness').status_code == 200
    assert client.post('/api/enrichment-ml/batches/6/compare').status_code == 422


def test_same_observations_and_reproducibility(env):
    svc,api,engine = env
    enrich_all(engine)
    r = svc.readiness(6)
    assert r['ready']
    assert r['paired_class_counts'] == {'S1':54,'S2':18,'S3':18}
    outcome = svc.compare(6)
    assert outcome['folds'] == 3 and outcome['sample_size'] == 90
    assert set(outcome['models']) == {'baseline','enriched'}
    assert 0 <= outcome['models']['baseline']['macro_f1'] <= 1
    assert outcome == svc.compare(6)
    client = TestClient(FastAPI())
    app = FastAPI(); app.include_router(api.router); client = TestClient(app)
    assert client.post('/api/enrichment-ml/batches/6/compare').status_code == 200
    with engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM enrichment_import')).scalar() == 1


def test_future_document_is_excluded(env):
    svc, _, engine = env
    enrich_all(engine, source_date='2026-11-20')
    report = svc.readiness(6)
    assert report['paired_records'] == 0
    assert report['excluded_later_source_organizations'] == 90


def test_same_year_income_is_not_historical_feature(env):
    svc, _, engine = env
    enrich_all(engine, income_year=2026)
    report = svc.readiness(6)
    assert report['eligible_registration'] == 90
    assert report['eligible_income'] == 0
    assert not report['ready']


def test_insufficient_minority_support(env):
    svc,_,engine = env
    enrich_all(engine, limit=60)
    report = svc.readiness(6)
    assert report['paired_records'] == 60
    assert report['paired_class_counts']['S3'] == 0
    assert not report['ready']


def test_bad_batches(env):
    svc, _,_ = env
    with pytest.raises(ValueError):
        svc.readiness(-1)
    with pytest.raises(ValueError):
        svc.readiness(999)


def test_conflicting_source_values_are_not_used(env):
    svc, _, engine = env
    enrich_all(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO enrichment_import (import_id,batch_id,source_code,source_title,source_snapshot_date,filename,sha256,matched_count,unmatched_count) VALUES (2,6,'EGRUL','Вторая сверка','2026-09-10','second.csv','secondhash',1,0)"))
        c.execute(text("INSERT INTO enrichment_record (record_id,import_id,employer_id,registration_date,annual_income,income_year) VALUES (91,2,1,'2015-01-01',NULL,NULL)"))
    report = svc.readiness(6)
    assert report['conflicting_fields'] == 1
    assert report['paired_records'] == 89
    assert report['eligible_registration'] == 89


def test_rc3_different_income_years_are_not_conflict(env):
    svc,_,engine=env
    enrich_all(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO enrichment_import (import_id,batch_id,source_code,source_title,source_snapshot_date,filename,sha256,matched_count,unmatched_count) VALUES (2,6,'OTHER_DOCUMENTED','Previous year','2025-07-15','previous.csv','oldhash',90,0)"))
        c.execute(text("INSERT INTO enrichment_record (import_id,employer_id,registration_date,annual_income,income_year) SELECT 2,employer_id,registration_date,annual_income-1000,2024 FROM enrichment_record WHERE import_id=1"))
    report=svc.readiness(6)
    assert report['ready'] and report['conflicting_fields']==0 and report['paired_records']==90
    from sqlalchemy.orm import Session
    with Session(engine) as session:
        _,_,values,_,_,_=svc._read(session,6)
        assert values[1]['income'][1]==2025
    assert svc.compare(6)['sample_size']==90


def test_rc3_conflicting_latest_income_is_withheld(env):
    svc,_,engine=env
    enrich_all(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO enrichment_import (import_id,batch_id,source_code,source_title,source_snapshot_date,filename,sha256,matched_count,unmatched_count) VALUES (2,6,'OTHER_DOCUMENTED','Conflicting year','2026-09-10','other.csv','otherhash',1,0)"))
        c.execute(text("INSERT INTO enrichment_record (import_id,employer_id,registration_date,annual_income,income_year) VALUES (2,1,'2014-01-01',42,2025)"))
    report=svc.readiness(6)
    assert report['conflicting_fields']==1 and report['eligible_income']==89


def test_rc3_copy_preserves_origin_and_prevents_duplicates(env):
    svc,_,engine=env
    from services.enrichment_service import copy_import_to_batch
    from services.rc3_audit_records import EnrichmentCopy
    EnrichmentCopy.__table__.create(engine)
    enrich_all(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO import_batch VALUES (7,'target','2026-12-01','COMPLETED',NULL)"))
        c.execute(text('INSERT INTO employer_observation SELECT observation_id+90,employer_id,7,sme_category,employee_count,employee_year,okved_code,region_code,registration_date,annual_income,income_year FROM employer_observation WHERE batch_id=6'))
    copied=copy_import_to_batch(1,7,'admin')
    assert copied['matched']==90 and copied['original_import_id']==1
    assert svc.readiness(7)['paired_records']==90
    assert svc.readiness(6)['paired_records']==90
    with pytest.raises(ValueError):copy_import_to_batch(1,7,'admin')
    with engine.connect() as c:assert c.scalar(text('SELECT COUNT(*) FROM rc3_enrichment_copy'))==1
