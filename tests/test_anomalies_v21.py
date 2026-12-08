"""Unit and API tests for research-only anomaly screening."""
import importlib
import sys
import types
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def anomaly(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread': False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    for name in ('services.anomaly_service', 'api.anomalies'):
        sys.modules.pop(name, None)
    service = importlib.import_module('services.anomaly_service')
    api = importlib.import_module('api.anomalies')
    with db.engine.begin() as connection:
        connection.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)'))
        connection.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT, ogrn TEXT)'))
        connection.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        connection.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (1,'example','2026-11-10','COMPLETED'),(2,'failed','2026-11-10','FAILED')"))
        for idx in range(1, 61):
            count = 1 if idx <= 40 else idx-38 if idx <= 58 else 150 + idx
            connection.execute(text('INSERT INTO employer (employer_id,inn,name) VALUES (:id,:inn,:name)'),
                               {'id':idx, 'inn':f'{idx:010}', 'name':f'Компания {idx}'})
            connection.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,region_code,okved_code) VALUES (:id,:id,1,'MICRO',:count,2025,'02','46.90')"), {'id':idx,'count':count})
        connection.execute(text("INSERT INTO employer (employer_id,inn,name) VALUES (61,'0000000061','Нет данных'),(62,'0000000062','Ноль')"))
        connection.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year) VALUES (61,61,1,'MICRO',NULL,NULL),(62,62,1,'MICRO',0,2025)"))
    yield service, api
    for name in ('services.anomaly_service', 'api.anomalies'):
        sys.modules.pop(name, None)
    db.engine.dispose()


def test_deterministic_and_counts(anomaly):
    svc, _ = anomaly
    a = svc.find_anomalies(1)
    b = svc.find_anomalies(1)
    assert a['items'] == b['items']
    assert a['eligible_count'] == 60
    assert a['total_observations'] == 62
    assert a['missing_count'] == 1 and a['zero_count'] == 1
    assert a['selected_count'] == 3 and a['shown_count'] == 3
    assert {i['inn'] for i in a['items']} <= {f'{j:010}' for j in range(1,61)}
    assert all(i['outlier_score'] > 0 for i in a['items'])


def test_bad_batches_and_missing_data(anomaly):
    svc, _ = anomaly
    with pytest.raises(LookupError): svc.find_anomalies(999)
    with pytest.raises(ValueError): svc.find_anomalies(2)
    with pytest.raises(ValueError): svc.find_anomalies(0)
    rows = [dict(employee_count=None, inn=str(i), observation_id=i) for i in range(30)]
    with pytest.raises(ValueError, match='не менее 30'): svc.screen_observations(rows)


def test_api_readonly(anomaly):
    _, api = anomaly
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    good = client.get('/api/anomalies/batches/1')
    assert good.status_code == 200
    assert good.json()['algorithm'] == 'IsolationForest'
    assert good.json()['selected_count'] == 3
    assert client.get('/api/anomalies/batches/999').status_code == 404
    assert client.get('/api/anomalies/batches/2').status_code == 400


def test_only_positive_values_train_model(anomaly):
    svc, _ = anomaly
    batch = svc.find_anomalies(1)
    assert all(x['employee_count'] > 0 for x in batch['items'])
    assert batch['feature'] == 'log1p(employee_count)'
    assert 'не участвуют' in batch['note']
