"""Integration checks for immutable predictions and later verified published facts."""
import importlib
import io
import sys
import types
from pathlib import Path

import joblib
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def journal_env(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ['services.headcount_prediction_service', 'services.ml_showcase_service',
             'services.prediction_journal_service', 'api.prediction_journal']
    for name in names:
        sys.modules.pop(name, None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id BIGINT PRIMARY KEY, source_name TEXT NOT NULL, imported_at TIMESTAMP, status TEXT NOT NULL, snapshot_date DATE NOT NULL)'))
        c.execute(text('CREATE TABLE employer (employer_id BIGINT PRIMARY KEY, inn TEXT NOT NULL, name TEXT NOT NULL, ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id BIGINT PRIMARY KEY, employer_id BIGINT NOT NULL, batch_id BIGINT NOT NULL, sme_category TEXT NOT NULL, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        c.execute(text('CREATE TABLE ml_classifier_run (run_id INTEGER PRIMARY KEY, batch_id BIGINT NOT NULL, parameters_json JSON NOT NULL, model_data BLOB NOT NULL, created_at TIMESTAMP NOT NULL)'))
        c.execute(text('CREATE TABLE prediction_journal (journal_id INTEGER PRIMARY KEY AUTOINCREMENT, classifier_run_id BIGINT NOT NULL, source_batch_id BIGINT NOT NULL, employer_id BIGINT NOT NULL, predicted_segment VARCHAR(2) NOT NULL, source_snapshot_date DATE NOT NULL, region_code VARCHAR(10), okved_code VARCHAR(20), organization_name VARCHAR(500) NOT NULL, created_at TIMESTAMP NOT NULL, UNIQUE(classifier_run_id,source_batch_id,employer_id))'))
        c.execute(text("INSERT INTO import_batch (batch_id,source_name,status,snapshot_date) VALUES (6,'train','COMPLETED','2026-11-10'), (7,'next snapshot','COMPLETED','2027-11-10'), (8,'repeat of year','COMPLETED','2027-12-10'), (9,'earlier','COMPLETED','2025-11-10')"))
        c.execute(text("INSERT INTO employer VALUES (1,'0123456789','ООО ТЕСТ',NULL),(2,'1234567890','ООО ДРУГОЕ',NULL)"))
        for oid, batch, employer, count, year in [(1,6,1,None,None),(2,6,2,12,2025),
                                                 (3,7,1,23,2026),(4,8,1,23,2025),
                                                 (5,9,1,23,2024)]:
            c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,region_code,okved_code) VALUES (:id,:em,:batch,'MICRO',:n,:year,'02','56.10')"), {'id': oid, 'em': employer, 'batch': batch, 'n': count, 'year': year})
    from services.headcount_prediction_service import ClassifierRun, PROTOCOL, _features
    X = np.asarray([_features('02', '56.10', 'ТЕСТ'), _features('77', '62.01', 'ДРУГОЕ'), _features('01', '01.01', 'ПРИМЕР')], dtype=object)
    clf = Pipeline([('preprocess', ColumnTransformer([('cats',OneHotEncoder(handle_unknown='ignore'),[0,1])])),
                    ('classifier', DummyClassifier(strategy='most_frequent'))])
    clf.fit(X, np.asarray(['S1','S1','S2']))
    file = io.BytesIO(); joblib.dump(clf, file)
    with Session(db.engine) as session, session.begin():
        session.add(ClassifierRun(run_id=1, batch_id=6, parameters_json={'protocol':PROTOCOL, 'best_model':'dummy'}, model_data=file.getvalue()))
        session.add(ClassifierRun(run_id=2, batch_id=7, parameters_json={'protocol':PROTOCOL, 'best_model':'dummy'}, model_data=file.getvalue()))
    svc = importlib.import_module('services.prediction_journal_service')
    api = importlib.import_module('api.prediction_journal')
    yield svc, api, db.engine
    for name in names:
        sys.modules.pop(name,None)
    db.engine.dispose()


def test_save_does_not_change_fns_data_and_is_idempotent(journal_env):
    svc, _, engine = journal_env
    first = svc.save_prediction(1, 6, '0123456789')
    assert first['saved'] is True
    assert first['record']['predicted_segment'] == 'S1'
    again = svc.save_prediction(1, 6, '0123456789')
    assert again['saved'] is False
    assert first['record']['journal_id'] == again['record']['journal_id']
    with engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM prediction_journal')).scalar() == 1
        assert c.execute(text('SELECT employee_count FROM employer_observation WHERE observation_id=1')).scalar() is None


def test_facts_from_genuinely_later_reporting_year(journal_env):
    svc, _, _ = journal_env
    case = svc.save_prediction(1,6,'0123456789')['record']['journal_id']
    report = svc.compare_with_batch(case,7)
    assert report['status'] == 'compared'
    assert report['actual_count'] == 23
    assert report['actual_segment'] == 'S2'
    assert report['matches'] is False
    assert report['training_max_employee_year'] == 2025


def test_repeat_reporting_year_not_later_validation(journal_env):
    svc, _, _ = journal_env
    case = svc.save_prediction(1,6,'0123456789')['record']['journal_id']
    report = svc.compare_with_batch(case,8)
    assert report['status'] == 'year_not_new'
    assert report['actual_segment'] == 'S2'
    assert report['matches'] is None


def test_invalid_and_known_employers(journal_env):
    svc, _, _ = journal_env
    with pytest.raises(ValueError): svc.save_prediction(1,6,'bad')
    with pytest.raises(ValueError): svc.save_prediction(1,6,'1234567890')
    with pytest.raises(LookupError): svc.save_prediction(2,6,'0123456789')
    assert svc.list_predictions()['items'] == []
    case = svc.save_prediction(1,6,'0123456789')['record']['journal_id']
    with pytest.raises(ValueError): svc.compare_with_batch(case,9)


def test_api_endpoints(journal_env):
    _, api, _ = journal_env
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    body = {'run_id':1,'batch_id':6,'inn':'0123456789'}
    r = client.post('/api/prediction-journal', json=body)
    assert r.status_code == 200, r.text
    case = r.json()['record']['journal_id']
    assert len(client.get('/api/prediction-journal').json()['items']) == 1
    assert client.get(f'/api/prediction-journal/{case}/compare/7').json()['status'] == 'compared'
    assert client.get(f'/api/prediction-journal/{case}/compare/9').status_code == 400
    assert client.post('/api/prediction-journal', json={**body, 'inn':'123'}).status_code == 422


def test_quality_counts_partition_positive(journal_env):
    _, _, _ = journal_env
    module = importlib.import_module('services.quality_monitor_service')
    from services.headcount_prediction_service import _features
    X = np.asarray([_features('02','56.10','Первый'), _features('02','56.10','Второй')],dtype=object)
    model = DummyClassifier(strategy='most_frequent').fit(X,np.asarray(['S1','S1']))
    records = [('1111111111','A',1,2025,'02','56.10'), ('2222222222','B',None,None,'02','56.10'), ('3333333333','C',0,2025,'02','56.10')]
    d = module.evaluate_predictions(records,model)
    assert sum(d['prediction_counts'].values()) == d['positive'] == 1
    assert sum(d['prediction_counts_all'].values()) == d['total'] == 3


def test_rc3_persistent_comparison(journal_env):
    svc,_,engine=journal_env
    from services.rc3_audit_records import ForecastCheck
    ForecastCheck.__table__.create(engine)
    case=svc.save_prediction(1,6,'0123456789')['record']['journal_id']
    report=svc.save_comparison(case,7,'admin')
    assert report['status']=='compared' and report['check_id']>0
    assert svc.list_checks(case)[0]['report']['actual_segment']=='S2'
    with engine.connect() as c:assert c.scalar(text('SELECT employee_count FROM employer_observation WHERE observation_id=1')) is None
