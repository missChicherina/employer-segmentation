"""Integration tests for the read-only model diagnostic screen."""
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
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def monitor_fixture(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread': False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ['services.headcount_prediction_service', 'services.ml_showcase_service',
             'services.quality_monitor_service', 'api.quality_monitor']
    for name in names:
        sys.modules.pop(name, None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id BIGINT PRIMARY KEY, source_name TEXT NOT NULL, imported_at TIMESTAMP, status TEXT NOT NULL, snapshot_date DATE NOT NULL)'))
        c.execute(text('CREATE TABLE employer (employer_id BIGINT PRIMARY KEY, inn TEXT NOT NULL, name TEXT NOT NULL, ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id BIGINT PRIMARY KEY, employer_id BIGINT NOT NULL, batch_id BIGINT NOT NULL, sme_category TEXT NOT NULL, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        c.execute(text('CREATE TABLE ml_classifier_run (run_id INTEGER PRIMARY KEY, batch_id BIGINT NOT NULL, parameters_json JSON NOT NULL, model_data BLOB NOT NULL, created_at TIMESTAMP NOT NULL)'))
        c.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (6,'train','COMPLETED','2026-11-10'),(7,'same date','COMPLETED','2026-11-10'),(8,'new date','COMPLETED','2027-11-10'),(9,'failed','FAILED','2027-11-10')"))
        for i, name in enumerate(['Первый', 'Второй', 'Третий', 'Четвертый', 'Пятый'], 1):
            c.execute(text('INSERT INTO employer (employer_id, inn, name) VALUES (:i,:inn,:name)'),
                      {'i':i,'inn':f'{i:010}', 'name':name})
        for i, batch, emp, count, year in [(1,6,1,12,2025),(2,6,2,20,2025),
             (3,7,1,12,2025),(4,7,3,55,2025),(5,7,4,None,None),(6,7,5,0,2025),
             (7,8,3,61,2026),(8,8,4,None,None)]:
            c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,okved_code,region_code) VALUES (:i,:emp,:batch,'MICRO',:count,:year,'46.90','02')"),
                      {'i':i,'emp':emp,'batch':batch,'count':count,'year':year})
    service_mod = importlib.import_module('services.headcount_prediction_service')
    data = np.asarray([service_mod._features('02','46.90','Первый'),
                       service_mod._features('77','50.90','Второй'),
                       service_mod._features('33','62.01','Третий')], dtype=object)
    pipe = Pipeline([('preprocess', ColumnTransformer([('cats',OneHotEncoder(handle_unknown='ignore'),[0,1])])),
                     ('classifier',DummyClassifier(strategy='most_frequent'))])
    pipe.fit(data,np.asarray(['S1','S1','S2']))
    blob = io.BytesIO(); joblib.dump(pipe,blob)
    with Session(db.engine) as session, session.begin():
        session.add(service_mod.ClassifierRun(
            run_id=1, batch_id=6, parameters_json={
                'protocol':service_mod.PROTOCOL, 'best_model':'dummy',
                'test_metrics':{'macro_f1':0.32}},model_data=blob.getvalue()))
        session.add(service_mod.ClassifierRun(
            run_id=2, batch_id=6, parameters_json={'protocol':'stability'},model_data=blob.getvalue()))
    svc = importlib.import_module('services.quality_monitor_service')
    api = importlib.import_module('api.quality_monitor')
    yield svc,api,db.engine,pipe
    for name in names:
        sys.modules.pop(name,None)
    db.engine.dispose()


def test_pure_aggregate_and_no_labels_in_features(monitor_fixture):
    svc, _, _, pipe = monitor_fixture
    rows = [('1','A',1,2025,'02','46.90'),('2','B',20,2025,'77','62.01'),
            ('3','C',55,2025,'02','46.90'),('4','D',None,None,'02','46.90'),
            ('5','E',0,2025,'02','46.90')]
    result = svc.evaluate_predictions(rows,pipe)
    assert result['total'] == 5 and result['positive'] == 3
    assert result['missing'] == 1 and result['zero'] == 1
    assert result['actual_counts'] == {'S1':1,'S2':1,'S3':1}
    assert result['prediction_counts'] == {'S1':3,'S2':0,'S3':0}
    assert result['prediction_counts_all'] == {'S1':5,'S2':0,'S3':0}
    assert result['macro_f1'] == 0.166667
    assert result['recall_by_class'] == {'S1':1.0,'S2':0.0,'S3':0.0}
    assert result['confusion_matrix'] == [[1,0,0],[1,0,0],[1,0,0]]


def test_same_snapshot_and_overlap_warnings(monitor_fixture):
    svc, _, _, _ = monitor_fixture
    report = svc.monitor(1,7)
    assert report['overlap_inn'] == 1
    assert report['evaluation_batch']['snapshot_date'] == '2026-11-10'
    assert report['diagnostic']['positive'] == 2
    assert report['diagnostic']['balanced_accuracy'] is None
    assert any('Даты срезов совпадают' in x for x in report['warnings'])
    assert any('присутствуют' in x for x in report['warnings'])


def test_same_training_batch_is_not_external_validation(monitor_fixture):
    svc, _, _, _ = monitor_fixture
    report = svc.monitor(1,6)
    assert report['same_batch']
    assert report['overlap_inn'] == 2
    assert any('обучалась' in x for x in report['warnings'])


def test_different_snapshot_still_diagnostic(monitor_fixture):
    svc, _, _, _ = monitor_fixture
    report = svc.monitor(1,8)
    assert not report['same_batch']
    assert report['overlap_inn'] == 0
    assert report['diagnostic']['positive'] == 1
    assert report['diagnostic']['balanced_accuracy'] is None
    assert any('не независимая' in x for x in report['warnings'])


def test_invalid_batches_models_and_limit(monitor_fixture):
    svc, _, _, pipe = monitor_fixture
    assert [m['run_id'] for m in svc.list_models()['models']] == [1]
    with pytest.raises(LookupError): svc.monitor(20,7)
    with pytest.raises(LookupError): svc.monitor(2,7)
    with pytest.raises(ValueError): svc.monitor(1,9)
    with pytest.raises(ValueError, match='5000'): svc.evaluate_predictions([('0','A',1,2025,'02','46')]*5001, pipe)


def test_readonly_api(monitor_fixture):
    _,api,engine,_ = monitor_fixture
    app=FastAPI();app.include_router(api.router)
    client=TestClient(app)
    assert len(client.get('/api/quality-monitor/models').json()['models']) == 1
    assert client.get('/api/quality-monitor/models/1/batches/7').status_code == 200
    assert client.get('/api/quality-monitor/models/1/batches/9').status_code == 400
    assert client.get('/api/quality-monitor/models/999/batches/7').status_code == 404
    with engine.connect() as c:
        assert c.execute(text('SELECT count(*) FROM ml_classifier_run')).scalar() == 2
