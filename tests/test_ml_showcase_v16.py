"""End-to-end API service checks with a real saved sklearn pipeline and SQLite."""
import importlib
import io
import sys
import types
from pathlib import Path

import joblib
import numpy as np
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def showcase(monkeypatch):
    # Independently exercise actual code with a temporary SQLite database.
    fake = types.ModuleType('database')
    fake.engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread':False}, poolclass=StaticPool)
    monkeypatch.setitem(sys.modules, 'database', fake)
    monkeypatch.syspath_prepend(str(ROOT))
    for name in ('services.ml_showcase_service', 'services.headcount_prediction_service', 'api.ml_showcase'):
        sys.modules.pop(name, None)
    service = importlib.import_module('services.ml_showcase_service')
    api = importlib.import_module('api.ml_showcase')
    with fake.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id BIGINT PRIMARY KEY, source_name TEXT NOT NULL, imported_at TIMESTAMP, status TEXT NOT NULL, snapshot_date DATE NOT NULL)'))
        c.execute(text('CREATE TABLE employer (employer_id BIGINT PRIMARY KEY, inn TEXT NOT NULL, name TEXT NOT NULL, ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id BIGINT PRIMARY KEY, employer_id BIGINT NOT NULL, batch_id BIGINT NOT NULL, sme_category TEXT NOT NULL, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        c.execute(text('CREATE TABLE ml_classifier_run (run_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id BIGINT NOT NULL, parameters_json JSON NOT NULL, model_data BLOB NOT NULL, created_at TIMESTAMP NOT NULL)'))
        c.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (6, 'test.csv', 'COMPLETED', '2026-11-10')"))
        c.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (7, 'other.csv', 'COMPLETED', '2026-11-11')"))
        c.execute(text("INSERT INTO employer (employer_id, inn, name) VALUES (1, '0123456789', 'ООО ТЕСТ'), (2, '1234567890', 'ООО ДРУГОЕ')"))
        c.execute(text("INSERT INTO employer_observation (observation_id, employer_id, batch_id, sme_category, employee_count, employee_year, okved_code, region_code) VALUES (1,1,6,'MICRO',NULL,NULL,'56.10','02'),(2,2,6,'SMALL',32,2025,'62.01','77')"))
    # Saved estimator is fit on independent synthetic data; no train on target organizations.
    from services.headcount_prediction_service import ClassifierRun, PROTOCOL, _features
    X = np.asarray([_features('02','56.10','ТЕСТ'), _features('77','62.01','ДРУГОЕ'), _features('01','01.01','ТРЕТЬЕ')], dtype=object)
    # One-hot on only class code/region. Stable most-frequent label S1.
    pipe = Pipeline([('prep', ColumnTransformer([('cats', OneHotEncoder(handle_unknown='ignore'), [0,1])])),
                     ('model', DummyClassifier(strategy='most_frequent'))])
    pipe.fit(X, np.asarray(['S1','S1','S2']))
    blob = io.BytesIO();joblib.dump(pipe, blob)
    params = {'protocol': PROTOCOL, 'best_model':'dummy', 'test_metrics':{'macro_f1':0.31, 'recall_by_class':{'S1':1.0,'S2':0,'S3':0}}}
    with Session(fake.engine) as s, s.begin():
        s.add_all([ClassifierRun(batch_id=6,parameters_json=params,model_data=blob.getvalue()),
                   ClassifierRun(batch_id=7,parameters_json=params,model_data=blob.getvalue()),
                   ClassifierRun(batch_id=6,parameters_json={'protocol':'headcount_band_stability_v1'},model_data=blob.getvalue())])
    yield service, api
    for name in ('services.ml_showcase_service','services.headcount_prediction_service','api.ml_showcase'):
        sys.modules.pop(name, None)


def test_models_and_missing_employers(showcase):
    svc, _ = showcase
    models = svc.list_models(6)
    assert len(models) == 1 and models[0]['run_id'] == 1
    missing = svc.list_missing_employers(6)
    assert len(missing) == 1 and missing[0]['inn'] == '0123456789'


def test_prediction_stored_missing_no_leakage(showcase):
    svc, _ = showcase
    result = svc.predict(6, [1], inn='0123456789')
    assert result['actual_employee_count'] is None
    assert result['predictions'][0]['predicted_segment'] == 'S1'
    assert result['predictions'][0]['model'] == 'dummy'
    assert result['source'] == 'imported_employer'


def test_prediction_known_fact_and_manual(showcase):
    svc, _ = showcase
    result = svc.predict(6, [1], inn='1234567890')
    assert result['actual_employee_count'] == 32
    assert result['actual_segment'] == 'S2'
    result = svc.predict(6, [1], employer={'name':'ООО ТЕСТ','region_code':'02','okved_code':'56.10'})
    assert result['actual_employee_count'] is None and result['source'] == 'manual_features'


def test_security_batch_and_stability_run(showcase):
    svc, _ = showcase
    with pytest.raises(LookupError):
        svc.predict(6, [2], inn='0123456789') # another batch
    with pytest.raises(LookupError):
        svc.predict(6, [3], inn='0123456789') # stability is not a supervised predictor
    with pytest.raises(ValueError):
        svc.predict(6, [1,1], inn='0123456789')
    with pytest.raises(ValueError):
        svc.predict(6, [1], inn='abc')


def test_http_contract_and_routes(showcase):
    _, api = showcase
    from pydantic import ValidationError
    assert len(api.router.routes) == 3
    assert api.ShowcaseRequest(run_ids=[1], inn='0123456789').inn == '0123456789'
    with pytest.raises(ValidationError):
        api.ShowcaseRequest(run_ids=[1],inn='0123456789',employer=api.Features(name='x',region_code='02',okved_code='56'))


def test_http_inference_and_validation(showcase):
    _, api = showcase
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    assert len(client.get('/api/ml-showcase/batches/6/models').json()) == 1
    response = client.post('/api/ml-showcase/batches/6/predict', json={'run_ids':[1], 'inn':'0123456789'})
    assert response.status_code == 200
    assert response.json()['predictions'][0]['predicted_segment'] == 'S1'
    assert client.post('/api/ml-showcase/batches/6/predict', json={'run_ids':[2], 'inn':'0123456789'}).status_code == 404
    assert client.post('/api/ml-showcase/batches/6/predict', json={'run_ids':[1,1], 'inn':'0123456789'}).status_code == 422
